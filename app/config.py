"""运行时配置与路径管理。

**容错原则**：配置文件是用户可写、也可能被别的工具写坏的文件。它一旦让程序
起不来，用户就没有自救手段了——软件打不开，也就没有界面可以把设置改回来。
因此本模块的两个入口（读 / 写）都必须对任意输入保持稳定：

- 读：无论文件内容是坏 JSON、合法 JSON 却不是对象、还是字段类型不对，都退回
  默认值，绝不抛异常。
- 写：只保存通过校验的值，不把界面上的非法输入原样落盘、留到下次启动再踩。

需要「告诉用户哪里填错了」的场合，用 `check_config()` 取一条人类可读的描述。
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

from . import atomic
from .font_meta import normalize_english_font

# 主题与档位的名义表从 `theme_meta` 取，不从 `ui.theme` 取。配置属于数据层，
# 数据层 import 界面包是方向反了：本模块被自检、报告生成这类无界面代码共用，
# 一旦界面包将来真的拉起 Qt，这些消费方会跟着被拖进去，而且不会有任何报错。
# 自检里有一条子进程断言：导入本模块之后，不得出现 PySide6 或 shiboken。
from .theme_meta import BG_VEIL_DEFAULT, THEME_DEFAULT, theme_id_of, veil_level

# 软件名。窗口标题、应用名、数据目录、exe 名都从这里派生，避免「同一属性
# 有多份定义」。改名历史：Lexicon → Quill（2026-10）→ ArcQuill（2026-11）。
APP_NAME = "ArcQuill"

# 数据目录。优先 ARCQUILL_HOME，其次 QUILL_HOME 与 LEXICON_HOME（旧名，向后
# 兼容），默认 ~/.arcquill。更早版本的目录由 migrate_legacy_home() 搬过来。
APP_DIR = Path(
    os.environ.get("ARCQUILL_HOME")
    or os.environ.get("QUILL_HOME")
    or os.environ.get("LEXICON_HOME")
    or (Path.home() / ".arcquill")
)
CONFIG_PATH = APP_DIR / "config.json"
KEY_PATH = APP_DIR / "api_key.bin"
DB_PATH = APP_DIR / "arcquill.db"
# 本地使用统计的数据库。**刻意与词库分开**：统计写失败、被锁、被用户删掉，
# 都不该碰到生词本；反过来，备份或导出词库时也不会把统计数据一起带走。
ANALYTICS_PATH = APP_DIR / "analytics.db"
# 迁移留痕。旧目录现在保留不删，用户翻到时得有处可查它是怎么来的。
MIGRATION_MARK = APP_DIR / "migrated_from.txt"
# 上一次迁移失败的原因，空串表示没失败。启动流程靠它区分「没得迁」与「迁失败」：
# 两者都返回 False，但对用户的含义相反，前者无事发生，后者要立刻告诉他旧词库
# 还在哪个目录里。用模块级变量而不是改返回值，理由见 `_migrate_from`。
MIGRATION_ERROR = ""

# 旧数据目录与各自的数据库文件名（迁移用）。按「新 → 旧」排列：两代目录同时
# 存在时优先搬最近的一代。它们只在这里定义一份，迁移逻辑与自检都从这取值，
# 避免「改了一处忘了另一处」。
LEGACY_HOMES: tuple[tuple[str, str], ...] = (
    (".quill", "quill.db"),
    (".lexicon", "lexicon.db"),
)

DEFAULT_CONFIG: dict = {
    "provider": "openai-compat",
    # 出厂默认指向 DeepSeek，因为它对国内用户可直接注册使用；OpenAI 的地址
    # 与模型名同样合法，在设置里改掉即可。这里只是一个能直接跑通的起点，
    # 不表示程序偏袒某一家——协议本身是通用的。
    "base_url": "https://api.deepseek.com/v1",
    "model": "deepseek-chat",
    "timeout": 30.0,
    # 接口失败（超时、断网、额度用尽）时自动改用本机离线词库。
    # 默认开启：这类失败都不是用户当场能解决的问题，但「查不到词」会让他
    # 什么都做不了。兜底产出会在详情里标明来源，不会冒充接口结果。
    "offline_fallback": True,
    # 关闭窗口时留在托盘，全局热键（Alt+Q）随时唤出。
    # 默认开启：热键的价值就在「窗口没开着的时候按一下」，不常驻的话它退化成
    # 一个比 Alt+Tab 更慢的切换方式。
    # 代价必须让用户看得见：关掉窗口 = 程序还在跑。所以第一次收进托盘时会弹一次
    # 托盘气泡说明，设置里也留了关掉它的开关；关掉之后关闭窗口就真的退出。
    "tray_enabled": True,
    # 窗口背景图：留空表示不使用。存的是绝对路径，程序不做拷贝——用户换图只要
    # 改路径，不必先导入一份。
    # 路径失效（文件被删/被挪）**不算配置错误**：背景图是装饰，它失效时程序
    # 照常可用，只是没有背景。见 check_config 里那段说明。
    "background_image": "",
    # 给背景图加模糊蒙版。默认开：照片直接铺在界面后面通常太吵，糊一层既保留
    # 氛围又不跟正文抢注意力。不想要的人关掉即可（关掉就是原图）。
    "background_blur": True,
    # 背景图下内容面的「蒙版档位」：soft / medium / bold。
    # 合法值只有 theme.BG_VEIL_LEVELS 那一份定义——样式表里那些 rgba 规则就是从
    # 它生成的，档位名若在这里再抄一遍，将来加一档必然漏改一处。
    # 依赖方向（config → ui.theme）看着别扭，但 theme 是纯字符串模块、不碰 Qt，
    # 而「哪些档位合法」本来就是界面的事。
    "background_veil": BG_VEIL_DEFAULT,
    # 最近用过的背景图，最近的排在最前。给「换回上一张」省一次翻文件对话框；
    # 只存路径，不拷贝文件。上限见 RECENT_BACKGROUNDS_MAX。
    "background_recent": [],
    # 界面主题。合法值只有 theme.THEMES 的那一份定义，写在这里再抄一遍的话，
    # 将来加主题必然漏改一处。
    "theme": THEME_DEFAULT,
    "english_font": "",
    # 教程 / 欢迎页的版本号。主窗口拿它跟 onboarding.CURRENT_ONBOARD_VERSION
    # 比，配置值更小就弹出欢迎页并写回新版本。用版本号而不是 bool 的「看过没有」：
    # 教程大改后递增，老用户也能看到新版。
    "onboard_version": 0,
    # ---- 本地使用统计 ----
    # 三个字段一起读才成立：
    #   analytics_consent_decided 记「用户是否明确选过」，没选过就还要弹告知页；
    #   analytics_enabled 记「现在是否记录」，用户可以选了参与之后再关掉。
    # 两者不能合并成 bool：否则「关掉统计」与「还没问过」无法区分，关掉之后
    # 每次启动都会重新弹告知页。
    # 默认全关：未告知之前不得开始记录。
    "analytics_enabled": False,
    "analytics_consent_decided": False,
    # 统计数据结构版本。事件表结构变化时 +1，用于报告与旧库兼容判断。
    # 报告里报的是 `analytics.SCHEMA_VERSION`，不是这里——这一项留着是配置
    # 结构的一部分，改它不影响报告写什么。
    "analytics_schema_version": 2,
    # 提交报告时的署名，空表示还没填过。只为了下次不用重输，它不进统计、
    # 也不参与任何别的判断——删掉这一行等于清空预填，没有其他后果。
    "report_name": "",
    # 启动后静默检查一次新版本。默认开启：不发任何用户数据，只是一次对
    # GitHub Release 页面的读取（见 core/update.py 的说明）。关掉之后
    # 完全不联网，设置页里那个「检查更新」按钮也会跟着隐藏。
    "check_updates": True,
    "skip_update_version": "",
    # 上一次导出成功的时间，'YYYY-MM-DD HH:MM:SS'，空串表示从没导出过。
    # 「自上次导出以来」这一档直接拿它与 `created_at` 做字典序比较，所以
    # 它的格式必须与库里一致，由 `_coerce_timestamp` 把住。
    "last_export_at": "",
    # 上次运行时的程序版本。空串有两种人：从没运行过（首装）、以及从没有这个
    # 字段的旧版升上来。前者不该看到更新说明，后者该看到，所以判据是
    # `onboard_version > 0`——走过欢迎页的一定不是首装。
    "last_seen_version": "",
    # 用户在欢迎页勾了「以后不再自动显示更新说明」。只关这一种提示：教程大改
    # 时欢迎页照旧弹出来，只是第一屏回到功能列表。
    "skip_update_note": False,
}

# 接入模式白名单。写在这里而不是散落在 UI 与 provider 里，避免各判一套。
PROVIDERS: tuple[str, ...] = ("openai-compat", "offline", "mock")

RECENT_BACKGROUNDS_MAX = 6

DEFAULT_TIMEOUT = float(DEFAULT_CONFIG["timeout"])


def _db_has_entries(path: Path) -> bool:
    """只读打开数据库，确认它不只是「有 entries 表」，而是**真的能用**。

    三级判据，每级都对应一种真实坏法：

    1. 能只读打开 —— 复制中断留下的半个文件过不了这一关；
    2. `PRAGMA integrity_check` 返回 ok —— 页级损坏过得了第 1 关，过不了这一关；
    3. `entries` 表存在且至少一行 —— 建过表但一行没写进去的库（比如迁移途中
       断电）看着一切正常，打开却是空的。

    只判「有 entries 表」的版本放过了第 2、3 类：源库坏着，新库照样通过校验，
    然后旧目录被删掉，用户两头空。这一步是**删除的前置条件**，宁可判严。
    """
    import sqlite3

    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error:
        return False
    try:
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            return False
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='entries'"
        ).fetchone()
        if row is None:
            return False
        total = conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        return int(total) > 0
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def _write_migration_mark(source: Path) -> None:
    """记下「这份数据是从哪搬来的」。

    旧目录不再删除（见 `migrate_legacy_home`），用户翻到它时得有处可查——
    一个没有说明的 `~/.quill` 只会被当成垃圾目录。
    """
    try:
        MIGRATION_MARK.write_text(
            f"来源：{source}\n时间：{datetime.now():%Y-%m-%d %H:%M:%S}\n",
            encoding="utf-8",
        )
    except OSError:
        pass  # 留痕失败不影响迁移本身


def _migrate_from(source: Path, db_name: str) -> bool:
    """把 `source` 整个搬到 APP_DIR。成功返回 True，**但不删源目录**。

    失败时把原因写进 `MIGRATION_ERROR` 并记一条 error 级日志。返回值表达的是
    「有没有迁成」，而「没得迁」与「迁失败」都得返回 False——两件事对用户的
    含义完全相反，不能合流成一个布尔值。加一个模块级变量比改返回类型便宜，
    也不会波及启动流程与检查脚本。
    """
    global MIGRATION_ERROR
    try:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        for item in source.iterdir():
            target = APP_DIR / item.name
            if item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True)
            elif not target.exists():
                shutil.copy2(item, target)
        old_db = APP_DIR / db_name
        if old_db.exists() and old_db != DB_PATH:
            old_db.replace(DB_PATH)
    except OSError as exc:
        MIGRATION_ERROR = f"复制 {source} 时出错：{exc}"
        _log_migration(MIGRATION_ERROR)
        return False

    # 源里有库就必须验得过去；源里本来没有库（只配过设置、没查过词）则跳过。
    if (source / db_name).exists() and not _db_has_entries(DB_PATH):
        # 校验不过就把刚搬过来的那份删掉。留着它的后果不是「多一个坏文件」：
        # 下次启动看到 DB_PATH 已存在就直接跳过迁移，然后去打开这个打不开的库，
        # 而用户真正的词库还好端端躺在旧目录里——表现为「升级后词全没了」。
        DB_PATH.unlink(missing_ok=True)
        MIGRATION_ERROR = f"{source} 里的 {db_name} 没能通过完整性校验"
        _log_migration(MIGRATION_ERROR)
        return False
    # **不删旧目录。** 校验通过也不删：这一步是不可逆的，而它换来的只是
    # 「少一个目录」。判据出错（假阳性）时用户两头空，代价与收益完全不成比例；
    # 判据出错（假阴性）时最坏也只是下次启动再搬一遍，而那时 DB_PATH 已存在，
    # 连搬都不会搬。所以留下它，写一行来源说明让用户知道那是什么。
    MIGRATION_ERROR = ""
    _write_migration_mark(source)
    return True


def _log_migration(message: str) -> None:
    """把迁移失败写进日志。

    日志模块在函数里导入：`log` 依赖 Path，本模块是路径的来源，顶层互相导入
    会绕成环。迁移失败时日志系统已经初始化好了（见 `main()` 里的顺序），所以
    这一行确实能落盘——早先日志在迁移之后才初始化，迁移失败的那一次恰好是
    唯一没有记录的一次。
    """
    try:
        from .core.log import get_logger  # noqa: PLC0415

        get_logger("config").error("数据目录迁移失败：%s", message)
    except Exception:  # noqa: BLE001 - 记日志失败不能再抛，否则迁移的锅变成启动的锅
        pass


def migrate_legacy_home() -> bool:
    """把旧版本的数据目录迁移到 ~/.arcquill。

    只在「用户没有通过环境变量指定数据目录」且新目录里还没有词库时执行。依次
    尝试 ~/.quill（上一代）与 ~/.lexicon（更早），找到第一个存在的就搬。

    **旧目录保留，不删。** 前两版都是复制完就把旧目录删掉，理由是「用户看到
    旧名字会以为程序乱了」。那个理由不值一次不可逆操作：迁移的判据再严也是
    判据，判错一次用户就永远回不去。现在改成搬家后写一行 `migrated_from.txt`
    说明来源与时间，用户翻到旧目录时能查到它是怎么来的。

    - 返回是否发生了迁移。
    - 失败返回 False 但不抛异常：数据还在旧目录，下次启动会再试。宁可少迁一次，
      也不在迁移失败时把用户挡在启动之外——迁移是便利，不该变成故障源。
    """
    global MIGRATION_ERROR
    # 每次进来先清空：这个变量描述的是「这一次」的结果，残留上一次的失败原因会
    # 让「本次没得迁」被误报成「本次迁失败」。
    MIGRATION_ERROR = ""
    if APP_DIR != Path.home() / ".arcquill":
        return False  # 用户显式指定了数据目录，不擅自迁移
    if DB_PATH.exists():
        return False
    for name, db_name in LEGACY_HOMES:
        source = Path.home() / name
        if not source.is_dir():
            continue
        # 找到了就不再往下试更旧的一代：迁移失败时继续搬更旧的数据，等于用
        # 一份更旧的词库覆盖用户最近一次的记录。
        return _migrate_from(source, db_name)
    return False


def ensure_dir() -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)


# ---------- 单字段校验（返回 None 表示该值不可用） ----------


def _coerce_text(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _coerce_provider(value: object) -> str | None:
    text = _coerce_text(value)
    return text if text in PROVIDERS else None


def _coerce_veil(value: object) -> str:
    """背景蒙版档位。不认识的值一律退回默认档，而不是留着一个界面用不了的值。"""
    return veil_level(value)


def _coerce_theme(value: object) -> str:
    """界面主题。不认识的值一律退回默认主题（同 _coerce_veil 的理由）。"""
    return theme_id_of(value)


def _coerce_recent(value: object) -> list[str]:
    """最近背景图列表。

    只认字符串列表，逐项去空、去重（保留首次出现的顺序）、截断到上限。任何
    非列表输入（包括被手改坏成字符串的）都退回空列表——这个字段纯粹是便利，
    它坏掉不该影响别的任何东西，也不值得为此给用户报错。
    """
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        if not isinstance(item, str):
            continue
        text = item.strip()
        if text and text not in out:
            out.append(text)
        if len(out) >= RECENT_BACKGROUNDS_MAX:
            break
    return out


def _coerce_timeout(value: object) -> float | None:
    # bool 是 int 的子类，`True` 会被当成 1 —— 必须显式排除，
    # 否则 `"timeout": true` 会静默变成一个 1 秒的超时。
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)) and value > 0:
        return float(value)
    return None


def _coerce_bool(value: object) -> bool | None:
    """只认真正的布尔值。

    不做「字符串 'false' 也当假」这类宽松转换：配置文件被手改坏时，
    猜出来的值与用户的本意可能正好相反，而开关类字段猜反了不会报错，
    只会表现成「设置没生效」——比退回默认值更难查。
    """
    return value if isinstance(value, bool) else None


def _coerce_int(value: object) -> int | None:
    """非负整数。bool 是 int 的子类，必须显式排除（同 _coerce_timeout 的理由）。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    return None


