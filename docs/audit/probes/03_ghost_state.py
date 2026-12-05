"""审计探针三：归档词被 upsert「复活」后的状态归属。"""

from __future__ import annotations

import os
import sys
import shutil
import tempfile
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
HOME = Path(tempfile.mkdtemp(prefix="arc_audit_home3_"))
os.environ["ARCQUILL_HOME"] = str(HOME)

from app.core import review  # noqa: E402
from app.core.db import connect, init_db  # noqa: E402
from app.core.models import Entry  # noqa: E402
from app.core.repository import Repository  # noqa: E402

conn = connect(HOME / "audit3.db")
init_db(conn)
repo = Repository(conn)
NOW = datetime(2026, 11, 15, 12, 0, 0)
NOW_S = review.format_timestamp(NOW)

e = Entry(lemma="ghost", definition_zh="幽灵")
repo.upsert(e)
repo.apply_review(e.id, review.REMEMBERED, NOW)  # count=1, interval=1
print("评分一次后:", dict(conn.execute(
    "SELECT review_count, review_interval, review_due, archived_at FROM entries WHERE id=?",
    (e.id,)).fetchone()))

print("归档:", repo.archive(e.id, NOW))
print("归档后:", dict(conn.execute(
    "SELECT review_count, review_interval, review_due, archived_at FROM entries WHERE id=?",
    (e.id,)).fetchone()))

# 用户在归档态下改一条备注：界面走 get_by_id -> setattr -> upsert
got = repo.get_by_id(e.id)
got.notes = "补一条备注"
repo.upsert(got)
row = dict(conn.execute(
    "SELECT review_count, review_interval, review_due, archived_at FROM entries WHERE id=?",
    (e.id,)).fetchone())
print("改备注后:", row)

counts = repo.state_counts(NOW_S)
print("各状态计数（冻结时钟 NOW=12:00）:", {k or "(全部)": v for k, v in counts.items()})
print("list_entries 里有没有它:", [x.lemma for x in repo.list_entries()])
print("due_entries 里有没有它（冻结时钟）:", [x.lemma for x in repo.due_entries(NOW_S)])
print(
    "按各状态筛的命中（冻结时钟）：",
    {
        label: [x.lemma for x in repo.query_entries(state=label, now=NOW_S)]
        for label in ("", "due", "new", "mastered")
    },
)

# 上面那两行用的是冻结时钟，而 `upsert` 落库时用的是真实时钟。复活时写进去的
# 到期时间是「此刻」，比 12:00 晚，所以冻结时钟下看不到它到期——这是探针的
# 时钟不一致，不是词没回到计划里。再用真实时钟看一遍，两行要一起读。
LIVE_S = review.now_timestamp()
print("到期时间:", row["review_due"], "｜真实现在:", LIVE_S)
print("due_entries 里有没有它（真实时钟）:", [x.lemma for x in repo.due_entries(LIVE_S)])
print(
    "按各状态筛的命中（真实时钟）：",
    {
        label: [x.lemma for x in repo.query_entries(state=label, now=LIVE_S)]
        for label in ("", "due", "new", "mastered")
    },
)
conn.close()
# 默认收掉自己建的沙盒：审查报告里的数字都在 stdout 里，库文件没有留的价值，
# 而留着它们会让 `--selfcheck` 末尾那条「临时目录已清理」一直红。要留着比对，
# 加 --keep。
if "--keep" in sys.argv:
    print("\n临时目录（保留）:", HOME)
else:
    shutil.rmtree(HOME, ignore_errors=True)
    print("\n临时目录已清理（加 --keep 可保留）:", HOME)
