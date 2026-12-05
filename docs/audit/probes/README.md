# 审查探针

`ARCQUILL_V1.8_CODE_AUDIT.md` 里的每个数字都来自这些脚本的实跑输出。想复核结论，
直接跑它们。

## 运行

在仓库根执行（Windows，需要项目自带的虚拟环境）：

```
.venv/Scripts/python.exe docs/audit/probes/06_stats_numbers.py
```

每个脚本会自己设置 `ARCQUILL_HOME` 指向一个新建的临时目录，把数据库全部建在那里，
跑完打印临时目录路径。真实数据目录 `~/.arcquill` 不会被打开。

脚本按「向上找带 `app/core/db.py` 的目录」定位仓库，所以放在
`<repo>/docs/audit/probes/` 下可以直接跑。副本放在别处时，用环境变量指过去：

```
ARCQUILL_REPO=D:/wb工作空间/ArcQuill/quill .venv/Scripts/python.exe 06_stats_numbers.py
```

跑完默认把自己的沙盒删掉。要留着比对，加 `--keep`：

```
.venv/Scripts/python.exe docs/audit/probes/06_stats_numbers.py --keep
```

默认删是因为 `--selfcheck` 末尾那条「临时目录已清理」会把这些目录算成残留。探针
留着不删，自检就一直是红的，而那和代码有没有问题无关。真要清干净，跑
`scripts/clean_temp.py`，它的前缀表里有 `arc_audit_home*`。

## 七个脚本

| 脚本 | 验证什么 | 对应问题 |
| --- | --- | --- |
| `02_archive_and_stats.py` | 用真实 `archive()` 造归档词，对比 `state_counts` 与 `review_stats.summary`；恢复后评分；「忘了」「模糊」的推进 | AUDIT-001、AUDIT-002、AUDIT-007 |
| `03_ghost_state.py` | 归档词被 `upsert` 复活之后落在哪个状态 | AUDIT-005 |
| `05_double_click_real_dispatch.py` | 单击之后手动翻面再双击，看是否评掉两张 | AUDIT-003（结论已作废，见下） |
| `06_stats_numbers.py` | 为报告取精确数字（统计卡与列表各说一套） | AUDIT-001、AUDIT-006 |
| `07_true_double_click.py` | 按事件循环真实顺序重放双击，另跑一条「不给延迟删除机会」的对照 | 推翻 AUDIT-003 |
| `08_reveal_double_click.py` | 双击「显示答案」、双击「太简单」 | 排除 AUDIT-003 的两条同族路径 |
| `09_click_second_dispatch_matrix.py` | 三种时序各六次：处理 DeferredDelete、只转事件循环、同帧连点 | 给 AUDIT-003 的判定补稳定性；只有同帧连点会评两张 |

## 三个坑，写在这里免得重复踩

### 一、不要用 `QTest.mouseClick` 点一个已 `deleteLater()` 的按钮

它把事件直接发给那个 C++ 对象，已析构的控件会让进程段错误退出（`exit=139`）。本轮
第一个双击探针就是这么崩的，那次崩溃是测试工具的产物，不代表用户能触发。

### 二、夹具里多插一步，会得出「有问题」的结论

`05` 在两次点击之间手动调了 `dlg._reveal()`，于是第二下必然落在重画出来的评分按钮上。「双击评掉两张」就是这么
「复现」出来的，而真实双击不会在中途翻面。`07` 按真实顺序重放，第二下落在空白控件
上，只评一张。要复现一个缺陷，夹具必须只包含用户能做出的动作。

### 三、多个场景共用一个库文件，会把上一个场景的状态带进来

第一个版本的 `07` 三个场景都用 `t.db`，B 段评过的词在 C 段已经不是到期状态，队列短
了一截，打印出来的「当前词」对不上。现在每个场景一个文件。

## 真实派发的正确写法

双击的第二下由系统投递给「此刻在该坐标上的控件」，不是投递给第一下的那个：

```python
child = dlg.childAt(point) or dlg       # 每次点击前重新取
QApplication.sendEvent(child, press)
QApplication.sendEvent(child, release)
```

两次点击之间要转一轮事件循环。这里有个容易写错的地方：`processEvents()` 默认
不处理 `DeferredDelete`，所以旧按钮在它返回之后仍然活着。让第二下落空的不是按钮被销毁，
而是布局重算：旧按钮不再占据那个坐标，`childAt` 拿到的是新布局里的容器。

要模拟最完整的顶层循环，再补一句 `QApplication.sendPostedEvents(None,
QEvent.Type.DeferredDelete)`。`09` 的 A 段就是这么写的，结果与只跑 `processEvents()`
相同。不转事件循环的对照（`09` 的 C 段）六次全部评掉两张，那是唯一会误伤的时序。
