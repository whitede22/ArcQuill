"""审计探针六：为报告取精确口径数字（归档词对四项统计的影响）。"""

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
HOME = Path(tempfile.mkdtemp(prefix="arc_audit_home6_"))
os.environ["ARCQUILL_HOME"] = str(HOME)

from app.core import review, review_stats
from app.core.db import connect, init_db
from app.core.models import Entry
from app.core.repository import Repository

conn = connect(HOME / "t.db")
init_db(conn)
repo = Repository(conn)
NOW = datetime(2026, 11, 15, 12, 0, 0)
NOW_S = review.format_timestamp(NOW)


def make(lemma, count, interval, due):
    e = Entry(lemma=lemma, definition_zh="测试")
    e.review_count = count
    e.review_interval = interval
    e.review_due = due
    repo.upsert(e)
    return e.id


make("keep_a", 4, 10.0, "2099-01-01 00:00:00")
make("keep_b", 1, 3.0, "2099-01-01 00:00:00")
hidden = make("hidden_mastered", 4, 40.0, "2099-01-01 00:00:00")
repo.archive(hidden, NOW)

s = review_stats.summary(conn)
c = repo.state_counts(NOW_S)
truth_reviewed = conn.execute(
    "SELECT COUNT(*) FROM entries WHERE review_count > 0 AND archived_at = ''"
).fetchone()[0]
truth_mastered = conn.execute(
    "SELECT COUNT(*) FROM entries WHERE review_count >= 3 AND review_interval >= 21 "
    "AND archived_at = ''"
).fetchone()[0]
truth_avg = conn.execute(
    "SELECT AVG(review_interval) FROM entries WHERE review_count > 0 AND archived_at = ''"
).fetchone()[0]

print("口径对比（一条已掌握的归档词 hidden_mastered 存在）")
print(f"  reviewed  统计={s['reviewed']}  正确={truth_reviewed}")
print(f"  mastered  统计={s['mastered']}  正确={truth_mastered}  （列表侧={c['mastered']}）")
print(f"  avg       统计={s['avg_interval']}  正确={round(truth_avg, 1)}")
print(f"  planned   统计={s['planned']}  库里 review_due 非空={conn.execute(chr(83)+'ELECT COUNT(*) FROM entries WHERE review_due <> '+chr(39)+chr(39)).fetchone()[0]}")

print("\n副标题原文：", review_stats.summary_text(conn).split("。")[0])

# 七天图。柱图现在按 `archived=None` 取，含已归档；这条与库里的总数应当一致。
today = NOW.strftime("%Y-%m-%d")
live = repo.entries_added_between(
    f"{today} 00:00:00", f"{today} 23:59:59", archived=None
)
print(f"\n今天新增：库里 {conn.execute('SELECT COUNT(*) FROM entries WHERE created_at >= ?', (today + ' 00:00:00',)).fetchone()[0]} 条，柱图口径 {len(live)} 条")
conn.close()
# 默认收掉自己建的沙盒：审查报告里的数字都在 stdout 里，库文件没有留的价值，
# 而留着它们会让 `--selfcheck` 末尾那条「临时目录已清理」一直红。要留着比对，
# 加 --keep。
if "--keep" in sys.argv:
    print("\n临时目录（保留）:", HOME)
else:
    shutil.rmtree(HOME, ignore_errors=True)
    print("\n临时目录已清理（加 --keep 可保留）:", HOME)