def _coerce_timestamp(value: object) -> str | None:
    """只认 `YYYY-MM-DD HH:MM:SS`，空串合法（表示「没有」）。

    这个值会直接与库里的 `created_at` 做**字符串**比较（SQLite 里没有日期类型，
    两边都是可字典序比较的定长文本）。放一个 '2026/11/10' 或 '昨天' 进去不会
    报错，只会让「自上次导出以来」悄悄漏掉或重复一批词——而用户从结果上看不出
    哪里不对。所以格式在这里把死。
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return ""
    try:
        datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return text


_VERSION_RE = re.compile(r"^\d+(?:\.\d+){0,3}$")


def _coerce_version(value: object) -> str | None:
    """只认一到四段纯数字的版本号，空串合法（表示「还没有锚点」）。

    这个值唯一的用途是与 `APP_VERSION` 逐位比较，决定升级后要不要显示更新
    说明。写进 `'v1.7'` 或 `'latest'` 不会报错，只会让那条比较静默失效——
    表现是「升级了但没提示」，而用户根本不知道本来该有提示。所以格式在这里卡死，
    并且统一去掉 v 前缀，让比较两边形态一致。
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return ""
    text = text.lstrip("vV")
    return text if _VERSION_RE.match(text) else None


_COERCERS: dict = {
    "provider": _coerce_provider,
    "base_url": _coerce_text,
    "model": _coerce_text,
    "timeout": _coerce_timeout,
    "offline_fallback": _coerce_bool,
    "tray_enabled": _coerce_bool,
    "background_image": _coerce_text,
    "background_blur": _coerce_bool,
    "background_veil": _coerce_veil,
    "background_recent": _coerce_recent,
    "theme": _coerce_theme,
    "english_font": normalize_english_font,
    "onboard_version": _coerce_int,
    "analytics_enabled": _coerce_bool,
    "analytics_consent_decided": _coerce_bool,
    "analytics_schema_version": _coerce_int,
    "report_name": _coerce_text,
    "check_updates": _coerce_bool,
    "skip_update_version": _coerce_version,
    "last_export_at": _coerce_timestamp,
    "last_seen_version": _coerce_version,
    "skip_update_note": _coerce_bool,
    # 必须登记在这里。save_config() 只保存 _COERCERS 里出现过的字段，
    # 漏登记的表现是「在设置里关掉兜底、重启后又自己打开了」——
    # 开关形同虚设，而且不会报任何错。
}


