# ArcQuill v1.8.0 测试覆盖与缺口

> 2026-12-06 更新：下文保留审查时的覆盖判断。建议补充的统计口径、归档往返、真实点击、
> 会话重复构造与归档词编辑 5 类断言已落地。当前完整复测为 823 / 378 / 66 / 5 / 4，
> 迁移测试已加入 CI 配置；执行环境、反向验证与未完成项见 [v1.8.1 验收记录](ARCQUILL_V1.8.1_VALIDATION.md)。

配套文档：`ARCQUILL_V1.8_CODE_AUDIT.md`（问题详情）、`ARCQUILL_V1.8_RISK_MATRIX.md`
（优先级）。本文件只回答两件事：现在的测试真的守住了什么，以及十个业务场景里哪些
没人守。

## 一、现状

| 套件 | 条数 | 守什么 | 环境依赖 | 在 CI 里 |
| --- | --- | --- | --- | --- |
| `scripts/selfcheck.py` | 804 | 数据层、规则、打包资源、复习算法 | 需要 Windows、离线词库、SAPI | 是 |
| `scripts/gui_smoke.py` | 373 | 界面装配、交互路径、三类页面切换 | `QT_QPA_PLATFORM=offscreen` | 是 |
| `scripts/http_smoke.py` | 66 | 接口协议、错误翻译、报告提交 | 本地起 HTTP 服务 | 是 |
| `scripts/lock_check.py` | 5 | 单实例锁 | 需要子进程 | 是 |
| `scripts/check_migration.py` | 4 | 数据目录迁移 | 需要临时 HOME | 否 |
| `scripts/check_trim.py` | 按产物 | 裁剪后仍被引用的库 | 需要已打包产物 | 否 |
| `scripts/mutation_check.py` | 176（2026-10-29 记录） | 断言捕获变异的能力 | 就地改源码，串行 | 否 |
| `scripts/ablation_check.py` | 33（同上） | 每项功能移除后是否有断言变红 | 就地改源码，串行 | 否 |
| `scripts/prove_checks.py` | 按用例 | 一次性自证「新断言能失败」 | 就地改源码 | 否 |

条数上不小，但条数不是覆盖率。下面按「断言实际断言了什么」来看。

## 二、有效性评估

### 2.1 做得好的

测试驱动真链路，不用替身。 `gui_smoke` 的复习场景走真仓储
（`gui_smoke.py:3185-3280`），「点评分」这一下真的改库、真的推进 SM-2；`selfcheck`
的补列测试真的造一个没有 `collocations_json` 的旧库再升级（`selfcheck.py:924-978`）。

有运行期自证。 `gui_smoke` 每次跑完会把一项观测故意改错，确认判定循环会报红
（`gui_smoke.py:4674-4688`）。这比「写了断言就算」强一层，因为它同时验证了判定器
本身没坏。

边界有一批专门的断言。 回滚（`selfcheck.py:1144-1199`、`3933-3973`）、
FTS 条数失配、恢复流程（`1688-1737`）、迁移四例（`check_migration.py:125-129`），
这些是真正容易写坏又不容易发现的地方。

### 2.2 明显偏弱的地方

一，统计模块零覆盖。 `grep review_stats scripts/selfcheck.py` 没有任何命中。
`review_stats.summary()` 的三条 SQL 一条断言都没有，这直接解释了为什么
AUDIT-001（未过滤归档词）能一路发布出来。

二，统计页的断言只判「是不是数字」。

```python
# gui_smoke.py:2839-2841
results["统计页四张卡都有数"] = all(
    card.text().isdigit() for card in window.stats._cards.values()
)
```

四张卡显示 `0 0 0 0` 也能过。这条断言守的是「标签没塌成空白」，而它被读成了
「统计正确」。类似地，「七日图有七列」只判列数，不判数值。

三，复习场景绕过了按钮。 `gui_smoke` 直接调 `dlg._grade(REMEMBERED)`
（`3250` 附近），因此按钮层的事件路径（连点、双击、禁用状态）完全没有覆盖。
AUDIT-003 初看像落在这个空档里，复核后发现真实事件顺序下不可触发；但那个结论是靠
临时写的探针补出来的，不是靠这套测试守住的，空档本身仍然存在。

四，环境依赖的断言没有兜底。 `selfcheck.py:7098-7105` 的朗读断言依赖音频设备，
在 CI 上必红（AUDIT-008）。一条断言如果在某个合法环境里必然失败，它就不再是判据，
而是噪音。

