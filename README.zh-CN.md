<p align="center">
  <a href="https://github.com/whitede22/ArcQuill/releases/tag/v2.0.0"><img src="docs/showcase/v2/release-banner.png" width="100%" alt="ArcQuill V2.0.0 — Keep the words you find"></a>
</p>

<p align="center">
  <a href="https://github.com/whitede22/ArcQuill/releases/tag/v2.0.0"><img alt="Version 2.0.0" src="https://img.shields.io/badge/version-2.0.0-4A6FA5?style=flat-square"></a>
  <img alt="Windows x64" src="https://img.shields.io/badge/platform-Windows_x64-6A83A5?style=flat-square">
  <a href="https://github.com/whitede22/ArcQuill/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/whitede22/ArcQuill/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="License MIT" src="https://img.shields.io/badge/license-MIT-6B8B7D?style=flat-square"></a>
</p>

<p align="center"><b>把遇见的词，写进自己的语言里。</b><br>Keep the words you find</p>
<p align="center"><a href="README.zh-CN.md">简体中文</a> · <a href="README.en.md">English</a> · <a href="https://github.com/whitede22/ArcQuill/releases/latest">最新下载</a> · <a href="CHANGELOG.md">更新日志</a></p>

ArcQuill 是一款 Windows 英语词汇笔记本：离线查词、收录词汇和搭配、写下自己的理解，再用间隔复习让它们慢慢留下来。接入自己的 OpenAI 兼容服务后，可以补充语境解释、近义辨析与例句。词库保存在本机。

## 下载与安装

| 下载方式 | 文件 | 怎么用 |
| --- | --- | --- |
| **安装版** | [ArcQuill-v2.0.0-setup.exe](https://github.com/whitede22/ArcQuill/releases/download/v2.0.0/ArcQuill-v2.0.0-setup.exe) | 安装到选定目录，创建快捷方式后直接启动 |
| **免安装版** | [ArcQuill-v2.0.0-win64.zip](https://github.com/whitede22/ArcQuill/releases/download/v2.0.0/ArcQuill-v2.0.0-win64.zip) | 解压完整目录，运行 `ArcQuill.exe` |
| 校验文件 | [SHA-256](https://github.com/whitede22/ArcQuill/releases/download/v2.0.0/ArcQuill-v2.0.0-SHA256SUMS.txt) | 核对安装包和 ZIP 的完整性 |

面向 Windows x64，包含本地离线词典，基本查词无需 API Key。1.x 用户首次升级到 2.0，请下载上面的任一版本；2.0 起可通过软件内的更新中心检查、下载并重启更新。词库、笔记和设置继续保留在现有数据目录。

## 2.0，读起来更舒服，用起来更顺手

<img src="docs/showcase/v2/lookup.png" width="100%" alt="ArcQuill 2.0 词库：固定侧栏、考试标记、释义和语境例句">

| 想做的事 | ArcQuill 提供什么 |
| --- | --- |
| **查一个词，留一份理解** | 本地词典、可选模型解释、语境例句、近义表达、搭配、自动保存笔记与标签 |
| **按自己的节奏复习** | 间隔重复、中心卡片、Space 翻答案、1 / 2 / 3 自评、熟词归档 |
| **围绕考试积累词汇** | 可浏览的四级、六级、考研词书，查词详情显示对应词表标记 |
| **让界面更合眼缘** | 六套主题、自选英文字体、背景图、阅读视图与窄窗口适配 |
| **把词库带走** | 纯文本、单词表、Markdown、PDF、CSV、Anki、JSON 七种导出，支持备份与恢复 |
| **顺手保持更新** | 启动后台检查、手动更新中心、下载验证与重启安装、安装版 / 免安装版双选择 |

### 四六级与考研词书

<img src="docs/showcase/v2/wordbooks.png" width="640" alt="可搜索的四级、六级、考研词书">

四级 **3,849** 词、六级 **5,407** 词、考研 **4,801** 词。双击词书中的单词可查词收录；考试标记与个人标签分开，支持词典中已记录的词形还原。

词表从 [ECDICT 1.0.28](https://github.com/skywind3000/ECDICT) 的考试标签整理，随包保留 MIT 许可。它是学习参考词表，未命中不代表该词不在考试范围内。来源和重建方式见 [词书与字体说明](docs/STUDY_FEATURES.md)。

### 复习时，给记忆一点空间

<img src="docs/showcase/v2/review.png" width="100%" alt="专注的复习卡片与独立评分按钮">

先回想，再显示释义，自评后进入下一张。太简单的词可单独归档，需要时从归档筛选中放回词库。

### 原来的羽毛笔，新的欢迎页

<img src="docs/showcase/v2/welcome.png" width="760" alt="ArcQuill 2.0 羽毛笔品牌欢迎页">

字体在 **设置 → 外观** 中选择，即时预览，保存后重启保留，取消恢复。原始羽毛笔字标保持不变。欢迎页只在首次使用或教程升级时展示，日常启动直接进入主窗口。

<details>
<summary>查看英文字体设置与深色欢迎页</summary>

<img src="docs/showcase/v2/appearance.png" width="760" alt="可预览、保存与取消的英文字体设置">
<img src="docs/showcase/v2/welcome-dark.png" width="760" alt="深色欢迎页">

</details>

## 开始使用

1. 安装或完整解压后，运行 ArcQuill。
2. 输入英语单词，按回车查词，结果会自动收进词库。
3. 在详情里写笔记、加标签，或收藏想留下的搭配。
4. 打开「今日复习」，用 Space 和 1 / 2 / 3 完成一轮回忆。

想用模型补充解释，在 **设置 → 模型与查词** 中配置 OpenAI 兼容接口、模型名与自己的密钥；接口费用由所选服务商收取。离线查词不需要这一步。

## 数据与隐私

- 词库默认保存在 `~/.arcquill`；升级沿用原有数据目录。可通过 `ARCQUILL_HOME` 指定位置。
- 离线模式查询本地词典；模型模式会把查询词和主动提供的语境发送到所选服务。
- 更新检查读取 GitHub 公开版本信息；本地使用统计可关闭，不会自动上传。
- 备份、恢复和导出由用户主动操作。更多说明见 [数据与发行文档](docs/DISTRIBUTION.md)。

## 从源码运行

```powershell
py -3.13 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.lock
.venv/Scripts/python.exe scripts/fetch_dict.py
.venv/Scripts/python.exe run.py
```

开发与验证：核心自检、GUI、原生工作区、词书字体、HTTP、单实例锁、迁移、更新和发行共九组检查由 [CI](https://github.com/whitede22/ArcQuill/actions/workflows/ci.yml) 执行。构建见 [双格式发行](docs/DISTRIBUTION.md)。

## 参与与反馈

遇到问题请[提交 Issue](https://github.com/whitede22/ArcQuill/issues)，附上版本、复现步骤和截图。代码改动与提交约定见 [贡献指南](CONTRIBUTING.md)。

---

[MIT License](LICENSE) · made by **whitede22** · [问题反馈](https://github.com/whitede22/ArcQuill/issues)
