# ArcQuill v1.8.0 代码审查报告

> 2026-12-06 收口说明：AUDIT-001、002、004～009 纳入 v1.8.1；AUDIT-003 复核不成立，
> AUDIT-010～012 仍待验证。原审查证据保留，当前验证与发布状态见 [v1.8.1 验收记录](ARCQUILL_V1.8.1_VALIDATION.md)。

审查对象：`https://github.com/whitede22/ArcQuill`，tag `v1.8.0`，提交 `04fc983`。
审查时间：2026-11-15。
审查范围：`app/` 19,000 行源码、`scripts/` 六个测试脚本、`ArcQuill.spec` 与 `build.py`。

## 修复状态（同日）

审查完成后按风险矩阵动手修了一轮。这一节是结果，正文保持审查当时的原貌。中途
推翻的一条（AUDIT-003）在正文里留着推翻过程，因为那个过程本身比结论有用。

| 编号 | 状态 | 改动位置 | 证据 |
| --- | --- | --- | --- |
| AUDIT-001 | 已修复 | `review_stats.py` 三条 SQL 补 `archived_at = ''` | 统计与列表同口径，`avg` 由 17.7 回到 6.5 |
| AUDIT-002 | 已修复 | `review.py` 的 `sm2()` 加 0 间隔分支 | 恢复归档后第一次评分给出 1 天间隔 |
| AUDIT-004 | 已修复 | `main_window.py` 的 `_open_review()` 加在页判断 | 连点两次分段，实例与页数都不变 |
| AUDIT-005 | 已修复 | `repository.py` 的 `_update_row()` 复活时补 `review_due` | 归档词改备注后落回「到期待复习」 |
| AUDIT-006 | 已修复 | `repository.py` 改为从 `review_stats` 导入阈值 | 判据只剩一份，间隔够次数不够不再算已掌握 |
| AUDIT-007 | 已修复 | `entries_added_between()` 的 `archived` 改成三态，柱图传 `None` | 今天新增 3 条，柱图也是 3 条 |
| AUDIT-008 | 已修复 | `speech.py` 加 `output_devices()`，自检据此区分「没端点」与「没出声」 | 本机有端点仍走严格判据；无端点时跳过 |
| AUDIT-009 | 已修复 | `main.py` 把日志摆到迁移之前；`config.py` 失败留痕并告知 | 顺序与注释一致，失败分支有 error 日志与弹窗 |
| AUDIT-003 | 不修复 | 无代码改动 | 复核不成立；加闸门是死代码，理由见正文该节 |

测试从 804 项增到 823 项（selfcheck）、373 项增到 378 项（gui_smoke），全绿。
新增断言逐条都先跑红再修。

## 审查方法与边界

本轮只读代码，不改源码。所有结论分三类标注：

| 标注 | 含义 |
| --- | --- |
| 已确认 | 有可执行证据，或代码路径唯一且已逐行核对 |
| 待验证 | 代码看起来有问题，但受环境或时序限制未能复现，结论不作为定论 |
| 已核对正常 | 逐项读过，没有发现问题，列出以免下一轮重复劳动 |

验证一律在 `%TEMP%` 下新建的数据目录里进行，通过 `ARCQUILL_HOME` 指向临时路径，
真实数据目录 `~/.arcquill` 全程没有被打开过。共跑了六个探针脚本，本报告里的数字
全部来自这些脚本的实跑输出，不是推算。

---

## 一、结论摘要

按严重程度排序，共 8 个已确认问题、1 个复核后不成立、3 个待验证项。

| 编号 | 问题 | 严重程度 | 影响数据 | 可复现 |
| --- | --- | --- | --- | --- |
| AUDIT-001 | 统计摘要未排除归档词，与列表口径矛盾 | 高 | 否 | 是 |
| AUDIT-002 | 恢复归档词后间隔为 0，该词永久到期 | 高 | 是（复习进度） | 是 |
| AUDIT-004 | 连点「复习」分段泄漏会话实例，该轮成绩不入统计 | 中 | 否 | 是 |
| AUDIT-005 | 归档词被编辑后回到生词本，但不进入任何复习状态 | 中 | 是（复习计划） | 是 |
| AUDIT-008 | 朗读断言在无声卡机器必红，v1.8.0 发布提交的 CI 是失败状态 | 中 | 否 | 是 |
| AUDIT-006 | 「已掌握」有两套定义，统计卡与筛选各用一套 | 低 | 否 | 否（口径已分叉） |
| AUDIT-007 | 近七日新增柱图排除归档词，历史会因归档而减少 | 低 | 否 | 是 |
| AUDIT-009 | 数据目录迁移失败是静默的，且日志初始化顺序与注释相反 | 低 | 否 | 否（需构造故障） |
| AUDIT-003 | 连点评分缺少幂等闸门（复核后判定用户不可触发） | 低 | 否 | 否 |
| AUDIT-010 | 复习会话用打开那一刻的时钟，跨天不刷新 | 低（待验证） | 否 | 未复现 |
| AUDIT-011 | 接口失败时最长阻塞 90 秒且无法取消 | 低（待验证） | 否 | 未复现 |
| AUDIT-012 | 关闭窗口不等待后台线程结束 | 低（待验证） | 未确认 | 未复现 |

其中两条会直接影响复习结果的准确性：AUDIT-002、AUDIT-001。
一条会让用户以为「数据丢了」：AUDIT-005（词在列表里，但永远不再被复习，也筛不出来）。

---

## 二、数据库与数据安全

### 2.1 连接生命周期

已核对正常。

`db.connect()` 用默认的 `check_same_thread=True`（`app/core/db.py:322-340`），后台任务
一律走 `Repository.clone()` 另开连接（`app/core/repository.py:245-258`），worker 里
`finally` 关闭（`app/ui/main_window.py:2204-2210`）。这条纪律是硬的：放宽成 False 会让
两个线程在同一条连接上提交，CPython 不报错但事务互相踩。

`Repository.clone()` 对内存库直接拒绝（`repository.py:256-257`），避免了「另开一条
空库」这种最难查的退化。

### 2.2 事务与回滚

已核对正常，且覆盖良好。

