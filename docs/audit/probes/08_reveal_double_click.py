"""审计复核二：双击「显示答案」会不会顺带评一次分？

这是 AUDIT-003 的另一条路径，而且不依赖延迟删除的时序——翻面之后，
「显示答案」原来占的那块区域换成了评分按钮行，两个控件都是活的。
习惯双击按钮的人在翻面上会直接落到某颗评分按钮上。

同时复核「双击评分按钮」在真实事件循环下到底评掉几张。
"""

from __future__ import annotations

import os
import sys
import shutil
import tempfile
from pathlib import Path

def _repo_root() -> Path:
    """找到仓库根。探针按设计放在 `<repo>/docs/audit/probes/`，也允许指到别处。

    交接包里的副本不在仓库里，`parents[3]` 会指到盘符根，随后 import app 抛
    ModuleNotFoundError，而那句话与真正的原因毫无关系。这里显式向上找带
    `app/core/db.py` 的目录，找不到就把该怎么放说清楚。
    """
    env = os.environ.get("ARCQUILL_REPO")
    if env:
        return Path(env).resolve()
    here = Path(__file__).resolve()
    for base in (here, *here.parents):
        if (base / "app" / "core" / "db.py").is_file():
            return base
    raise SystemExit(
        "找不到 ArcQuill 仓库。把本脚本放回 <repo>/docs/audit/probes/，"
        "或设环境变量 ARCQUILL_REPO 指向仓库根（含 app/ 的目录）。"
    )


QUILL = _repo_root()
sys.path.insert(0, str(QUILL))
HOME = Path(tempfile.mkdtemp(prefix="arc_audit_home8_"))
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


def describe(w: QWidget | None) -> str:
    if w is None:
        return "（空）"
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
        QApplication.sendEvent(
            widget,
            QMouseEvent(
                t,
                pos,
                widget.mapToGlobal(pos),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )


def build(tag: str = "a") -> ReviewDialog:
    # 每个场景一个库文件，理由同 07：共用会带进上一个场景的复习状态。
    conn = connect(HOME / f"t_{tag}.db")
    init_db(conn)
    repo = Repository(conn)
    for i in range(4):
        repo.upsert(Entry(lemma=f"w{i}", definition_zh="测试"))
    dlg = ReviewDialog(repo, "ink", None, embedded=True)
    dlg.resize(820, 620)
    dlg.show()
    app.processEvents()
    return dlg


def dump(dlg: ReviewDialog, label: str) -> None:
    rows = dlg._repo.conn.execute(
        "SELECT lemma, review_count, review_interval, archived_at FROM entries ORDER BY lemma"
    ).fetchall()
    state = ", ".join(
        f"{r['lemma']}={r['review_count']}/{r['review_interval']}{'[归档]' if r['archived_at'] else ''}" for r in rows
    )
    cur = dlg.current_entry.lemma if dlg.current_entry else None
    print(f"  {label}: {state}  graded={dlg.graded} 当前={cur} 已翻面={dlg.revealed}")


print("A. 双击「显示答案」")
dlg = build(tag="a")
reveal_btn = dlg._btn_reveal
point = reveal_btn.mapTo(dlg, QPoint(0, 0)) + reveal_btn.rect().center()
print(f"  按钮中心=({point.x()},{point.y()}) 第一下命中={describe(dlg.childAt(point))}")
send(dlg.childAt(point) or dlg, point, QEvent.Type.MouseButtonPress)
app.processEvents()
print(f"  翻面后同一坐标命中={describe(dlg.childAt(point))}")
send(dlg.childAt(point) or dlg, point, QEvent.Type.MouseButtonDblClick)
app.processEvents()
dump(dlg, "结果")
dlg.deleteLater()
dlg._repo.conn.close()

print("\nB. 双击评分按钮（真实事件循环，第二下前跑过 processEvents）")
dlg = build(tag="b")
dlg._reveal()
app.processEvents()
btn = {b.text(): b for b in dlg._grade_buttons}["记住了"]
point = btn.mapTo(dlg, QPoint(0, 0)) + btn.rect().center()
send(dlg.childAt(point) or dlg, point, QEvent.Type.MouseButtonPress)
app.processEvents()
print(f"  第一下之后同一坐标命中={describe(dlg.childAt(point))}")
send(dlg.childAt(point) or dlg, point, QEvent.Type.MouseButtonDblClick)
app.processEvents()
dump(dlg, "结果")
dlg.deleteLater()
dlg._repo.conn.close()

print("\nC. 双击「太简单」（归档），真实事件循环")
dlg = build(tag="c")
dlg._reveal()
app.processEvents()
btn = {b.text(): b for b in dlg._grade_buttons}["太简单"]
point = btn.mapTo(dlg, QPoint(0, 0)) + btn.rect().center()
send(dlg.childAt(point) or dlg, point, QEvent.Type.MouseButtonPress)
app.processEvents()
print(f"  第一下之后同一坐标命中={describe(dlg.childAt(point))}")
send(dlg.childAt(point) or dlg, point, QEvent.Type.MouseButtonDblClick)
app.processEvents()
print(f"  archived={dlg.archived}")
dump(dlg, "结果")
dlg.deleteLater()
dlg._repo.conn.close()

# 默认收掉自己建的沙盒：审查报告里的数字都在 stdout 里，库文件没有留的价值，
# 而留着它们会让 `--selfcheck` 末尾那条「临时目录已清理」一直红。要留着比对，
# 加 --keep。
if "--keep" in sys.argv:
    print("\n临时目录（保留）:", HOME)
else:
    shutil.rmtree(HOME, ignore_errors=True)
    print("\n临时目录已清理（加 --keep 可保留）:", HOME)
