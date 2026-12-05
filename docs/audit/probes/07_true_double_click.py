"""审计复核：真实双击到底评掉几张？

探针五用的是「clicked 之后手动 `_reveal()` 再点一次」，那不是用户能走到的
序列。这里按事件循环的真实顺序重放，并在每一步打印当前坐标下真实存在的那个
控件：双击的第二下由系统投递给「此刻在此处的控件」，不是投递给第一下
的那个控件。

判定看库里 w0..w3 的 `review_count`：干净的话只有一张被评。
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
HOME = Path(tempfile.mkdtemp(prefix="arc_audit_home7_"))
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
    return f"{type(w).__name__}{text} obj={w.objectName() or '-'}"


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


def build(tag: str = "a", n: int = 4) -> ReviewDialog:
    # 每个场景一个库文件。共用一份的话，上一个场景评过的词已经不是到期状态，
    # 下一个场景的队列就短一截——第一版探针正是这么把结论搞错的。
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


def dump(dlg: ReviewDialog, label: str) -> None:
    rows = dlg._repo.conn.execute(
        "SELECT lemma, review_count, review_interval FROM entries ORDER BY lemma"
    ).fetchall()
    state = ", ".join(
        f"{r['lemma']}={r['review_count']}/{r['review_interval']}" for r in rows
    )
    print(f"  {label}: {state}  graded={dlg.graded} 当前={dlg.current_entry.lemma if dlg.current_entry else None}")


def run(label: str, tag: str, *, gap_events: bool) -> None:
    print(f"\n{label}")
    dlg = build(tag=tag)
    btn = {b.text(): b for b in dlg._grade_buttons}["记住了"]
    point = btn.mapTo(dlg, QPoint(0, 0)) + btn.rect().center()
    print(f"  评分按钮中心（对话框坐标）=({point.x()},{point.y()}) 命中={describe(dlg.childAt(point))}")

    send(dlg.childAt(point) or dlg, point, QEvent.Type.MouseButtonPress)
    if gap_events:
        # 真实用户的双击，第二下必然落在下一个事件循环轮次。注意
        # `processEvents()` 默认不处理 DeferredDelete，旧按钮此刻仍然活着，
        # 但它已不占这个坐标了：布局重算先于延迟删除生效。三种时序的对照
        # 与各六次的重复实验见 `09_click_second_dispatch_matrix.py`。
        app.processEvents()
    print(f"  第一下之后：{describe(dlg.childAt(point))}")

    send(dlg.childAt(point) or dlg, point, QEvent.Type.MouseButtonDblClick)
    app.processEvents()
    dump(dlg, "结果")
    dlg.deleteLater()
    dlg._repo.conn.close()


run("A. 双击（第二下前事件循环跑过，模拟真实系统）", "a", gap_events=True)
run("B. 双击（第二下紧接着，不给延迟删除机会）", "b", gap_events=False)

# 默认收掉自己建的沙盒：审查报告里的数字都在 stdout 里，库文件没有留的价值，
# 而留着它们会让 `--selfcheck` 末尾那条「临时目录已清理」一直红。要留着比对，
# 加 --keep。
if "--keep" in sys.argv:
    print("\n临时目录（保留）:", HOME)
else:
    shutil.rmtree(HOME, ignore_errors=True)
    print("\n临时目录已清理（加 --keep 可保留）:", HOME)