`upsert`、`delete`、`apply_review`、`archive`、`unarchive` 全部是显式 `try/except
rollback`（`repository.py:285-296`、421-428、942-951、968-977、991-1001`）。关键点是
它们都先回滚再抛出，否则连接停在 `in_transaction=True`，下一次任意成功操作的
`commit()` 会把半成品带出去。

`init_db` 把补列、FTS 重建、版本推进包在同一个 `BEGIN IMMEDIATE` 里
（`db.py:390-438`），失败整体回滚。`rebuild_fts` 刻意不自己提交（`db.py:272-296`），
否则 DROP 被提交后回滚只能撤掉 CREATE，留下一个「不存在但检查看不见」的索引。

selfcheck 有三处专门验这条：重建中途失败整体回滚（`scripts/selfcheck.py:1144-1199`）、
索引写入失败后不悬挂（`3933-3973`）。

### 2.3 Schema 升级对旧数据的影响

已核对正常。这是本次审查里我做过最多推演的一块，结论是不会破坏旧数据。

三条保险分开生效：

1. `entries` 的补列登记在 `ENTRIES_ADDED_COLUMNS`（`db.py:21-48`），`_ensure_columns`
   比对真实表结构而不是信任 `meta.schema_version`（`db.py:343-360`）。
2. `prompt_version` 只在「刚刚补出这一列」时回填（`db.py:393-401`），不会把已标注的
   行重新说成新版生成。
3. FTS 是派生数据，列集变化整表重建（`db.py:405-417`），重建源是 `entries`，
   不丢内容。

`SCHEMA_VERSION = 7`（`db.py:12`）只用于记录，升级判据不依赖它，所以「版本号没推进
但结构已变」不会导致静默失效。

唯一可注意的边角：把一份更高版本的库恢复进来（例如将来 v1.9 的备份），当前版本
的 `init_db` 会把 `meta.schema_version` 改写成 7，属于降版本标注。数据不损，但下次
升回 v1.9 时版本号已经不可信。见 AUDIT-009 的建议。

### 2.4 备份、恢复与迁移

备份（`db.py:441-489`）先写 `.tmp`、用 `integrity_check` 校验、再 `os.replace`，且备份
库建成 `journal_mode=DELETE` 单文件。这三点都是必要的，缺任何一条都会产出「看起来
正常但内容缺失」的备份。

恢复（`app/main.py:228-261`）顺序正确：保护性备份、`wal_checkpoint(TRUNCATE)`、关连接、
替换。失败分两种情形带 `conn_closed` 标志（`db.py:523-550`），界面据它说两种不同的话
（`main_window.py:4021-4039`），这条设计是对的：替换失败后连接已关，还说「数据没有
被改动」会引着用户继续操作，而之后每次读写都会抛 `ProgrammingError`。

迁移见 AUDIT-009。

### AUDIT-009：数据目录迁移失败是静默的，且日志初始化顺序与注释相反

- 严重程度：低
- 涉及文件：`app/main.py`、`app/config.py`
- 具体代码位置：`app/main.py:184-193`；`app/config.py:193-221`
- 问题描述：

  `main()` 的第一步是迁移，第二步才是初始化日志：

  ```python
  # app/main.py:185-189
  # 日志要在迁移之前就位：迁移是会动用户数据的操作，它失败的那一次
  # 最需要留痕，而它恰好发生在所有正常路径之前。
  migrated = migrate_legacy_home()
  ensure_dir()
  setup_logging(APP_DIR)
  ```

  注释说的是「日志要在迁移之前就位」，代码却把 `migrate_legacy_home()` 排在了
  `setup_logging()` 之前。两者不一致，而且实际生效的是代码：迁移失败时没有任何
  日志落盘。

  与之配套的第二处：`_migrate_from()` 捕获 `OSError` 后直接 `return False`
  （`config.py:207-208`），校验不过时删掉半成品库再 `return False`
  （`config.py:210-218`）。两条失败路径都不留痕、不告知用户。
- 触发条件：旧目录存在但复制失败（磁盘满、权限、文件被占用），或复制过来的库
  `integrity_check` 不过。
- 影响范围：用户升级后看到的是一个空的生词本，没有任何提示说明「你的词在
  `~/.quill` 里」。用户很可能直接开始重新录入。数据实际没丢，旧目录按设计保留，
  但对用户来说那和丢了没区别。
- 当前是否可以复现：未复现（需要构造磁盘故障）。结论来自代码路径，标注为已确认的
  设计缺陷，而不是已复现的故障。
- 建议修复方案：把 `setup_logging(APP_DIR)` 提到 `migrate_legacy_home()` 之前，与
  注释对齐；`_migrate_from` 的失败分支写一条 `log.error`，并在返回值里区分「没得迁」
  与「迁失败」；`main()` 对「迁失败」弹一次告知框，告诉用户旧目录在哪。
- 建议增加的测试：`check_migration.py` 加一例「目标目录只读 / 复制中断」，
  断言 `migrate_legacy_home()` 返回的失败原因非空，且日志文件里有对应记录。

---

## 三、复习系统

### 3.1 算法是否重复实现

已核对正常，只有一份。

`sm2()` 在 `app/core/review.py:38-65`，是纯函数，不碰库不碰时钟。
`apply_review()`（`repository.py:908-951`）是唯一调用点。`review_dialog._grade()`
不自己算间隔，只把评分交给仓储。没有第二处实现。

评分档位常量也只有一份（`review.py:13-25`），`EASY=3` 明确不进 SM-2，传进去会抛
`ValueError`（`review.py:63-65`），这条是刻意的，防止「归档了但还在队列里」。

### 3.2 状态定义

四个分面（全部 / 到期 / 还没复习 / 已掌握 / 已归档）共用唯一判据
`_matches_state`（`repository.py:51-74`），并且归档在第一行就分流：
`if archived: return False`，因此归档词不会被算进「已掌握」。这一点设计是对的。

问题出在「已掌握」的阈值有两套，见 AUDIT-006。

### AUDIT-002：恢复归档词后间隔为 0，该词永久到期

- 严重程度：高
- 涉及文件：`app/core/repository.py`、`app/core/review.py`
- 具体代码位置：`repository.py:980-1002`（`unarchive`，第 993-996 行写入
  `review_interval = 0`）；`review.py:55-62`（`sm2` 的 `REMEMBERED` 分支）
- 问题描述：

  `unarchive()` 把词放回队列时把间隔清零，但保留 `review_count`：

  ```python
  # repository.py:992-997
  cur = self.conn.execute(
      "UPDATE entries SET archived_at = '', review_due = ?, "
      "review_interval = 0, updated_at = ? "
      "WHERE id = ? AND archived_at != ''",
      (stamp, stamp, entry_id),
  )
  ```

  `sm2()` 在 `count >= 2` 时走「间隔乘难度因子」：

  ```python
  # review.py:55-62
  if grade == REMEMBERED:
      if count == 0:
          new_interval = FIRST_INTERVAL
      elif count == 1:
          new_interval = SECOND_INTERVAL
      else:
          new_interval = interval * ease
  ```

  两个条件一撞，结果就是 `0 * 2.5 = 0`。恢复后的第一次评分把间隔算成 0 天，
  `due_timestamp(now, 0)` 等于 `now`，这个词立刻又到期。

- 触发条件：任何一次「归档、放回生词本、再评一次分」。
- 影响范围：这个词永远停在 0 间隔、永远显示为到期，每次复习都会出现，且
  `review_count` 一路涨到 5、6、7，而间隔永远是 0。用户看到的是「我明明记住了，
  它还在」。同时它永远进不了「已掌握」（该判据要求间隔 ≥ 21 天）。
- 当前是否可以复现：是。探针在临时库上执行 `unarchive` 后评一次「记住了」：

  ```
  恢复后: {'archived_at': '', 'review_due': '2026-11-15 12:00:00',
           'review_count': 4, 'review_interval': 0.0}
  恢复后评一次「记住了」: {'review_count': 5, 'review_interval': 0.0,
                          'review_due': '2026-11-15 12:00:00'}
  ```

  到期时间与操作时刻完全相同，即「立刻再次到期」。
- 建议修复方案：两条路选一条，建议走第一条。

  1. 在 `sm2()` 里把「间隔无效」当成「从头开始」：`count >= 2` 且 `interval <= 0`
     时返回 `FIRST_INTERVAL`。理由是 `0 * ease = 0` 本身就不是 SM-2 的语义，
     任何来源的 0 间隔都该走重新起步。
  2. 在 `unarchive()` 里把 `review_interval` 设成 `FIRST_INTERVAL` 而不是 0。

  两条都要配一条回归断言。只改一处而另一处留着，同样的输入还会从别的路径进来。
- 建议增加的测试：`selfcheck.py` 的归档段落（`7252-7270`）里加三步：先 `unarchive`，再
  `apply_review(REMEMBERED)`，然后断言 `review_interval > 0` 且 `review_due` 晚于
  操作时刻。

### AUDIT-003：连点评分缺少幂等闸门（复核后判定用户不可触发）

- 严重程度：低（初判为高，复核后降级。理由见「当前是否可以复现」）
- 涉及文件：`app/ui/review_dialog.py`
- 具体代码位置：`review_dialog.py:412-442`（`_grade`）、`463-467`（`_advance`）、
  `202-220`（`_render`）
- 问题描述：

  `_grade()` 做完评分后调 `_advance()`，`_advance()` 把 `_index` 加一并重画整个面板。
  全过程没有任何「这一张已经评过」的闸门：

  ```python
  # review_dialog.py:437-442
  self._graded += 1
  if grade in self._ratings:
      self._ratings[grade] += 1
  self._advance()
  ```

  `_grade()` 开头只判 `entry is None or entry.id is None`（`412-415`），而 `_index`
  已经前进，第二次进入时 `current_entry` 是下一张。所以「同一个动作被执行两次」在
  这个函数内部没有任何防线，全部依赖「第二次点击不会落到评分按钮上」。
- 触发条件：需要一个能被派发到评分按钮上的第二次点击。
- 影响范围：若真的发生，下一张词会被评上一次用户没看过它内容的评分，进度被推进而
  用户不知情。
- 当前是否可以复现：不成立。这一条初判为高，复核后推翻，过程记录在这里，因为
  它正说明「派发方式写错会得出相反结论」。

  初版探针（`probes/05_double_click_real_dispatch.py`）在两次点击之间手动调了
  `dlg._reveal()`，于是第二下必然落在重画出来的评分按钮上，得到「评掉两张」。
  但真实双击不会在中途翻面：`_advance()` 把 `_revealed` 置回 `False`，画的是
  正面，那一带没有评分按钮。

  按事件循环的真实顺序重放（`probes/07_true_double_click.py`，第一下之后转一轮
  事件循环，再投递第二下）：

  ```
  评分按钮中心（对话框坐标）=(505,528) 命中=QPushButton「记住了」
  第一下之后：QWidget obj=-
  结果: w0=1/1.0, w1=0/0.0, w2=0/0.0, w3=0/0.0  graded=1 当前=w1
  ```

  第二下落在内容区的空白 `QWidget` 上，不产生任何评分。

  这个判定不能只靠一次运行，因为「第二下落在哪」取决于布局重算与延迟删除的相对
  时机。`probes/09_click_second_dispatch_matrix.py` 把第一下之后的状态拆成三种，
  每种重复六次，每次独立库文件：

  | 第一下之后 | 第二下命中 | 评掉几张 |
  | --- | --- | --- |
  | 处理 DeferredDelete 再转事件循环（真实顶层循环） | 空白 QWidget 6/6 | 1 张 6/6 |
  | 只 processEvents（旧按钮尚未销毁） | 空白 QWidget 6/6 | 1 张 6/6 |
  | 同帧不转事件循环 | 旧按钮 6/6 | 2 张 6/6 |

  只有最后一行会误伤。只要事件循环转过一轮，布局重算之后旧按钮就不再占据这个
  坐标，第二下落不到它身上。真实鼠标的两次点击之间必然返回事件循环，Qt 也会在
  投递下一个原生事件之前处理 `DeferredDelete`，所以用户走不到第三行那条路径。
  它仍是「外部调用方在同一帧里合成两次点击」时会踩到的形状，因此不变式用测试守，
  不靠重画这条细节。

  另外两条同族路径一并排除了：双击「显示答案」的第二下落在提示文字上
  （`probes/08_reveal_double_click.py` A 段，`graded=0`）；双击「太简单」只归档一张
  （同文件 C 段）。
- 建议修复方案：不修。写这条时建议加两行闸门，动手时发现加不了：`_grade()`
  每次从 `current_entry` 重新取词条，而评完必然 `_advance()`，同一个 id 根本进不来
  第二次，闸门永远不会触发。一个永不触发的分支只会在下一次读这段代码时骗人。

  真正要守的是不变式本身，那用测试守（见下一条）。等哪天评分不再重画、或者加了
  键盘快捷键，那条测试会先红，到那时再按实际形态设计闸门。
- 建议增加的测试：一条守住不变式的回归断言，走真实事件派发，对同一坐标连发两次
  点击，断言只有第一个词条的 `review_count` 变化。这条断言现在就是绿的，它的价值
  在于拦住将来的改动，而不是证明现在有 bug。

### AUDIT-010：复习会话用打开那一刻的时钟（待验证）

- 严重程度：低
- 涉及文件：`app/ui/review_dialog.py`
- 具体代码位置：`review_dialog.py:75-79`
- 问题描述：`self._now` 在构造时取一次，队列筛选与全部评分都用这一个读数。若用户在
  23:55 打开复习页、拖到第二天凌晨才评分，所有评分记录的到期时间都从 23:55 起算。
- 触发条件：会话跨过零点。
- 影响范围：到期日偏移几小时到一天，不影响正确性方向。
- 当前是否可以复现：未复现（需要跨天或注入时钟）。按代码推断，标注待验证。
- 建议修复方案：`_grade()` 里重新取一次 `datetime.now()`，或至少每天刷新一次。
  注意 `sm2` 只用到日期运算，用最新读数不会引入抖动。
- 建议增加的测试：注入固定时钟后模拟「打开时 23:55、评分时次日 00:05」，断言
  `review_due` 以次日为准。

### 3.3 重复提交复习结果

现状是：没有复习流水表，所以「重复记录」这个问题在数据层面不存在（没有记录可重）。
但状态会被推进两次，这是 AUDIT-003 的根因之一。仓储层的 `apply_review()`
（`repository.py:908-951`）是无条件推进，没有任何幂等键：

```
第 1 次: {'review_count': 0, 'review_interval': 0.0} -> {'review_count': 1, 'review_interval': 1.0}
第 2 次: {'review_count': 1, 'review_interval': 1.0} -> {'review_count': 2, 'review_interval': 6.0}
```

同一词条连调两次，间隔从 1 天跳到 6 天。这个行为在「一次会话一个词只评一次」的
前提下是对的，但它把防重的责任全部推给了界面。界面上「评完就整块重画」这条路径
确实挡住了重复，但那是重画的副作用，不是设计出来的闸门（见 AUDIT-003 的复核）。

---

## 四、统计系统

逐项核对了 `app/core/review_stats.py` 与 `app/ui/stats_panel.py`。用户此前怀疑
「部分统计 SQL 没有统一过滤归档词汇」，本轮实测确认：属实，且不止一处。

### AUDIT-001：统计摘要未排除归档词，与列表口径矛盾

- 严重程度：高
- 涉及文件：`app/core/review_stats.py`、`app/ui/stats_panel.py`
- 具体代码位置：`review_stats.py:28-41`（三条 SQL 全部没有 `archived_at` 条件）；
  `stats_panel.py:148-153`（`mastered` 卡直接取 `data["mastered"]`）
- 问题描述：

  三条 SQL 都扫全表：

  ```python
  # review_stats.py:28-41
  row = conn.execute(
      "SELECT"
      " COUNT(*) FILTER (WHERE review_due <> '') AS planned,"
      " COUNT(*) FILTER (WHERE review_count > 0) AS reviewed"
      " FROM entries"
  ).fetchone()
  mastered = conn.execute(
      "SELECT COUNT(*) FROM entries"
      " WHERE review_count >= ? AND review_interval >= ?",
      (MASTERED_MIN_COUNT, MASTERED_MIN_INTERVAL),
  ).fetchone()[0]
  avg = conn.execute(
      "SELECT AVG(review_interval) FROM entries WHERE review_count > 0"
  ).fetchone()[0]
  ```

  同一个页面上的四张卡，却有两套范围：

  | 卡 | 数据来源 | 是否含归档 |
  | --- | --- | --- |
  | 生词总数 | `repo.count()`（`repository.py:459-466`） | 否 |
  | 待复习 | `repo.due_count()`（`880-888`） | 否 |
  | 已掌握 | `review_stats.summary()["mastered"]` | 是 |
  | 已归档 | `repo.count_archived()` | 只算归档 |

  副标题用的 `planned`、`reviewed`、`avg_interval` 同样含归档。`planned` 之所以看起来
  正确，是因为 `archive()` 顺手清空了 `review_due`（`repository.py:969-973`），属于
  侥幸而不是过滤。
- 触发条件：只要归档过任何一个词。
- 影响范围：用户能直接看到自相矛盾的两个数：统计卡说「已掌握 1」，左栏状态下拉选
  「已掌握」却一条都没有。平均间隔也会被归档词的长间隔拉高。
- 当前是否可以复现：是。临时库放三条词（两条正常，一条已掌握且已归档）：

  ```
  reviewed  统计=3  正确=2
  mastered  统计=1  正确=0  （列表侧=0）
  avg       统计=17.7  正确=6.5
  planned   统计=2  库里 review_due 非空=2
  副标题原文：复习计划 2 个词，已开始复习 3 个，间隔 ≥ 21 天 1 个，平均间隔 17.7 天
  ```

  第二行的 `mastered` 是这条问题最刺眼的证据：统计卡与筛选器说的不是同一件事。
- 建议修复方案：给三条 SQL 统一加 `AND archived_at = ''`，并把「统计口径」抽成一
  个常量或视图，避免下一版再漏。更好的做法是让 `review_stats` 只接受一个
  `include_archived=False` 参数，默认不带，需要时显式传。

  注意 `planned` 不要顺手改成 `COUNT(*) FILTER (WHERE review_due <> '' AND
  archived_at = '')` 就完事，还要配一条断言证明「归档后 planned 减一」，否则下回
  有人把 `archive()` 里的 `review_due = ''` 删掉，这条过滤才会真正拦住。
- 建议增加的测试：`selfcheck.py` 加一段统计口径，构造「正常已掌握 + 归档已掌握 +
  新词」三条，断言 `summary()["mastered"] == state_counts()["mastered"]`，
  `reviewed` 与 `avg` 同样对齐。这条断言的写法本身就是「两处必须一致」的证明。

### AUDIT-006：「已掌握」有两套定义

- 严重程度：低
- 涉及文件：`app/core/repository.py`、`app/core/review_stats.py`
- 具体代码位置：`repository.py:48`（`MASTERED_INTERVAL = 21.0`）与 `repository.py:72-73`
  （判据只看间隔）；`review_stats.py:21-22`（`MASTERED_MIN_COUNT = 3` 且
  `MASTERED_MIN_INTERVAL = 21.0`）
- 问题描述：筛选器认为「间隔 ≥ 21 天」就是已掌握，统计卡额外要求「复习次数 ≥ 3」。
  两处各自写了常量和注释，都是「唯一判据」的措辞。
- 触发条件：数据里出现「间隔 ≥ 21 但次数 < 3」的行。正常 SM-2 推进不会产出这种
  组合（见下表），但导入、手改库、将来引入历史回放都可能产出。
- 影响范围：目前两套定义在真实数据上结论相同，所以用户看不到差别。风险在维护：
  下一版调整阈值时改一处就会立刻分叉。
- 当前是否可以复现：否（需要构造异常数据）。标注为口径分叉，不是现行 bug。
- 补充说明：SM-2 的间隔序列决定了这个边角很小。实测推进过程为
  `1 天、6 天、15 天、37.5 天`，次数与间隔是绑定的。
- 建议修复方案：`repository` 与 `review_stats` 共用一份判据。把
  `MASTERED_MIN_COUNT`、`MASTERED_MIN_INTERVAL` 挪到 `review.py`（复习语义的家），
  `_matches_state` 与 `summary()` 都从那里取。
- 建议增加的测试：构造 `(count=1, interval=30)` 的行，断言两个入口结论一致。

### AUDIT-007：近七日新增柱图排除归档词

- 严重程度：低
- 涉及文件：`app/ui/stats_panel.py`、`app/core/repository.py`
- 具体代码位置：`stats_panel.py:200`（`entries_added_between` 未传 `archived`，
  默认 `False`）；`repository.py:511-546`（默认 `archived=False`，第 534 行）
- 问题描述：

  ```python
  # stats_panel.py:200
  for entry in self._repo.entries_added_between(start=start, end=end):
  ```

  `entries_added_between` 的默认值只取未归档的行，于是「今天加了 3 个词、其中 1 个
  判了太简单」之后，柱图上今天只显示 2。
- 触发条件：当天新增的词被归档。
- 影响范围：历史数据会随时间降低。用户看到的「这周新增」不是当时的事实，而是「现在
  还在生词本里的那部分」。这不是崩溃，但属于口径错误：柱图标题写的是「新增」，
  而不是「现存」。
- 当前是否可以复现：是。临时库当天新增 3 条、归档 1 条之后：

  ```
  今天新增：库里 3 条，柱图口径 2 条
  ```
- 建议修复方案：柱图改为 `archived=None` 的「两边都要」语义，或直接按
  `created_at` 计数而不走 `entries_added_between` 的归档分支。`entries_added_between`
  目前的 `archived: bool` 二选一语义本身就不够用（导出需要「只导未归档」，图表需要
  「全都要」），建议改成三态。
- 建议增加的测试：`gui_smoke` 或 `selfcheck` 里断言「归档一条当天新增之后，
  柱图当天计数不变」。

### 4.4 逐项口径核对表

| 指标 | 位置 | 归档是否排除 | 与复习列表是否一致 | 结论 |
| --- | --- | --- | --- | --- |
| 总词汇量 | `repository.count()` | 是 | 是 | 正常 |
| 待复习数量 | `repository.due_count()` | 是 | 是 | 正常 |
| 已复习数量 | `review_stats.summary()["reviewed"]` | 否 | 否 | AUDIT-001 |
| 已掌握数量 | `review_stats.summary()["mastered"]` | 否 | 否 | AUDIT-001 |
| 平均复习间隔 | `review_stats.summary()["avg_interval"]` | 否 | 否 | AUDIT-001 |
| 每日新增词汇 | `stats_panel._daily_counts()` | 是 | 与 `count()` 一致 | AUDIT-007 |
| 每日复习数量 | 未实现 | 不适用 | 不适用 | 无流水表，刻意不做 |
| 已归档数量 | `repository.count_archived()` | 只算归档 | 是 | 正常 |

---

## 五、Qt GUI 与线程

### 5.1 线程模型

已核对正常。

网络与磁盘活全部走 `workers.submit()`（`app/ui/workers.py:81-109`），`QThreadPool`
执行，结果用信号回主线程。`submit()` 把任务登记进 `_ACTIVE` 持有引用
（`workers.py:101-106`），这一条解决的是「任务跑完了、界面毫无反应」那类间歇故障，
属于踩过坑之后写对的实现。

`Worker._emit` 包了 `except RuntimeError`（`workers.py:63-78`），退出路径上不再打
traceback。`QTimer.singleShot` 的三参形式配上 `_widget_alive()` 探活
（`main_window.py:105-121`），把 `--selfcheck` 那条路径上的
`Internal C++ object already deleted` 也堵住了。

### AUDIT-004：连点「复习」分段泄漏会话实例，该轮成绩不入统计

- 严重程度：中
- 涉及文件：`app/ui/main_window.py`、`app/ui/review_dialog.py`
- 具体代码位置：`main_window.py:1565-1588`（`_show_page`）、`1590-1609`
  （`_open_review`，没有「已经开着」的判断）
- 问题描述：

  `_show_page("review")` 每次都新建一个 `ReviewDialog` 并 `addWidget` 进内容区：

  ```python
  # main_window.py:1572-1583
  if page != PAGE_REVIEW:
      self._teardown_review()
  self._page = page
  ...
  if page == PAGE_REVIEW:
      self._open_review()
      return
  ```

  只有当目标页不是复习页时才拆旧的。而 `#page` 三个按钮是
  `setAutoExclusive(True)` 的互斥组，点一个已经选中的按钮，`clicked` 信号照发，
  Qt 不会因为「已经选中」而不发信号。于是第二次点「复习」会造出第二个会话实例，
  `self.review` 被覆盖，第一个实例既没被 `removeWidget` 也没被 `deleteLater`。
