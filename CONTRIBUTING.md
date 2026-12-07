# 参与 ArcQuill

问题反馈请提供应用版本、Windows 版本、复现步骤和实际表现；截图中隐藏密钥和个人内容。功能建议请说明使用场景和希望的行为。

## 仓库导航

| 路径 | 内容 |
| --- | --- |
| `app/` | 核心逻辑、数据配置、查词服务与 Qt 界面 |
| `assets/` | 原始字标、考试词书索引及第三方许可 |
| `docs/` | 使用、发行、更新机制与设计文档 |
| `installer/` | Windows 安装向导 |
| `scripts/` | 词书构建、检查与打包工具 |
| `server/report_relay/` | 可选使用报告中转服务 |
| `.github/workflows/` | Windows CI |

## 提交约定

一个提交解决一件明确的事。标题使用 `类型(范围): 具体变化`，功能描述用简体中文，模块名和代码标识保留英文。

| 类型 | 用途 | 示例 |
| --- | --- | --- |
| `feat` | 新能力 | `feat(wordbooks): 增加考研词书筛选` |
| `fix` | 问题修复 | `fix(update): 修复版本检查接口地址` |
| `ui` | 界面反馈与排版 | `ui(sidebar): 增强悬停与选中状态` |
| `docs` | 文档和仓库说明 | `docs(repo): 统一 ArcQuill 名称与贡献入口` |
| `test` | 检查与验证 | `test(review): 覆盖键盘评分落库` |
| `build` | 构建和发行 | `build(windows): 同步安装版和免安装包` |
| `release` | 正式版本准备 | `release: 发布 ArcQuill v2.0.0` |

提交正文按需解释触发问题、最终行为和验证结果。PR 描述围绕最终改动整理；不要保留已放弃方案的流水记录。合并前完成 CI，正式版本通过标签和 Release 标识。

GitHub 文件列表的小字由各文件最后一次提交自动生成；提交列表是项目历史。整理通过新的有效提交完成，不重写已发布版本引用的历史。

## 开发与检查

```powershell
py -3.13 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.lock
.venv/Scripts/python.exe scripts/fetch_dict.py
.venv/Scripts/python.exe run.py
```

按改动运行相关检查，完整 CI 覆盖以下九组：

```powershell
.venv/Scripts/python.exe scripts/selfcheck.py
.venv/Scripts/python.exe scripts/gui_smoke.py
.venv/Scripts/python.exe scripts/ui_layout_check.py
.venv/Scripts/python.exe scripts/study_features_check.py
.venv/Scripts/python.exe scripts/http_smoke.py
.venv/Scripts/python.exe scripts/lock_check.py
.venv/Scripts/python.exe scripts/check_migration.py
.venv/Scripts/python.exe scripts/update_check.py
.venv/Scripts/python.exe scripts/package_check.py
```

## 名称与兼容

当前产品、页面、文档标题和提交说明统一使用 **ArcQuill**，作者署名使用 **whitede22**。许可证保留原署名 wtd22 作为同一作者的别名。

旧数据目录、环境变量、导出格式字段等兼容标识可能仍含 `quill`。修改这些标识前需要验证旧用户数据和导入文件的兼容性，不能仅为展示统一而直接替换。