def _read_raw() -> object:
    """读取配置文件内容；任何读取 / 解析失败都返回 None。"""
    if not CONFIG_PATH.exists():
        return None
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None


def load_config() -> dict:
    """读取配置，非法或缺失的字段一律退回默认值。**本函数不抛异常。**"""
    cfg = dict(DEFAULT_CONFIG)
    raw = _read_raw()
    # 合法 JSON 不等于我们期望的对象：`5` / `true` / `null` / `[1,2]` 都会让
    # dict.update() 抛 TypeError，而它并不被 except ValueError 覆盖——
    # 「容错」必须显式判断类型，不能指望异常类型恰好对得上。
    if isinstance(raw, dict):
        for key, coerce in _COERCERS.items():
            if key in raw:
                value = coerce(raw[key])
                if value is not None:
                    cfg[key] = value
    # 列表字段必须是**新的一份**：`dict(DEFAULT_CONFIG)` 是浅拷贝，配置文件里
    # 没有这个键时 cfg 与 DEFAULT_CONFIG 会指向同一个列表对象，改一处等于改全局
    # 默认值——下一个实例就会带着上一个实例的「最近使用」启动。
    cfg["background_recent"] = _coerce_recent(cfg.get("background_recent"))
    return cfg


def save_config(cfg: dict) -> None:
    """写入配置。只保存已知字段，且只保存通过校验的值。

    落盘走 `atomic.write_text`（同目录 .tmp → os.replace），不是直接 write_text。
    配置里现在存着「用户已同意统计」「用户已拒绝统计」这类**必须留存**的选择：
    写一半坏掉时，读取侧会静默退回默认值，用户的选择就丢了，下次启动还会重新
    弹一遍告知页——看起来像程序没记住，实际是文件被写坏了。
    """
    ensure_dir()
    merged = dict(DEFAULT_CONFIG)
    if isinstance(cfg, dict):
        for key, coerce in _COERCERS.items():
            if key in cfg:
                value = coerce(cfg[key])
                if value is not None:
                    merged[key] = value
    atomic.write_text(
        CONFIG_PATH, json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def check_config(cfg: dict) -> str | None:
    """返回第一条人类可读的问题描述；配置可用时返回 None。

    给界面在「保存」之前调用，把问题挡在源头——否则用户要等到下一次查词
    失败（甚至下次启动）才知道自己填错了。
    """
    if not isinstance(cfg, dict):
        return "配置内容无效"

    provider = cfg.get("provider")
    if provider not in PROVIDERS:
        return "接入模式无效，请重新选择"

    if provider == "offline":
        # 离线词典不访问网络，但词库文件必须真的在——否则用户切过去
        # 只会在第一次查词时失败，那时他早已忘了自己改过设置
        from .providers.offline import resolve_offline_dict

        if resolve_offline_dict() is None:
            return "未找到离线词库文件，无法使用离线词典模式"
        return None

    if provider == "mock":
        # 离线示例模式不访问网络，地址与模型都无关紧要
        return None

    base_url = cfg.get("base_url")
    if not isinstance(base_url, str) or not base_url.strip():
        return "请填写接口地址，例如 https://api.deepseek.com/v1"
    if not base_url.strip().lower().startswith(("http://", "https://")):
        return "接口地址需要以 http:// 或 https:// 开头"

    model = cfg.get("model")
    if not isinstance(model, str) or not model.strip():
        return "请填写模型名称，例如 deepseek-chat"

    if _coerce_timeout(cfg.get("timeout", DEFAULT_TIMEOUT)) is None:
        return "超时时间需要是大于 0 的秒数"

    # `background_image` 刻意**不在这里校验**。理由：它是装饰性字段，而
    # check_config 的作用是「拦住会让程序不可用的配置」。若图片路径失效也报错，
    # 用户把图片挪了个位置之后就再也保存不了设置——一个装饰把他的配置界面锁死
    # 了。路径失效的正确处理是「不显示背景」，由设置界面就地说明（见
    # SettingsDialog._sync_background）。
    return None