- 触发条件：在复习页上再点一次「复习」。这类操作很常见（用户以为点了刷新）。
- 影响范围：三个后果。旧实例留在控件栈里占内存；旧实例上已评的词，其成绩永远不会
  进统计（`_finish_review` 只对 `self.review` 跑一次）；旧实例的进度条与已评数量
  一起消失，用户回到生词本再进复习，会看到同一个词又到期了（其实评过了，只是
  那轮的统计没记）。
- 当前是否可以复现：是。

  ```
  初始内容区页数: 2
  第一次点复习后页数: 3 review 实例: True
  第二次点复习后页数: 4 换了新实例: True
  旧实例是否仍在控件树里: True
  切到统计后页数: 3
  ```

  切走之后页数回到 3，说明拆掉的只是新实例，旧实例还挂在栈里。
- 建议修复方案：`_open_review()` 开头加 `if self.review is not None: return`
  （或先 `_teardown_review()`）。更稳的写法是让 `_show_page` 对「目标页已当前页」
  早退，但注意这样会连带挡掉「在统计页再点统计想刷新」这种合理需求，所以要分页处理：
  统计页允许重刷，复习页不重建。
- 建议增加的测试：`gui_smoke` 补两条：连点两次「复习」后 `content.count()` 不变；
  在复习页点一次其他页再点回来，`review` 实例是新对象且旧的已销毁。

