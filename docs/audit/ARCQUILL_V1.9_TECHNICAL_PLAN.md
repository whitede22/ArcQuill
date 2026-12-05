# ArcQuill v1.9 技术实施计划

> 2026-12-06：本文是后续方案，尚未实现复习历史表。阶段一中的已确认修复先以 v1.8.1 收口；
> 方案内的 API、常量位置和 SQL 示例不代表当前实现，以源码及 [v1.8.1 验收记录](ARCQUILL_V1.8.1_VALIDATION.md) 为准。

依据：`ARCQUILL_V1.8_CODE_AUDIT.md` 的 9 个已确认问题与代码实测结论。
原则：先修写入端，再加历史表。顺序反过来会让历史数据从第一天起就带着错误。

## 一、目标与边界

v1.9 做三件事，不做第四件。

1. 修掉 P0 的四条，它们都在复习写入端与统计读取端。
2. 引入复习流水表，把「首次答对率」「长期记忆率」「每日复习量」从「没法算」变成
   「能算且算得对」。
3. 把统计口径收敛成一份定义，让统计卡与筛选器永远说同一件事。

不做：云同步、多设备、复习算法换版（SM-2 的参数需要历史数据才能调，换版要等数据
积累）、界面大改。

## 二、阶段划分

四个阶段，前三个阶段各自可独立发布，第四个依赖前三个。

| 阶段 | 内容 | 依赖 | 可独立验收 |
| --- | --- | --- | --- |
| 一 | 四条 P0 修复 + 对应断言 | 无 | 是 |
| 二 | 时间口径与状态判据收敛（`review.py` 成为复习语义的唯一出处） | 阶段一 | 是 |
| 三 | 复习流水表与幂等写入 | 阶段一、二 | 是（先只写不读） |
| 四 | 统计改造：四个指标改口径，新增三项 | 阶段三 | 是 |

阶段三先只写不读是有意的：让历史表在真实使用里积累一两周，再拿它算指标，能提前
发现「历史记漏了哪些事件」。直接写读同时上，一旦口径错，看不出是数据少还是算法错。

## 三、阶段一：四条 P0

### 3.1 AUDIT-002：恢复后的 0 间隔

改动位置：`app/core/review.py:55-62`。

```python
if grade == REMEMBERED:
    if count == 0 or interval <= 0:
        new_interval = FIRST_INTERVAL
    elif count == 1:
        new_interval = SECOND_INTERVAL
    else:
        new_interval = interval * ease
```

理由：`0 * ease = 0` 不是 SM-2 的语义，任何来源的 0 间隔都该走重新起步。这一处修好
之后，`unarchive()` 里写 0 就变成了「合法的重新起步信号」，不需要改仓储层。

配一条断言（测试缺口 4.2）。

### 3.2 AUDIT-003：连点评分（复核不成立，不动代码）

复核后这条不成立：真实事件循环下第二次点击落在空白控件上。曾打算加一道两行的
幂等闸门，动手时否掉了：`_grade()` 每次从 `current_entry` 重新取词条，评完必然
`_advance()`，同一个 id 进不来第二次，闸门永远不会触发。永不触发的分支只会在下次
读代码时骗人。

不变式改用测试守：`gui_smoke` 里一条真实事件派发的断言，两次点击只允许一条记录
变化。它现在就是绿的，用途是拦住将来的改动。

真正的幂等仍然要等阶段三的历史表：`apply_review()` 现在是无条件推进，谁都能调两次。
界面层挡不挡得住，取决于「评完就重画」这条实现细节，不该由它承担正确性。

### 3.3 AUDIT-001：统计口径

`app/core/review_stats.py:28-41` 三条 SQL 各加 `AND archived_at = ''`。但只加条件不
够，要做成一处定义：

```python
def summary(conn, *, include_archived: bool = False) -> dict:
    scope = "" if include_archived else " WHERE archived_at = ''"
```

默认不带归档，需要时显式传。这样「哪一页用什么口径」在调用点看得见。

同一阶段把 `repository.state_counts()` 的「已掌握」判据抽到 `review.py`，
`review_stats` 从同一处取（见 AUDIT-006）。

### 3.4 AUDIT-004：连点复习页

`app/ui/main_window.py:1590`，`_open_review()` 开头：

```python
if self.review is not None:
    return
```

注意不要用「目标页等于当前页就早退」的写法：统计页在同样操作下的正确行为是重新
刷新数据，两页语义不同。

### 3.5 AUDIT-005：归档词被编辑

