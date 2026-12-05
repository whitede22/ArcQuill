"""审计探针五：按真实事件路径（childAt + press/release）模拟双击。"""

from __future__ import annotations

import os
import sys
import shutil
import tempfile
import time
from datetime import datetime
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
HOME = Path(tempfile.mkdtemp(prefix="arc_audit_home5_"))
os.environ["ARCQUILL_HOME"] = str(HOME)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from app.core.db import connect, init_db
from app.core.models import Entry
from app.core.repository import Repository
from app.ui.review_dialog import ReviewDialog

app = QApplication.instance() or QApplication([])


def click_at(widget, local_point: QPoint, double: bool = False) -> bool:
    """按 Qt 的真实派发方式：找到该坐标下最深的子控件，再投递按下与松开。"""
    child = widget.childAt(local_point)
    if child is None:
        return False
    pos = child.mapFrom(widget, local_point)
    kind = QEvent.Type.MouseButtonDblClick if double else QEvent.Type.MouseButtonPress
    for t in (kind, QEvent.Type.MouseButtonRelease):
        ev = QMouseEvent(
            t,
            pos,
            child.mapToGlobal(pos),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(child, ev)
    return True


conn = connect(HOME / "t.db")
init_db(conn)
repo = Repository(conn)
for i in range(4):
    repo.upsert(Entry(lemma=f"w{i}", definition_zh="测试"))

dlg = ReviewDialog(repo, "ink", None, embedded=True)
dlg.show()
app.processEvents()
dlg._reveal()
app.processEvents()

btn = {b.text(): b for b in dlg._grade_buttons}["记住了"]
center = btn.mapTo(dlg, btn.rect().center())
print("第一次点击前，当前词:", dlg.current_entry.lemma)

print("点击一（普通按下松开）:", click_at(dlg, center))
print("  之后当前词:", dlg.current_entry.lemma if dlg.current_entry else None, " graded:", dlg.graded)
dlg._reveal() if not dlg.revealed else None
app.processEvents()

print("点击二（双击事件，模拟 100ms 内的第二下）:", click_at(dlg, center, double=True))
print("  之后当前词:", dlg.current_entry.lemma if dlg.current_entry else None, " graded:", dlg.graded)

print("\n库里各词的复习状态：")
for r in conn.execute("SELECT lemma, review_count, review_interval FROM entries ORDER BY lemma"):
    print("  ", dict(r))

conn.close()
# 默认收掉自己建的沙盒：审查报告里的数字都在 stdout 里，库文件没有留的价值，
# 而留着它们会让 `--selfcheck` 末尾那条「临时目录已清理」一直红。要留着比对，
# 加 --keep。
if "--keep" in sys.argv:
    print("\n临时目录（保留）:", HOME)
else:
    shutil.rmtree(HOME, ignore_errors=True)
    print("\n临时目录已清理（加 --keep 可保留）:", HOME)