### AUDIT-012：关闭窗口不等待后台线程结束（待验证）

- 严重程度：低
- 涉及文件：`app/ui/main_window.py`、`app/main.py`
- 具体代码位置：`main_window.py:2079-2121`（`closeEvent`）；`main.py:280-285`
  （`finally: conn.close()`）
- 问题描述：`closeEvent` 做了 flush、撤托盘、取消进度框，但没有
  `QThreadPool.globalInstance().waitForDone()`。进程退出时仍在写库的 worker 会被
  强行终止。
- 触发条件：查词、导入、导出正在进行时关闭窗口。
- 影响范围：SQLite 的事务在进程被终止后会由 WAL 回滚，按设计不会留下半个事务，
  因此数据完整性风险低。真正的影响是「用户以为点了查询并关窗，结果这个查询没写进
  库」，而这个后果用户无法察觉。
- 当前是否可以复现：未复现。需要构造「写库中途杀进程并校验库完整性」的实验，
  本轮没有做，不作为已确认缺陷。
- 建议修复方案：`closeEvent` 末尾按条件等待，给一个上限（例如 3 秒），超时就记日志
  放行，而不是无限等待把退出拖死。
- 建议增加的测试：起一个慢速写入的 worker，关窗口，断言要么写完，要么库里没有
  半条记录且 `integrity_check` 通过。

