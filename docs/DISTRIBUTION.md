# Windows 双格式发行

同一个版本提供两种下载，程序文件保持完全一致：

| 文件 | 使用方式 |
| --- | --- |
| `ArcQuill-v<版本>-setup.exe` | 安装向导，可选程序目录，开始菜单快捷方式，桌面快捷方式可选 |
| `ArcQuill-v<版本>-win64.zip` | 解压到独立目录后运行 `ArcQuill.exe`，保留 `_internal` |

安装版按当前用户安装，默认位置为 `%LOCALAPPDATA%\Programs\ArcQuill`，可选择 D 盘等可写目录，
不主动请求管理员权限。仅支持 Windows 10/11 x64。卸载入口在 Windows 应用列表，
卸载保留 `%USERPROFILE%\.arcquill` 词库、密钥和配置，不提供删除用户数据的默认任务。
应用安装目录内的其他个人文件也不主动删除；`_internal` 是程序拥有的运行库目录，不应放个人文件。

安装版应用内更新仍使用完整 ZIP；更新器只替换 EXE、`_internal` 和更新清单，保留卸载程序与注册信息。
卸载时会清除整个 `_internal`，包括应用内更新新增的运行库文件。应用内更新后 Windows 应用列表的
安装版本信息可能仍显示首次运行安装向导时的版本；应用顶栏显示实际程序版本，后续运行新版安装包会刷新注册信息。

## 构建

安装 Inno Setup（已用官方签名的 7.1.1 版本验证）。先构建并验证应用，再一次生成两个下载：

```powershell
.venv/Scripts/python.exe build.py
.venv/Scripts/python.exe scripts/package_release.py --iscc "路径/ISCC.exe" --output "新的发布目录"
```

脚本读取构建清单与当前版本，生成并验证 ZIP，然后从这个已验证 ZIP 的临时解压目录编译安装 EXE。
因此两个包不会分别收集文件而发生差异；本地自检日志、卸载程序或清单外 DLL 不会混入。
输出同时包含两种附件的 SHA-256 校验文件；已有同名文件时拒绝覆盖。
临时预览可加 `--label preview`，测试时使用 `--registration-id ArcQuill.PackagingTest` 隔离卸载注册。

## 验收与发布

- `scripts/package_check.py` 在 CI 校验包内容一致、清单篡改拒绝、旧文件保护和编译失败清理。
- 真实安装验证需在独立目录进行：与 ZIP 逐文件比对、自检、覆盖安装、快捷方式、应用内 ZIP 更新、
  更新后卸载与用户数据保留。测试注册必须与正式 AppId 区分。
- 验证通过后，在同一个 GitHub Release 上传安装 EXE、完整 ZIP 和校验文件，并在说明中给出两个下载入口。
- v2.0.0 是首个带更新中心与安装版的正式版本。1.x 用户先手动升级到 2.0.0，此后可使用内置更新器；历史 Release 保持原包。
