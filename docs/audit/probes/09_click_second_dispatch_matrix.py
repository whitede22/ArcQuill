"""判定 AUDIT-003：连点第二下到底落在谁身上，稳定还是看时机。

07 号探针用 `app.processEvents()` 表示「事件循环跑过一轮」，但 Qt 的
`processEvents()` 默认不处理 DeferredDelete，`deleteLater()` 的控件仍然活着，
第二下会打到旧按钮上。这既不是用户场景，也不是稳定复现。

这里把「第一下之后发生了什么」拆成三种，各重复若干次：

  A. sendPostedEvents(DeferredDelete) + processEvents，真实的顶层事件循环行为
  B. 只 processEvents，不处理延迟删除
  C. 什么都不做，同帧连点

每次用独立库文件，记录第二下命中什么控件、最终评掉几张。
"""

from __future__ import annotations

import os
import sys
import gc
import shutil
import tempfile
from pathlib import Path

from typing import Any


def _repo_root() -> Path:
    env = os.environ.get("ARCQUILL_REPO")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for base in (here, *here.parents):
        if (base / "app" / "core" / "db.py").is_file():
            return base
    raise SystemExit("找不到 ArcQuill 仓库，设 ARCQUILL_REPO 指向仓库根。")


QUILL = _repo_root()
sys.path.insert(0, str(QUILL))
HOME = Path(tempfile.mkdtemp(prefix="arc_audit_home9_"))
os.environ["ARCQUILL_HOME"] = str(HOME)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from app.core.db import connect, init_db  # noqa: E402
from app.core.models import Entry  # noqa: E402
from app.core.repository import Repository  # noqa: E402
from app.ui.review_dialog import ReviewDialog  # noqa: E402

app = QApplication.instance() or QApplication([])
ROUNDS = 6


def describe(w: QWidget | None) -> str:
    if w is None:
        return "空"
    text = ""
    if hasattr(w, "text"):
        try:
            text = f"「{w.text()}」"
        except Exception:  # noqa: BLE001
            text = ""
    return f"{type(w).__name__}{text}"


def send(widget: QWidget, point: QPoint, kind: QEvent.Type) -> None:
    pos = widget.mapFrom(widget.window(), point)
    for t in (kind, QEvent.Type.MouseButtonRelease):
        ev = QMouseEvent(
            t,
            pos,
            widget.mapToGlobal(pos),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(widget, ev)


def build(tag: str, n: int = 4) -> ReviewDialog:
    conn = connect(HOME / f"t_{tag}.db")
    init_db(conn)
    repo = Repository(conn)
    for i in range(n):
        repo.upsert(Entry(lemma=f"w{i}", definition_zh="测试"))
    dlg = ReviewDialog(repo, "ink", None, embedded=True)
    dlg.resize(820, 620)
    dlg.show()
    app.processEvents()
    dlg._reveal()
    app.processEvents()
    return dlg


def graded_count(dlg: ReviewDialog) -> int:
    row = dlg._repo.conn.execute(
        "SELECT COUNT(*) FROM entries WHERE review_count > 0"
    ).fetchone()
    return int(row[0])


def run(mode: str, index: int) -> tuple[str, int]:
    dlg = build(f"{mode}{index}")
    btn = {b.text(): b for b in dlg._grade_buttons}["记住了"]
    point = btn.mapTo(dlg, QPoint(0, 0)) + btn.rect().center()

    send(dlg.childAt(point) or dlg, point, QEvent.Type.MouseButtonPress)

    if mode == "posted":
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
    elif mode == "process":
        app.processEvents()
    # mode == "none" 什么都不做

    hit = describe(dlg.childAt(point))
    send(dlg.childAt(point) or dlg, point, QEvent.Type.MouseButtonDblClick)
    app.processEvents()

    graded = graded_count(dlg)
    dlg.close()
    dlg.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    dlg._repo.conn.close()
    return hit, graded


print(f"每种模式 {ROUNDS} 次，每次独立库。判据：评掉几张（1 为正常，2 为连点误伤）\n")
for mode, label in (
    ("posted", "A 真实顶层循环（处理延迟删除）"),
    ("process", "B 只 processEvents（旧按钮未销毁）"),
    ("none", "C 同帧连点（事件循环一次未转）"),
):
    hits: dict[str, int] = {}
    graded_hist: dict[int, int] = {}
    for i in range(ROUNDS):
        hit, graded = run(mode, i)
        hits[hit] = hits.get(hit, 0) + 1
        graded_hist[graded] = graded_hist.get(graded, 0) + 1
    hit_text = "，".join(f"{k}×{v}" for k, v in sorted(hits.items()))
    grade_text = "，".join(f"评 {k} 张×{v}" for k, v in sorted(graded_hist.items()))
    print(f"{label}\n  第二下命中：{hit_text}\n  结果：{grade_text}")

gc.collect()
if "--keep" in sys.argv:
    print("\n临时目录（保留）:", HOME)
else:
    shutil.rmtree(HOME, ignore_errors=True)
    print("\n临时目录已清理（加 --keep 可保留）:", HOME)