五，两套重型测试不在 CI，且本轮未跑。 变异 176 项与消融 33 项的上次记录停在
2026-10-29（v1.3.1）。之后经过 v1.4 到 v1.8 五个版本、约 4700 行新增测试代码，
这两套是否还能捕获变异是未知的。按项目自己的记忆文件，历史上出现过「变异锚点随
重构失效，检测器在干净仓库上误报残留」的先例。

六，`prove_checks.py` 是一次性工具。 脚本头注释写着「临时工具，用完即删」，
它验证的是「新断言能失败」。这件事只在写断言的那一刻做过一次，没有纳入回归。
AUDIT-008 说明这个缺口是实际的：一条新断言在本机能过、在 CI 必红，当时没有人
在第二种环境里验过它。

## 三、十个业务场景逐条判定

| # | 场景 | 现状 | 证据 | 结论 |
| --- | --- | --- | --- | --- |
| 1 | 新词不计入已复习数量 | 逻辑正确（`review_count > 0`），但没有断言 | `review_stats.py:31` | 缺断言 |
| 2 | 归档词不计入当前复习计划 | 已覆盖 | `selfcheck.py:7222-7225`（不进队列）、`7243-7248`（词性/标签计数）、`repository.py:880-906`（两个查询都带 `archived_at = ''`） | 覆盖充分 |
| 3 | 归档且已掌握的词不计入掌握数量 | 未覆盖，且当前行为违反 | `review_stats.py:34-38` 无归档条件；筛选侧 `repository.py:66-67` 有 | 缺测试，已有缺陷 |
| 4 | 恢复归档词后统计正确更新 | 部分覆盖 | `selfcheck.py:7263-7267` 只断言 `archived_at`、`review_due`、`review_interval == 0`、条数；不查统计卡；且未发现「恢复后评分为 0 间隔」 | 缺测试，已有缺陷 |
| 5 | 同一复习结果重复提交不重复记录 | 无记录表，因此无「重复记录」；但状态会被推进两次 | `repository.py:908-951` 无幂等键；界面无闸门 | 缺测试，已有缺陷 |
| 6 | 空数据库正常展示统计页 | 未直接覆盖 | `gui_smoke` 的统计场景跑在已有数据的窗口上；本轮临时库验证了空库可渲染（四卡 `0 0 0 0`，副标题「生词本还是空的」，七列柱图） | 缺测试（当前行为正常） |
| 7 | 数据库写入失败不产生半完成状态 | 已覆盖 | `selfcheck.py:1144-1199`（重建失败整体回滚）、`3933-3973`（索引写失败后回滚、主表不留半成品） | 覆盖充分 |
| 8 | 网络超时不会导致主界面卡死 | 部分覆盖 | `http_smoke.py` 只验 provider 层的超时文案与异常翻译；没有「主线程未被阻塞」的界面层断言 | 缺一半 |
| 9 | Windows 语音调用失败不影响其他功能 | 缺 | `selfcheck.py:7098-7105` 只测引擎可用性与耗时；`gui_smoke` 不测朗读失败路径；`main_window._speak`（`2288-2295`）只有状态栏提示，没有断言 | 缺 |
| 10 | 升级数据库后原有词汇数据保持完整 | 覆盖较好 | `selfcheck.py:924-978`（旧库补列）、`2237-2283`（补列并回填提示词版本）、`1688-1737`（恢复后旧数据不再存在）；`check_migration.py` 四例 | 覆盖充分 |

三条覆盖充分、五条缺断言、两条缺一半。缺的两条里有三条对应的是已确认缺陷，说明
不是「没人有空写测试」，而是这些路径在写的时候就没有被当成需要守的东西。

## 四、最值得补的五个测试

按「能同时守住多个问题」排序。全部落在现有套件的临时库里，不需要新框架。

### 4.1 统计口径一致性

守住 AUDIT-001 与 AUDIT-006。

```python
# scripts/selfcheck.py，归档段落之后
_normal = _make(count=4, interval=40.0)            # 正常已掌握
_archived = _make(count=4, interval=40.0, archived=True)  # 归档已掌握
_fresh = _make(count=0)
_stats = review_stats.summary(_conn)
_counts = _repo.state_counts(now)
check("统计卡的已掌握与筛选器一致",
      _stats["mastered"] == _counts[STATE_MASTERED], f"{_stats['mastered']}/{_counts[STATE_MASTERED]}")
check("已复习数不含归档词",
      _stats["reviewed"] == 2, str(_stats["reviewed"]))
```