### 5.2 重复点击与按钮状态

已核对正常：查词按钮在 `_set_busy()` 里被禁用（`main_window.py:2125-2130`），
导入与重查共用进度框并在入口判「上一批还在处理」（`2153-2158`），报告提交用
`busy_changed` 锁按钮（`report_flow.py:158-172`）。

唯一的缺口是复习页的评分按钮，见 AUDIT-003。

### 5.3 页面切换与数据刷新

统计页切过去会 `stats.refresh()`（`main_window.py:1584-1586`），离开复习页会结算并
重载列表（`1611-1653`）。顺序是对的：先结算再切控件，注释里也写明了理由。

---

## 六、AI 与 HTTP

### 6.1 密钥

已核对正常。Windows 下走 DPAPI（`app/security/keystore.py:24-92`），密文与当前用户
绑定，换机器解不开。写入走原子替换（`keystore.py:108-120`），避免留下半截密文导致
「密钥莫名变空」。非 Windows 降级成 `PLAIN:` 前缀的 Base64 并在界面提示，属于显式
降级而不是静默明文。

### 6.2 日志脱敏

已核对正常，且是主动设计。`scrub()` 抹三类：`sk-` 开头的密钥、32 位以上长串、
中文引号里的内容（`app/core/log.py:45-64`）。日志只记事件不记词条内容。