这是四条里唯一需要先定语义的。建议：编辑即复活，并且回到今天的复习队列。

改动位置：`app/core/repository.py:299-344`。`_fetch_existing()` 的 SELECT 现在取
`id, created_at, notes, tags, contextual_meaning`，要加上 `archived_at`；
`_update_row()` 依据它决定是否同步写 `review_due`。

```python
was_archived = bool(row["archived_at"])
...
cur.execute(
    """UPDATE entries SET ..., archived_at='',
       review_due = CASE WHEN ? THEN ? ELSE review_due END,
       updated_at=? WHERE id=?""",
    params + (1 if was_archived else 0, now, entry.id),
)
```

`CASE WHEN` 而不是在 Python 里拼两条 SQL：同一条 UPDATE 完成，不留中间态。

## 四、阶段二：复习语义收敛

现在「已掌握」「到期」「归档」三件事的定义散在 `repository.py` 与
`review_stats.py` 两处。阶段二把它们收进 `app/core/review.py`：

| 常量 | 现在的位置 | 收拢后 |
| --- | --- | --- |
| `MASTERED_INTERVAL` | `repository.py:48` | `review.py` |
| `MASTERED_MIN_COUNT` | `review_stats.py:21` | `review.py` |
| `MASTERED_MIN_INTERVAL` | `review_stats.py:22` | 与 `MASTERED_INTERVAL` 合并成一个 |
| 状态判据 | `repository._matches_state` | 保留在 repository，但只调用 `review` 的常量与 `review.is_mastered()` |

时间口径也要在这一阶段定下来：`entries` 用本地朴素串（`models.py:351`），
`analytics` 用 UTC ISO 串（`analytics.py:311`）。两者都有道理：调度要与用户看到的
「日期」一致，事件要与跨机器统计一致。结论是两者都保留，但同一时刻写两份，
见下一节的表结构。不做「统一成一种」的重构，那会动到已有的复习数据。

## 五、阶段三：复习流水表

### 5.1 表结构

```sql
CREATE TABLE IF NOT EXISTS review_events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id        INTEGER NOT NULL REFERENCES entries(id) ON DELETE CASCADE,
    session_id      TEXT    NOT NULL,
    seq             INTEGER NOT NULL DEFAULT 0,
    kind            TEXT    NOT NULL,              -- grade / archive / unarchive
    grade           INTEGER NOT NULL DEFAULT -1,   -- 0 忘了 / 1 模糊 / 2 记住了；非评分为 -1
    interval_before REAL    NOT NULL DEFAULT 0,
    interval_after  REAL    NOT NULL DEFAULT 0,
    ease_before     REAL    NOT NULL DEFAULT 2.5,
    ease_after      REAL    NOT NULL DEFAULT 2.5,
    count_before    INTEGER NOT NULL DEFAULT 0,
    count_after     INTEGER NOT NULL DEFAULT 0,
    due_after       TEXT    NOT NULL DEFAULT '',
    ts_local        TEXT    NOT NULL,              -- 与 entries.created_at 同格式
    ts_utc          TEXT    NOT NULL,              -- 与 analytics.ts_utc 同格式
    UNIQUE(session_id, entry_id, kind)
);

CREATE INDEX IF NOT EXISTS idx_review_events_entry ON review_events(entry_id, ts_utc);
CREATE INDEX IF NOT EXISTS idx_review_events_ts ON review_events(ts_utc);
```

三个设计点：

唯一键是 `(session_id, entry_id, kind)`，不是自增 id。 它把「一次会话里同一个词
只能评一次分」这条语义写进数据库，而不是靠界面自觉。第二次提交撞约束，`INSERT OR
IGNORE` 返回 0 行受影响，此时不推进状态，直接返回 `False`。

`before` 与 `after` 都存。 只存结果的话，事后无法判断这次评分是否真的改变了状态
（例如「模糊」可能让间隔从 1 又回到 1）。存前后值是排查 AUDIT-002 这类问题最快的手
段：一眼就能看到 `interval_before=0, interval_after=0`。

两个时间戳都存。 同一个时刻写两份，代价是 20 字节，换来的是统计不必在两种口径
之间转换。日期分桶用 `ts_local`，跨机器聚合用 `ts_utc`。

### 5.2 写入点

三处，全部在 `Repository` 内，且都是「先写历史，再改状态，同一事务」。

