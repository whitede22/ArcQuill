"""审计探针二：归档用真实 archive() 制造，验证统计口径与恢复路径。"""

from __future__ import annotations

import os
import sys
import shutil
import tempfile
from datetime import datetime, timedelta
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
HOME = Path(tempfile.mkdtemp(prefix="arc_audit_home2_"))
os.environ["ARCQUILL_HOME"] = str(HOME)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.core import review, review_stats  # noqa: E402
from app.core.db import connect, init_db  # noqa: E402
from app.core.models import Entry  # noqa: E402
from app.core.repository import Repository  # noqa: E402

conn = connect(HOME / "audit2.db")
init_db(conn)
repo = Repository(conn)
NOW = datetime(2026, 11, 15, 12, 0, 0)
NOW_S = review.format_timestamp(NOW)


def make(lemma: str, *, count=0, interval=0.0, due=""):
    e = Entry(lemma=lemma, definition_zh="测试")
    e.review_count = count
    e.review_interval = interval
    e.review_ease = 2.5
    e.review_due = due
    repo.upsert(e)
    return e.id


def show(tag: str) -> None:
    counts = repo.state_counts(NOW_S)
    stats = review_stats.summary(conn)
    print(
        f"{tag}\n  list: 全部={counts['']} 到期={counts['due']} 新={counts['new']} "
        f"掌握={counts['mastered']} 归档={counts['archived']}"
        f"\n  stats: planned={stats['planned']} reviewed={stats['reviewed']} "
        f"mastered={stats['mastered']} avg={stats['avg_interval']}"
        f"\n  count()={repo.count()} count_archived()={repo.count_archived()}"
    )


print("===== 构造：2 条正常已掌握、1 条将要归档且已掌握、1 条新词 =====")
a = make("m_normal", count=4, interval=40.0, due="2099-01-01 00:00:00")
b = make("m_archived", count=4, interval=40.0, due="2099-01-01 00:00:00")
c = make("fresh")
show("归档前")

print("\n===== 把 m_archived 归档（判「太简单」） =====")
print("archive 返回:", repo.archive(b, NOW))
show("归档后")

print("\n===== 体检：归档行的 review_due 与 interval =====")
row = conn.execute(
    "SELECT lemma, archived_at, review_due, review_count, review_interval "
    "FROM entries WHERE id=?",
    (b,),
).fetchone()
print(dict(row))

print("\n===== 七天新增柱图对归档词的记账 =====")
today = NOW.strftime("%Y-%m-%d")
start, end = f"{today} 00:00:00", f"{today} 23:59:59"
live = repo.entries_added_between(start=start, end=end)
print("默认口径（柱图用的就是这个）:", len(live), [e.lemma for e in live])
print(
    "库里今天真正新增的行数:",
    conn.execute(
        "SELECT COUNT(*) FROM entries WHERE created_at BETWEEN ? AND ?", (start, end)
    ).fetchone()[0],
)

print("\n===== 恢复归档词 =====")
print("unarchive 返回:", repo.unarchive(b, NOW))
row = conn.execute(
    "SELECT archived_at, review_due, review_count, review_interval FROM entries WHERE id=?",
    (b,),
).fetchone()
print("恢复后:", dict(row))
repo.apply_review(b, review.REMEMBERED, NOW)
row = conn.execute(
    "SELECT review_count, review_interval, review_due FROM entries WHERE id=?",
    (b,),
).fetchone()
print("恢复后评一次「记住了」:", dict(row))
show("恢复并评分后")

print("\n===== 已归档词上的 apply_review 是否被拒 =====")
repo.archive(c, NOW)
before = conn.execute(
    "SELECT review_count, review_interval FROM entries WHERE id=?", (c,)
).fetchone()
repo.apply_review(c, review.REMEMBERED, NOW)
after = conn.execute(
    "SELECT review_count, review_interval FROM entries WHERE id=?", (c,)
).fetchone()
print("归档词评分前后:", dict(before), "->", dict(after))

print("\n===== 一次「忘了」之后 count 与 interval 的走向 =====")
d = make("lapse")
for grade, tag in (
    (review.REMEMBERED, "记住了"),
    (review.REMEMBERED, "记住了"),
    (review.REMEMBERED, "记住了"),
    (review.FORGOT, "忘了"),
    (review.REMEMBERED, "记住了"),
):
    repo.apply_review(d, grade, NOW)
    r = conn.execute(
        "SELECT review_count, review_interval, review_ease, review_due FROM entries WHERE id=?",
        (d,),
    ).fetchone()
    print(f"  评{tag}: {dict(r)}")

print("\n===== 「模糊」不重置 count 的后果 =====")
e = make("fuzzy_case")
for grade, tag in (
    (review.REMEMBERED, "记住了"),
    (review.REMEMBERED, "记住了"),
    (review.REMEMBERED, "记住了"),
    (review.FUZZY, "模糊"),
    (review.REMEMBERED, "记住了"),
):
    repo.apply_review(e, grade, NOW)
    r = conn.execute(
        "SELECT review_count, review_interval FROM entries WHERE id=?", (e,)
    ).fetchone()
    print(f"  评{tag}: {dict(r)}")

conn.close()
# 默认收掉自己建的沙盒：审查报告里的数字都在 stdout 里，库文件没有留的价值，
# 而留着它们会让 `--selfcheck` 末尾那条「临时目录已清理」一直红。要留着比对，
# 加 --keep。
if "--keep" in sys.argv:
    print("\n临时目录（保留）:", HOME)
else:
    shutil.rmtree(HOME, ignore_errors=True)
    print("\n临时目录已清理（加 --keep 可保留）:", HOME)