一个小缺口：`log_exception` 会在 `excepthook` 里 `scrub` 异常文本，但响应体若被
拼进异常串（`extract_error_message` 取的是 `error.message`，通常不含用户输入），
脱敏覆盖不到「服务端把用户贴的语境原文回显在报错里」这种情况。发生概率低，记在这里
备查。

### AUDIT-011：接口失败时最长阻塞 90 秒且无法取消（待验证）

- 严重程度：低
- 涉及文件：`app/providers/openai_compat.py`
- 具体代码位置：`openai_compat.py:283-301`（重试循环）、`184-193`（超时设置）、
  `app/config.py:67`（默认 `timeout: 30.0`）
- 问题描述：`max_retries` 默认 2，即最多 3 次尝试，每次 30 秒，外加退避
  `0.6 * (attempt + 1)`，最坏约 92 秒。这段时间里主界面不卡（网络在 worker 里），
  但查询按钮一直是「查询中…」，没有取消入口。
- 触发条件：接口地址可达但不响应（黑洞路由、网关挂起）。
- 影响范围：用户只能等，或者关窗口。等待期间不能查下一个词。
- 当前是否可以复现：未复现（要构造黑洞地址）。按代码推断，标注待验证。
- 建议修复方案：给重试加总时长预算（例如整次查询不超过 45 秒），并把
  `max_retries` 提到配置项；或者在状态栏给一个「停止」入口，取消令牌传给 worker。
- 建议增加的测试：`http_smoke` 起一个「接受连接但永不响应」的本地服务，断言总耗时
  不超过预算，且返回用户可读的超时文案。

### 6.3 离线模式

已核对正常。离线 provider 的只读连接懒加载并持锁，`FallbackProvider` 只在接口模式下
包一层，且确定性失败（401/404/400/402/403/422）不兜底
（`app/providers/fallback.py:58-79`）。这条设计是对的：兜底确定性失败会让「密钥填错」
表现为「一切正常」。

---

## 七、打包与发布

### 7.1 路径与资源

已核对正常。`ArcQuill.spec:158-165` 的 `datas` 显式列出图标、两个字标、离线词库。
漏任何一个都不会报错，只会表现成「窗口没图标」或「离线查什么都未收录」，spec 注释里
已经把这两个失败模式写清楚。

`sys._MEIPASS` 在 `main.py:109` 与 `main_window._brand_pixmap` 里都处理了，冻结与非冻结
两种运行方式都能找到资源。

### 7.2 用户数据保留

已核对正常。数据全部在 `~/.arcquill`，与安装目录无关。发布包是免安装 zip，解压即用，
删除目录不影响数据。升级不覆盖数据目录，迁移按 `migrate_legacy_home` 的规则执行。

### AUDIT-008：朗读取证断言在无声卡机器必红，v1.8.0 发布提交的 CI 是失败状态