| 方法 | 现在 | 改动 |
| --- | --- | --- |
| `apply_review`（`repository.py:908`） | 读四列、算 SM-2、UPDATE | 包进 `with self.conn:`，先 `INSERT OR IGNORE`，受影响行数为 0 则直接返回 |
| `archive`（`953`） | UPDATE 两列 | 加一条 `kind='archive'` 事件 |
| `unarchive`（`980`） | UPDATE 三列 | 加一条 `kind='unarchive'` 事件 |

`apply_review` 签名加三个可选参数：

```python
def apply_review(self, entry_id, grade, now, *, session_id: str = "", seq: int = 0) -> bool
```

`session_id` 为空时（自检、脚本、将来的批处理）退化成旧行为，但仍然写一条
`session_id=''` 的事件，唯一键退化为「每个词每个 kind 只能有一条空会话记录」。
这一点要想清楚：空会话会导致同一词第二次评分被忽略。所以空会话时
`session_id` 应填入本次进程的随机值，而不是空串。建议由 `Repository` 内部生成本进程
的 uuid 前缀，调用方不传就用它。

### 5.3 会话的生成

`ReviewDialog.__init__` 里 `self._session_id = uuid4().hex`，`_grade` 时递增 `seq`。
一轮复习一个 id，会话内所有事件共享它。

### 5.4 迁移

`db.SCHEMA_VERSION` 7 改 8，`DDL` 加建表语句。不需要写迁移脚本：新表用
`CREATE TABLE IF NOT EXISTS`，老库第一次打开时建出来，历史为空。

历史为空是有意义的状态，不要回填。`review_stats` 的注释已经写明「把没采集显示成
0% 会被读成全忘了」，回填就是用「现在的状态」伪造「过去的事件」，性质相同。

### 5.5 老库与新库的统计差异

- 老用户升级后：`review_events` 为空，三个新指标显示「从这一版开始采集」，
  四个旧指标照常（改成正确口径之后）。
- 新用户：从第一个词开始就有历史。

这段过渡要写进 UI 文案，不要让用户以为「数据丢了」。

## 六、阶段四：统计改造

### 6.1 指标与数据源

| 指标 | 现在 | v1.9 |
| --- | --- | --- |
| 总词汇量 | `entries` 未归档 | 不变 |
| 待复习 | `entries` 未归档且 `review_due <= now` | 不变 |
| 已复习 | `entries.review_count > 0`（含归档，错） | 未归档计数 + 历史表事件数 |
| 已掌握 | 两套定义（错） | 一处定义 |
| 平均间隔 | 含归档（错） | 未归档 |
| 每日新增 | `entries.created_at` 未归档（错） | 三态：全都要 |
| 每日复习量 | 未实现 | `review_events` 按 `ts_local` 日期分桶 |
| 首次答对率 | 「还没开始采集」 | 每个词第一次 `kind='grade'` 事件为「记住了」的比例 |
| 长期记忆率 | 「还没开始采集」 | 相邻两次评分间隔 ≥ N 天且后一次为「记住了」的比例，N 先取 7，且要求样本量 ≥ 30 才显示 |

首次答对率的分母口径要写死：只算至少有过一次评分事件的词。把从没复习过的词算进
分母，会让这个比率永远是 0。

### 6.2 界面

`stats_panel.py` 的四张卡不动，柱图改成两组：新增（`entries`）与复习（`review_events`）。
两组同轴会失真（量级可能差十倍），做法是新增用柱、复习用柱但标在自己的行，或者
干脆做成两个小图。建议后者，一行放两个 150px 高的图，与现在的布局兼容。

`review_stats.summary_text()` 的文案要跟着改：「首次答对率与长期记忆率需要复习历史，
这一版还没开始采集」这句在 v1.9 之后要变成实际数字，或者在样本不足时说
「样本还差 N 个」。

## 七、要改的文件