这条断言的价值在于它是「两处必须一致」的证明，而不是「等于某个数」。改口径时它
会强迫两处一起改。

### 4.2 归档往返之后还能正常复习

守住 AUDIT-002。

```python
_repo.archive(_id, _now)
_repo.unarchive(_id, _now)
_repo.apply_review(_id, _rv.REMEMBERED, _now)
_row = _repo.get_by_id(_id)
check("恢复后第一次评分产生正的间隔", _row.review_interval > 0, str(_row.review_interval))
check("恢复后第一次评分不会立刻再到期",
      _row.review_due > _rv.format_timestamp(_now), _row.review_due)
```

### 4.3 一次点击只推进一张

这条起初是为了守住 AUDIT-003。复核之后 AUDIT-003 不成立（真实事件循环下第二下落在
空白控件上），所以这条断言现在是绿的。留着它的理由变了：不变式目前靠「每评一张就
整块重画」这条巧合维持，一旦有人给评分加快捷键或改成「评完停在原地」，巧合就没了。

```python
# scripts/gui_smoke.py，复习场景内
_dlg._reveal()
_btn = {b.text(): b for b in _dlg._grade_buttons}["记住了"]
_pos = _btn.mapTo(_dlg, _btn.rect().center())
_click_at(_dlg, _pos)                    # 第一下：普通按下松开
app.processEvents()                      # 真实节奏：延迟删除在这时跑完
_click_at(_dlg, _pos, double=True)       # 第二下：落在「此刻」该坐标上的控件
check("一次点击只推进一张",
      sum(1 for e in _reload() if e.review_count == 1) == 1,
      f"graded={_dlg.graded}")
```

`_click_at` 的实现要点有三条，缺一条结论就不作数：每次点击前用 `childAt` 重新取
该坐标下最深的子控件；用 `QApplication.sendEvent` 投递而不是 `QTest.mouseClick(widget)`；
两次之间跑一次 `processEvents()`。本轮前两个双击探针分别栽在后两条上（一次段错误，
一次得出相反的结论）。

### 4.4 复习页不重复构造

守住 AUDIT-004。

```python
_before = window.content.count()
window.btn_page_review.click()
window.btn_page_review.click()
check("连点复习不会多挂一页", window.content.count() == _before + 1, str(window.content.count()))
check("复习实例没有被替换", window.review is _first, "实例已换")
```

### 4.5 归档词被编辑后的状态归属

守住 AUDIT-005。这条的写法要点是不许落在中间态，而不是断言某个具体状态。

```python
_repo.archive(_id, _now)
_entry = _repo.get_by_id(_id)
_entry.notes = "补一条备注"
_repo.upsert(_entry)
_entry = _repo.get_by_id(_id)
check("编辑归档词之后它落在某个明确状态里",
      bool(_entry.review_due) or bool(_entry.archived_at),
      f"due={_entry.review_due!r} archived={_entry.archived_at!r}")
```

## 五、测试体系本身要改的四件事

1. 统计模块要有测试。 现在 `review_stats.py` 是唯一一个零断言的核心模块，
   而它负责页面上四个用户会看的数字。
2. 统计页的断言要从「是不是数字」升到「是不是这个数」。 `isdigit` 这一层
   只防渲染塌陷。
3. 复习场景要走按钮。 只要还直接调 `_grade()`，按钮层的重复触发就永远测不到。
4. 带环境依赖的断言要能自报「跳过」。 AUDIT-008 的教训：一条在合法环境下
   必然失败的断言，会让整个门禁失去意义。

## 六、关于变异与消融

两套的定位是对的（发版前手跑，不进 CI），但有两个操作前提必须写进发版流程：

- 跑之前确认没有别的测试在跑。它们就地改源码，并行会互相污染，历史上出现过
  「中止后台变异任务导致 `main_window.py` 留在变异态，两套回归各报假失败」。
- 跑完要核对工作区逐字节还原。不能只看退出码。

本轮未跑这两套，因此报告里给出的 176 与 33 是 2026-10-29 的历史数字，不能当作
v1.8.0 的当前能力。这一点在风险矩阵里已经记为 P1 的附带项。