- 严重程度：中
- 涉及文件：`scripts/selfcheck.py`、`.github/workflows/ci.yml`
- 具体代码位置：`selfcheck.py:7098-7105`
- 问题描述：

  v1.8.0 新加的朗读取证断言是：

  ```python
  # selfcheck.py:7098-7105
  _spoken_ms = 0
  if _speaker.available():
      if _speaker.say("probe"):
          _spoken_ms = _speaker.wait(3000)
  check(
      "朗读真的进了引擎（假成功会在 0ms 返回）",
      not _speaker.available() or _spoken_ms >= 50,
      f"{_spoken_ms}ms",
  )
  ```

  这条断言解决的是真问题（虚表错位时 `Speak` 返回 `S_OK` 却没有声音），但它的成立
  前提是「`available()` 为真就等于有音频输出设备」。GitHub 的 `windows-latest`
  运行器没有音频端点，SAPI 对象能创建（`available()` 为真），`Speak` 立刻返回
  （`WaitUntilDone` 阻塞 0 毫秒），断言于是必红。
- 触发条件：在任何没有音频输出设备的 Windows 上跑 `scripts/selfcheck.py`。
- 影响范围：CI 门禁失真。本机全绿、CI 全红，维护者会逐渐忽略那条红。更直接的影响
  是：v1.8.0 的 tag 打在一个 CI 失败的提交上。
- 当前是否可以复现：是，证据来自 GitHub Actions 的作业日志：

  ```
  run 43693323296, commit 04fc983, job "check", conclusion failure
  FAIL  朗读真的进了引擎（假成功会在 0ms 返回）  0ms
  ```

  同一提交在本机是 804 通过 0 失败，所以这是环境依赖，不是逻辑错。
- 建议修复方案：把判据从「耗时」改成「能不能区分两种失败」。三种可行写法，建议前两条
  一起用。
  1. `available()` 为真但 `WaitUntilDone` 返回 0 时，再用 `Status` 的 DISPID 读一次
     状态，只有在「状态表明真的没在念」时才判红；无音频端点时 SAPI 的状态与假成功
     不同。
  2. 用环境变量显式关闭这条断言（`ARCQUILL_SKIP_SPEECH_PROBE=1`），CI 里设上，
     本机发版前跑一次带断言的。
  3. 把「有没有音频设备」作为独立判据（`waveOutGetNumDevs` 返回 0 就跳过），
     比现在的 `available()` 更接近这条断言真正需要的条件。
- 建议增加的测试：这条本身就是测试，需要的是自证能失败：在 CI 上跑一次，
  确认它是跳过而不是红；本机伪造一次静默成功，确认它仍然红。

---

## 八、没被确认的事

以下三项本轮没有取得可执行证据，明确不作为结论：

| 事项 | 状态 | 下一步怎么验 |
| --- | --- | --- |
| 进程退出时正在写库会不会留半条记录 | 未验证 | 写库中途 `os._exit(0)`，重开后跑 `integrity_check` 与行数比对 |
| 真实鼠标双击的触发概率 | 已查明：真实事件循环下第二下落在空白处，不产生第二次评分（见 AUDIT-003） | 若要更稳，用 `SendInput` 连点采样时间间隔分布 |
| 恢复到更高 schema 版本的库之后再升级 | 未验证 | 构造 `schema_version=99` 的库，走恢复流程，再升级回来观察 |

另有一条不算缺陷、但记在这里免得到下轮再推一遍：「模糊」把间隔重置成 1 天而保留
次数，于是下一次「记住了」走 `1 × ease`，比「模糊」之前的间隔短得多。探针二实测
15 天，模糊之后 2.35 天。这是代码注释里写明的设计（模糊等于重新起步），不是算错，
但它意味着用户点一次「模糊」就要多复习好几轮，值不值得改是产品判断，不是 bug。

---

## 九、做对了的地方

这部分不是客套，是下一轮不该动的部分。

- 归档用列不用删除（`db.py:41-47` 的注释与实现一致）。「太简单」是复习流程里连点
  四下的第四颗，手滑代价不该不可恢复，这个决定省掉了将来一类数据丢失。
- `archive()` 顺手清空 `review_due`（`repository.py:969-973`），三层过滤互为保险。
  这条让后面任何一处漏写 `archived_at` 条件的查询也查不出归档词。
- 确定性失败不兜底（`fallback.py:58-79`），兜底产出必须标注来源与原因。这把「密钥
  填错」从「看起来一切正常」变回「明确报错」。
- `_flush_edits()` 先写库再销账（`main_window.py:2035-2065`），失败的那条放回待写位。
  顺序反过来就是「界面显示已保存、库里没有」。
- 备份先写 `.tmp` 再校验再原子替换（`db.py:441-489`）。备份本身不能成为数据风险，
  这条做到了。

---

## 十、八个必答问题

#### 1. 当前最严重的三个代码问题是什么？

AUDIT-002（恢复归档后永久到期）、AUDIT-001（统计口径含归档词）、AUDIT-005（归档词被
编辑后掉出所有状态）。第一条污染复习进度且用户无法察觉，第二条是用户能一眼看到的
自相矛盾，第三条会让用户以为词丢了。

初版把「连点评分评掉下一张」排在第一位，复核后推翻：那条在真实事件循环里不可触发，
已在 AUDIT-003 一节里记录推翻过程。

#### 2. 哪些问题会直接影响用户数据？

AUDIT-002 改的是 `entries` 的复习四列，属于用户的学习进度，一旦写错没有原始记录
可以恢复（现在没有流水表）。AUDIT-005 不改数据，但会让一个词卡在一个「不在任何
复习状态」的位置，效果等同数据丢失。

#### 3. 哪些问题会影响复习结果的准确性？

AUDIT-002 与 AUDIT-001。AUDIT-006（两套已掌握定义）目前不影响结论，但会在下一次
调阈值时分叉。AUDIT-010（固定时钟）影响到期日的几小时偏移。

#### 4. 哪些问题应该在 1.9 发布前解决？

AUDIT-001、002、004、005 属于发布前必修：两条改用户可见的数字或进度，两条是明确
的逻辑错误且修复量都在十行以内。AUDIT-008 也要修，否则 1.9 会带着红灯发布。
AUDIT-006 与 AUDIT-007 顺手就能收（都在统计口径这一片），AUDIT-009 排在它们后面。

#### 5. 当前架构是否适合增加独立的复习历史记录？

适合，但有三处要先处理。