| 文件 | 阶段 | 改动 | 规模 |
| --- | --- | --- | --- |
| `app/core/review.py` | 一、二 | 0 间隔分支；常量收拢；`is_mastered()` | 小 |
| `app/core/repository.py` | 一、三 | `_fetch_existing` 取 `archived_at`；`_update_row` 复活时补 `review_due`；三个写入点接历史表；`apply_review` 返回值语义 | 中 |
| `app/core/db.py` | 三 | `SCHEMA_VERSION` 8；DDL 加表与两个索引 | 小 |
| `app/core/review_stats.py` | 一、四 | 三条 SQL 加归档过滤；`summary()` 加 `include_archived`；新增历史指标函数 | 中 |
| `app/ui/review_dialog.py` | 一、三 | 评分闸门；`session_id`；每次评分取最新时钟 | 小 |
| `app/ui/stats_panel.py` | 一、四 | 「已掌握」改用统一口径；柱图三态；新增两项指标 | 中 |
| `app/ui/main_window.py` | 一 | `_open_review()` 早退；`closeEvent` 等线程（P2） | 小 |
| `app/core/exporter.py` | 三 | JSON 导出排除历史表（与 `JSON_EXCLUDED_FIELDS` 同理） | 小 |
| `scripts/selfcheck.py` | 全部 | 补第四节的五条断言，加历史表写入与幂等断言 | 中 |
| `scripts/gui_smoke.py` | 一 | 复习场景改走按钮事件；补连点与连点分页断言 | 中 |
| `app/core/changelog.py` / `CHANGELOG.md` | 发布 | 新版本条目 | 小 |

## 八、不需要动的模块

明确列出来，免得下一轮从这些地方开始「重构」。

- `app/core/db.py` 的连接、事务、备份、恢复：写得很稳，改动收益最小风险最大。
- `app/ui/workers.py`：线程模型与生命周期都对，`_ACTIVE` 持有引用这个细节已经踩过坑
  并修好。
- `app/security/keystore.py`、`app/core/log.py`：密钥与脱敏都是主动设计，没有发现缺口。
- `app/providers/*`：兜底策略与确定性失败的区分是对的。
- `app/core/importer.py`、`app/core/exporter.py` 的格式实现：与本次问题无关。
- `main_window.py` 的拆分：4111 行确实长，但它的复杂度来自入口多而不是模块耦合。
  按文件拆只会把「一个窗口的十几个入口」藏进不同文件，调试时更难找。

## 九、验收标准

每一条都可执行，不写「感觉正常」。

1. `selfcheck` 里 `summary()["mastered"] == state_counts()["mastered"]` 在
   「正常已掌握 + 归档已掌握 + 新词」三条数据上成立。
2. 归档往返之后评分一次，`review_interval > 0` 且 `review_due` 晚于操作时刻。
3. 连点两次评分按钮，只有一个词条的 `review_count` 变化；`review_events` 只多一条。
4. 连点两次「复习」分段，`content.count()` 不变。
5. 编辑归档词的备注后，该词的 `review_due` 或 `archived_at` 至少一个非空。
6. 同一 `(session_id, entry_id, grade)` 提交两次，`review_events` 只有一行，
   `entries` 的复习四列只推进一次。
7. 空库上统计页可渲染，四项卡为 0，两项新指标显示「从这一版开始采集」。
8. CI 四个套件全绿，且朗读断言在无声卡环境是跳过而不是失败（AUDIT-008 修完）。
9. 老库（v1.8 的库）直接打开，`review_events` 建出来且为空，四个旧指标数字不变。

## 十、风险与回退

| 风险 | 应对 |
| --- | --- |
| 历史表写失败导致评分也跟着失败 | 历史与状态在同一事务里，要么都成要么都不成。写失败时界面停在原处并说明（现有 `_grade` 的异常分支已经是这个行为） |
| 唯一键设计过严，导致合法的重复评分被吞 | 唯一键包含 `session_id`，新一轮复习是新会话，不会互相阻塞 |
| 统计改造后数字变大或变小，用户以为出错 | 版本说明里写清楚「统计口径修正，已归档的词不再计入掌握数」，并在统计页副标题里给一句解释 |
| 回退到 v1.8 | 历史表是增量表，v1.8 不认识它也不会报错；统计退回旧口径（含归档词）。数据不损 |
| 历史表无限增长 | 一条评分一行，千词库跑一年约几万行，索引足够。不做定期清理，用户可能想看长期趋势 |

## 十一、排期建议

不给绝对时间，给相对顺序与可并行点。

1. 阶段四条 P0 可以并行做，彼此不冲突。注意「一张不会被评两次」在阶段一之后仍然
   只是重画的副作用，靠 `gui_smoke` 那条断言守着；真正的幂等要等阶段三的表约束。
2. 阶段二的常量收拢做完再进阶段三。表结构里要写 `ease_before/after`，这一阶段
   定义的常量会直接用上。
3. 阶段三先只写不读，跑满一两次真实复习之后再进阶段四。
4. 阶段四的界面改动与统计函数改动分开提交，便于单独回退。

## 十二、一句话总结

v1.9 的价值不在历史表本身，而在于把「复习」「归档」「统计」三处的口径收成一份。
不做这一步，历史表只会把三个已有的口径分歧复制到第四处。