有利条件：所有写库都收敛在 `Repository`，`apply_review` 是唯一推进入口
（`repository.py:908`），加一张历史表只需要在这一个函数里多一条 INSERT；`init_db`
已经有「比对真实结构而不是信任版本号」的补列机制，加表不需要迁移脚本；测试体系里
有现成的临时库夹具。

三处障碍：
一是没有幂等键。UI 可能对同一词条连推两次（AUDIT-003），历史表若不加约束就会
把同一个动作记两条，之后所有基于历史的指标都会被污染。必须有
`(entry_id, session_id, seq)` 之类的唯一键。
二是时间口径有两套。`entries` 的时间戳是本地朴素串（`models.py:351`），
`analytics` 用的是 UTC ISO 串（`analytics.py:311`）。历史表必须选一套，否则跨时区
统计会对不上。
三是没有会话概念。现在一轮复习只是一个 `ReviewDialog` 实例，没有落库的
`session_id`。历史表需要它来做去重与「一轮复习」的聚合。

#### 6. 增加复习历史需要修改哪些文件和数据库表？

新增表 `review_events`（建议字段见技术方案第 3 节）。要改的文件：

| 文件 | 改动 |
| --- | --- |
| `app/core/db.py` | `SCHEMA_VERSION` 8；DDL 加表与索引；`init_db` 无需额外迁移逻辑（新表用 `IF NOT EXISTS`） |
| `app/core/review.py` | 评分档位与状态枚举保持，新增事件构造的纯函数 |
| `app/core/repository.py` | `apply_review()` 里写历史；新增 `review_events_between()`、`review_summary()`；`archive`/`unarchive` 也写事件 |
| `app/core/review_stats.py` | 三个指标从 `entries` 改为查历史表，`archived_at` 过滤改为按事件时间判断 |
| `app/ui/review_dialog.py` | 生成 `session_id`，评分时带 `seq` |
| `app/ui/stats_panel.py` | 新增「每日复习量」与「首次答对率」，替换掉现在不显示的占位说明 |
| `app/core/exporter.py` | 导出 JSON 时排除历史表（与 `JSON_EXCLUDED_FIELDS` 同一理由） |
| `scripts/selfcheck.py` | 新增历史写入、幂等、归档排除三类断言 |

#### 7. 哪些现有模块需要重构，哪些不需要？

需要动：`review_stats.py`（口径来源换掉，且要与 `repository` 共用判据）、
`stats_panel.py`（柱图数据源三态化）、`review_dialog.py`（幂等闸门与会话 id）。

不需要动：`db.py` 的连接与事务管理（已经写对，改它风险最大收益最小）、
`workers.py`（线程模型与生命周期都对）、`keystore.py`、`log.py`、
`fallback.py`、`importer.py` 的主体、`exporter.py` 的格式实现。
`main_window.py` 只需要两处小改（连点复习、closeEvent 等待），不需要按功能拆文件：
4111 行确实长，但它的复杂度来自「一个窗口有太多入口」，拆成文件只会把耦合藏起来。

#### 8. 目前最值得补充的五个自动化测试是什么？

1. 统计口径一致性：`summary()["mastered"] == state_counts()["mastered"]`，构造
   「正常已掌握 + 归档已掌握 + 新词」三条。这条会同时守住 AUDIT-001 与 AUDIT-006。
2. 归档往返：先归档、再放回、然后评一次「记住了」，断言间隔大于 0 且
   到期时间晚于操作时刻。守住 AUDIT-002。
3. 归档词被编辑后的状态归属：归档后取回该词、改备注、再写回，断言该词要么
   回到「到期待复习」，要么仍在「已归档」，不允许落在两者之外。守住 AUDIT-005。
4. 复习页不重复构造：连点两次「复习」分段，断言 `content.count()` 不变且
   `review` 实例未被替换。守住 AUDIT-004。
5. 一次点击只推进一张：真实事件派发连点两次，断言只有第一个词条的 `review_count`
   变化。这条现在是绿的，作用是拦住将来的改动（AUDIT-003 复核结论）。

五条都写在现有套件的临时库里，不需要新框架。

---

## 附：本轮使用的验证手段

七个可复跑的脚本收在 `docs/audit/probes/`，运行方式与隔离说明见该目录的 README。
报告里的每个数字都来自它们。

| 探针 | 验证内容 | 主要结论 |
| --- | --- | --- |
| 探针一（未收录） | 重复评分、归档统计、空库统计页、连点评分、连点复习 | 首轮跑通了 AUDIT-004，但统计与归档的夹具写错了（用 `upsert` 设 `archived_at`，而 INSERT 语句里没有这一列），统计结论不可用 |
| `02_archive_and_stats.py` | 用真实 `archive()` 重做统计口径，并验证恢复路径 | 复现 AUDIT-001、002、007 |
| `03_ghost_state.py` | 归档词被 upsert 复活后的状态归属 | 复现 AUDIT-005 |
| `05_double_click_real_dispatch.py` | 按 `childAt` 加 `sendEvent` 模拟单击与双击 | 初判复现 AUDIT-003，但脚本在两次点击之间手动翻了面，属夹具错误 |
| `06_stats_numbers.py` | 为报告取精确统计数字 | `mastered` 统计 1 而列表 0，`avg` 17.7 而应为 6.5 |
| `07_true_double_click.py` | 按事件循环的真实顺序重放双击（含「不给延迟删除机会」的对照） | 推翻 AUDIT-003：真实顺序下只评一张 |
| `08_reveal_double_click.py` | 双击「显示答案」与双击「太简单」 | 第二下落在提示文字上，不产生评分或额外归档 |
| `09_click_second_dispatch_matrix.py` | 三种时序各六次的重复实验 | 只有同帧合成点击会评两张；事件循环转过一轮就只评一张，18 次运行稳定 |

三个未收录或已作废的探针留在报告里，因为它们的失败本身是三条教训：夹具错了会得出
「没问题」的结论，测试工具的调用方式错了会得出「会崩溃」的结论，而夹具里多插一步
（这里是手动翻面）会得出「有问题」的结论。后一种是本轮唯一一次自己骗自己。

最后补的 `09` 是给 `07` 做稳定性的：单次运行证明不了「第二下永远落空」，只说得出
「这一次落空了」。三种时序各六次之后，结论才从观察变成判定。

探针的库文件建在 `%TEMP%/arc_audit_home*/`。审查期间没有打开过真实数据目录，没有
修改任何源码，`git status` 除了本目录之外保持干净。
