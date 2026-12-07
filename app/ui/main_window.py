"""主窗口。"""

from __future__ import annotations

import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEventLoop, QSettings, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QDesktopServices,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..config import (
    APP_DIR,
    APP_NAME,
    KEY_PATH,
    RECENT_BACKGROUNDS_MAX,
    ensure_dir,
    load_config,
    save_config,
)
from ..core import analytics
from ..core.db import RestoreFailed, backup_to, rebuild_fts
from ..core.dictionary import DictionaryService
from ..core.exporter import (
    PdfFontUnavailable,
    export_anki,
    export_csv,
    export_json,
    export_markdown,
    export_pdf,
    export_text,
    export_wordlist,
)
from ..core.importer import (
    ImportOutcome,
    ParsedWord,
    ParseResult,
    parse_text,
    read_import_text,
    run_import,
    split_words,
)
from ..core import review
from ..core import update as update_check
from ..core.log import get_logger, log_exception
from ..core.models import Entry, Phrase, join_tags, pos_label, split_pos
from ..core.repository import (
    STATE_ALL,
    STATE_ARCHIVED,
    STATE_DUE,
    STATE_LABELS,
    STATE_MASTERED,
    STATE_NEW,
    Repository,
)
from ..core.speech import speaker as speech_speaker
from ..providers import build_provider, provider_status
from ..providers.base import provided_fields, provider_label, supports_phrases
from ..security.keystore import load_api_key
from ..version import APP_VERSION
from .background import BackgroundRenderer
from .export_dialog import EXPORT_FORMATS, ExportDialog, FormatHelpDialog
from .hotkey import HOTKEY_TEXT, GlobalHotkey, clipboard_seed
from .hotkey import available as hotkey_available
from .refresh_dialog import RefreshDialog
from .review_dialog import ReviewDialog
from .settings import SettingsDialog
from .stats_panel import StatsPanel
from .theme import BG_VEIL_DEFAULT, palette, theme_id_of, veil_level
from .typography import set_english_font, stylesheet
from .widgets import EntryCard, EntryDetail
from .workers import submit

_USER_ROLE = Qt.ItemDataRole.UserRole


def _widget_alive(widget: QWidget) -> bool:
    """控件的 C++ 对象是否还在。

    `QTimer.singleShot` 带 context 的重载本该在 context 析构后取消投递，但
    `--selfcheck` 这条路径证明它挡不住：`deleteLater()` 与排在同一轮事件处理里的
    回调撞在一起时，回调照样执行，随后在 `super().__init__(parent)` 处抛
    `Internal C++ object (MainWindow) already deleted`。退出码不受影响，可一段
    traceback 打在 stderr 上，看起来就像崩了。

    判据用「访问任意 Qt 属性」：已析构的包装器一碰就抛 `RuntimeError`，比记一个
    标志位可靠，也不依赖 `shiboken6` 这个间接依赖在打包后是否被收集进来。
    """
    try:
        widget.objectName()
    except RuntimeError:
        return False
    return True


# 内容区的三个页。用字符串而不是 0/1/2：复习页是动态挂上去的，索引会变，
# 而 `setCurrentWidget` 拿的是控件；只有段选状态需要认名字。
PAGE_WORDS = "words"
PAGE_REVIEW = "review"
PAGE_STATS = "stats"

# 侧栏原始字标的逻辑高度；窄窗口按可用宽度等比缩小。
_BRAND_HEIGHT = 35


def _brand_pixmap(theme_id: str) -> QPixmap | None:
    from .branding import brand_pixmap
    return brand_pixmap(theme_id, _BRAND_HEIGHT)

# 左栏在看哪个集合。**只在这一处定义**：列表、搜索、排序、删除、撤销、导出
# 全都按它分派。各处各写一次字符串判断的话，漏掉的那一处会安静地按另一个
# 集合办（比如在词组模式下删掉一个同号词条），而界面只会显示「已删除」。
MODE_WORDS = "words"
MODE_PHRASES = "phrases"

# 拖拽落点按后缀分派：生词表去导入，图片去当窗口背景。两份表都是**唯一一份
# 定义**——图片那组必须与设置里文件对话框的过滤器一致，各写一份的话会出现
# 「对话框里选得到、拖进来却不认」这种自相矛盾的行为。
# 生词表这组同理：`.docx` 加进这里，就必须同时加进 `_do_import` 的对话框过滤器。
_WORD_SUFFIXES = (".txt", ".md", ".json", ".xml", ".docx", ".docm")
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif")

# 文件对话框的过滤器**从上面那份后缀表派生**，不再手写一遍字面量：
# 两处各写一份时，改了其中一处就会出现「对话框里选得到、拖进来却不认」。
# 派生之后这种不一致在结构上不可能发生，自检里也不用再盯一个「两边要一样」
# 的约定（那种约定迟早会被忘掉一次）。
_WORD_FILTER = "生词表 (" + " ".join(f"*{s}" for s in _WORD_SUFFIXES) + ");;所有文件 (*)"

# 每种「来源格式」对应的识别依据说明。
#
# **键必须与 `importer.parse_text()` 实际返回的 `source_format` 逐字相同。**
# 写错一个字，用户看到的就永远是兜底那句「按普通生词表读的」，而他真正走的
# 路径没人说得出来——**谎报比不报更糟**。这不是假想的风险：这两个键曾经写成
# 「ArcQuill 导出（纯文本）」与「ArcQuill 导出（Markdown）」，而解析器返回的是
# 「ArcQuill 文本导出」与「ArcQuill Markdown 导出」，于是**本程序自己导出的文件
# 也被说成普通生词表**，一直没被发现。现在自检里有一条断言盯着它们不许分家。
_FORMAT_HOW = {
    "ArcQuill 文本导出": "按导出格式读的，只取「N. 单词」那一行，并还原备注",
    "ArcQuill Markdown 导出": "按导出格式读的，只取「## 单词」那一行，并还原备注",
    "ArcQuill JSON 导出": "按 JSON 结构读的，取每个词条的 lemma、备注与释义",
    "有道单词本（XML）": "按 XML 结构读的，取每个 <word> 的单词与 <trans> 释义",
}
_FORMAT_HOW_DEFAULT = "按普通生词表读的：每行取英文词，用逗号列开的会整行收下"


def _dismiss_progress(progress: QProgressDialog) -> None:
    """收掉进度框，并让它**真的从屏幕上撤掉**再往下走。

    只 `close()` 是不够的。这条收尾路径紧接着要做 `_reload_list()`——重建整表
    卡片，是几百毫秒到几秒的同步重活；主线程被占满的这段时间里，隐藏请求得不到
    处理，用户看到的就是「进度条停在 100% 不动」；等 `_report_import()` 弹出模态
    结果框、事件循环跑起来，它才消失。**「导入完成却卡在 100%，要过一会才能关掉」
    的成因就在这几行之间**，而不是进度本身没跑完。

    所以这里补 `processEvents`，并且**排除用户输入**：

    - 不排除的话，用户在这几毫秒里再点一次「导入」会重入 `_do_import`——
      此刻 `_import_progress` 已置 None，它会开一轮新导入，与正在收尾的这一轮
      抢列表状态；
    - 排除之后，窗口系统照样处理隐藏与重绘，而这正是要解决的那一件事。

    两次而不是一次：一次 `processEvents` 处理的是**隐藏**，紧接着还要处理一次
    重绘——屏幕上那块残留的 100% 只有在重绘之后才真的消失。两次的代价是微秒级。

    `hide()` 与 `close()` 都给：`hide()` 是明确的「从屏幕上撤掉」，`close()` 走的
    是 QDialog 的关闭流程。单靠 `close()` 时，模态关系与嵌套事件循环都可能把
    hide 推迟到下一个循环——而那正是用户抱怨的那一段。

    顺带把「取消」按钮摘掉：`canceled` 已经在上面断开（`setValue(maximum)` 会让
    `QProgressDialog` 自己补发一次 canceled，而此刻我们已经在收尾了），
    留着它只会让用户点了没反应、看起来像卡死。
    """
    try:
        progress.canceled.disconnect()
    except (RuntimeError, TypeError):
        pass
    progress.setCancelButton(None)
    progress.setValue(progress.maximum())
    progress.setEnabled(False)
    progress.hide()
    progress.close()
    app = QApplication.instance()
    if app is not None:
        for _ in range(2):
            app.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)


def _brief(text: str, limit: int = 44) -> str:
    """把可能很长的一句话压成一行短摘要。

    失败原因是写给「单个词为什么没进来」的，往往带着整段出路建议；
    直接塞进清单弹窗会把版面撑散，反而看不清是哪个词出的问题。
    完整原因会随清单文件一起落盘，不在这里丢。
    """
    flat = " ".join(str(text or "").split())
    return flat[:limit] + ("…" if len(flat) > limit else "")

# 每次往列表里塞多少行。QListWidget 一次性插入上万行会明显卡顿（每行还要
# 建一张卡片控件），所以列表改成**滚动到底再加载下一段**。
#
# 这里给的是「一页」，不是「上限」：旧版本用 LIST_LIMIT=1000 硬截断，超出之后
# 只能靠搜索缩小范围——用户攒到一千条就不再长了，而他并不知道自己被截断了
# （计数标签写着「已显示 1000 条 · 共 1327 条 · 请用搜索缩小范围」，仍是一句
# 让人放弃的话）。按需加载把上限去掉，只保留「一次画多少」。
LIST_PAGE = 200

# 距离底部还有多少像素时开始加载下一页。提前一屏，滚到底时下一段已经在手上，
# 不会出现「滚到底、停一下、然后才长出来」的顿感。
LIST_PREFETCH = 240

# 导入时一次交给后台的词数。分批是为了让「取消」有落点、进度能走：
# 整批一次提交的话，用户点了取消也要等全部跑完才停得下来。
IMPORT_BATCH = 10


class MainWindow(QMainWindow):
    def __init__(
        self, repo: Repository, service: DictionaryService, config: dict
    ) -> None:
        super().__init__()
        self.repo = repo
        self.service = service
        self.config = config
        self._init_edit_state()
        self._init_view_state()
        self._init_background_state()
        self._init_import_state()
        self._init_refresh_state()
        self._init_tray_state()
        self._init_stats_state()
        self._start()

    def _init_edit_state(self) -> None:
        """自动保存、撤销与筛选的待写值。"""
        self._pending_note: tuple[int, str] | None = None
        # 标签与备注走同一条自动保存通道，但各自记一份待写值：用户完全可能
        # 改了备注又改标签，两者都在防抖窗口里等着落库。
        self._pending_tags: tuple[int, str] | None = None
        # 当前按哪个标签筛选（空串＝不筛）。放在左栏下拉里，与搜索框是**与**
        # 的关系——两个条件同时生效，而不是后一个把前一个顶掉。
        self._tag_filter = ""
        # 最近一次被删的东西。用于状态栏那个「撤销」——只留最近一条：
        # 一个删除栈会让「撤销」变成「撤销到哪一步」，而用户要救的永远是
        # 刚刚手滑的那一下。
        #
        # 存的是 **(类别, 快照)** 而不是裸 `Entry`：撤销要认得出删的是词条还是
        # 词组——两者是两张各自从 1 发号的表，同一个数字在两边是两条毫不相干
        # 的数据（详见 db.DDL 里 phrases 的建表注释）。
        self._last_deleted: tuple[str, object] | None = None

    def _init_view_state(self) -> None:
        """左栏看哪个集合，以及详情区的渲染去重状态。"""
        # 左栏此刻在看哪个集合：生词本还是词组收藏。列表、搜索、排序、导出
        # 全都按它分派——**只有一处判据**，各处各判一次必然有一处会忘。
        self._mode = MODE_WORDS
        # 内容请求序号：只有最新一次请求的结果才允许上屏（见 _next_seq）
        self._content_seq = 0
        # 当前详情区正显示哪条词条（按 id）。用于挡住「程序化选中触发的重复
        # 渲染」——见 _on_item_changed 里那段说明，它会让失败原因凭空消失。
        self._displayed_id: int | None = None
        # 当前高亮的那张卡片。不靠 currentItemChanged 的 previous 参数去反选：
        # 列表重载时 clear() 已把旧项连同旧卡片一起销毁，拿着已删除的对象去访问
        # 会抛 RuntimeError，而这条路径恰好在「删完一条接着重载」时必经。
        self._selected_card: EntryCard | None = None
        # 两个筛选条件。与标签筛选、搜索框一起构成「这一屏显示哪些词条」的四个
        # 正交条件，判据统一在 `Repository.query_entries` 里。
        self._state_filter = STATE_ALL
        self._pos_filter = ""
        # 这一屏的**完整**结果，以及已经画出来的行数。列表只画前 `_rendered`
        # 条，滚到底再补一页——所以列表能装下多少条不再有上限。
        self._visible_entries: list[Entry] = []
        self._rendered = 0
        # 补渲染的重入闸。`addItem` 会移动滚动条，而滚动条变化又会触发加载判断：
        # 不挡的话一次滚动能连着补好几页，用户看到的是「一滑到底就卡一下」。
        self._loading_more = False
        # 首启引导走到第几步：0 不在引导里，1 等用户查词，2 等他评一次分。
        # 状态放在窗口上，因为「下一步该提示什么」要等异步的查词结果回来才知道。
        self._practice_step = 0

    def _init_background_state(self) -> None:
        """背景图与当前主题。"""
        # 背景图。状态挂在这里而不是每帧现读配置：paintEvent 会被调很多次，
        # 每次都去读文件等于每次重绘都碰一次磁盘。
        self._background = BackgroundRenderer()
        self._bg_blur = False
        # 背景透出的档位（面板铺自身底色的不透明度）。见 theme 的档位表。
        self._bg_veil = BG_VEIL_DEFAULT
        self._background_ok = False
        # 当前主题。窗口自己也应用一次（而不是只依赖 main.py 启动时设过），
        # 这样自检 / 截图脚本直接构造 MainWindow 时拿到的也是正确的配色。
        self._theme = theme_id_of(self.config.get("theme"))

    def _init_import_state(self) -> None:
        """导入的跨批次账目。

        这些必须挂在实例上而不是藏在某一层的闭包里：整批导入被拆成多次后台
        往返（见 IMPORT_BATCH），每批回来都要接着上一批的账继续记，而每次往返
        之间事件循环是活的。
        """
        self._import_queue: list[ParsedWord] = []
        self._import_total = 0
        self._import_done = 0
        self._import_outcome = ImportOutcome()
        self._import_known: set[int] = set()
        self._import_cancelled = False
        self._import_error = ""
        self._import_progress: QProgressDialog | None = None
        # 这一批词是从哪来的（文件导入 / 输入框批量查词）。报告文案要用它：
        # 批量查词走的是与导入同一条链路，但把结果说成「导入完成」会让用户
        # 以为程序自己去读了个文件。
        self._import_origin = "导入"

    def _init_refresh_state(self) -> None:
        """批量重查的账目。与导入那套分开记。

        一次重查每条都要一次接口往返，没法按批合并；而且两者的「失败」含义
        完全不同——导入的失败是「这个词没进来」，重查的失败是「这一条保持
        原样」。混用一套计数，报告里就会把这两种事说成同一件。
        """
        self._refresh_queue: list[tuple[int, str]] = []
        self._refresh_total = 0
        self._refresh_done = 0
        self._refresh_updated: list[int] = []
        self._refresh_kept: list[tuple[str, str]] = []
        self._refresh_cancelled = False
        self._refresh_progress: QProgressDialog | None = None

    def _init_tray_state(self) -> None:
        """托盘与全局热键。

        `_quitting` 区分「关掉窗口」与「真的退出」：有托盘时前者只是藏起来
        （热键才能随时唤出），后者必须真的结束进程。没有这个开关，托盘菜单里的
        「退出」会走同一条 close() 路径，于是用户点了退出、窗口消失、进程还在
        ——一个再也打不开的常驻程序。
        """
        self._quitting = False
        self._tray: QSystemTrayIcon | None = None
        self._tray_menu: QMenu | None = None
        self._hotkey: GlobalHotkey | None = None
        self._tray_hinted = False

    def _init_stats_state(self) -> None:
        """统计用的一次性状态。

        三类信息都只在「刚发生的那一次操作」里有意义：起点时间（算耗时）、
        是否失败（算成功率）、来源（手动还是剪贴板）。放在窗口上而不是参数里
        传：回调是异步的，经 submit 绕一圈回来时已经没有调用栈可以带参数了。
        """
        self._lookup_started = 0.0
        self._lookup_failed = False
        self._op_name = "lookup"
        self._lookup_kind = "online"
        self._lookup_cached = False
        # 这一趟带没带语境。放在窗口上而不是参数里：结果经 submit 绕一圈回来，
        # 调用栈已经没了，而状态栏那句「这次没有给出语境解释」要用它。
        self._lookup_context = ""
        self._pending_source = "manual"
        # 备份恢复要关掉 main 里那个连接才能替换文件，所以具体流程由 main 注入。
        # 为 None 时（自检、截图脚本直接构造窗口）按钮不出现。
        self.restore_hook = None
        # 恢复失败且连接已关时置位：此后所有写操作都不该再试（见
        # `_handle_restore_failure`）。放在这里而不是 `__init__`，是因为它属于
        # 「这一次运行的状态」，与上面几项同类。
        self._session_dead = False

    def _start(self) -> None:
        """窗口外观、界面装配与启动序列。顺序有依赖，见各步注释。"""
        self.setWindowTitle("ArcQuill · 英语生词本")
        self.resize(1380, 900)
        self.setMinimumSize(760, 520)
        # 收下拖进窗口的 txt 生词表——「把文件拖进来」是比翻文件对话框
        # 更省事的一键导入路径
        self.setAcceptDrops(True)

        set_english_font(self.config.get("english_font"))
        self._build_ui()
        # 主题先于背景：两者都会 repolish，但背景图那条还要读样式表里生成的
        # 半透明规则，样式表换了就必须在它之后重算一次。
        self._apply_theme(self._theme)
        # 背景图要在界面搭好之后才能挂：它要 repolish 窗口与状态栏，而状态栏
        # 是在 _build_ui 里才建出来的。
        self._apply_background()
        # 恢复窗口状态必须早于 _wire_signals：内部会改动排序下拉框的选中项，
        # 此时信号尚未接上，才不会多触发一次列表重载。
        self._restore_state()
        self._wire_signals()
        self._reload_list()
        # 语境入口与朗读按钮都取决于「当前来源/系统能不能做这件事」，
        # 要在界面建好之后按真实能力摆一次，而不是先摆出来再说。
        self._sync_context_available()
        self.detail.set_speech(speech_speaker().available())
        # 托盘要在界面搭完之后建：气泡与菜单都要一个活着的窗口做父级。
        self._setup_tray()
        # 首次启动（或教程升级后）弹出欢迎页。用 singleShot 延后到事件循环：
        # 窗口要先 show() 出来，弹窗才有正确的父级与层级。
        #
        # 两个调用都带上 `self` 作为 context：窗口在排队期间被销毁时，Qt 会
        # 直接取消这次投递。不带的话，`--selfcheck` 那种「建完窗口立刻退出」
        # 的路径会在回调里撞上已析构的 C++ 对象，抛
        # `Internal C++ object (MainWindow) already deleted`——它不影响退出码，
        # 但一段 traceback 打在 stderr 上，看起来像崩了。
        QTimer.singleShot(0, self, self._maybe_show_first_run)
        # 检查更新排在首次引导之后：启动瞬间要先把界面给出来，而更新是
        # 「知道了就行」的信息，晚两秒再问完全不影响任何事。
        QTimer.singleShot(2600, self, self._start_update_check)

    # ---------- 托盘与全局热键 ----------

    def _setup_tray(self) -> None:
        """建托盘图标并注册全局热键。

        **这里每一道前置检查都是「不满足就干脆不建」，不是「建了再说」。**
        托盘不存在时把窗口藏起来，用户会以为程序已经退出，而进程还占着数据库
        锁——下一次双击 exe 得到的是「ArcQuill 已在运行」，且没有任何窗口能操作。
        所以宁可没有托盘（关闭窗口就真的退出），也不要一个有托盘的半成品。
        """
        if not bool(self.config.get("tray_enabled", True)):
            return
        if not hotkey_available():
            return
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        app = QApplication.instance()
        if app is None:
            return

        tray = QSystemTrayIcon(app.windowIcon(), self)
        tray.setToolTip(f"ArcQuill · 英语生词本（{HOTKEY_TEXT} 唤出）")

        menu = self._build_tray_menu()
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()

        self._tray = tray
        self._tray_menu = menu
        # 托盘常驻的前提是「最后一个窗口关掉也不退出应用」，否则隐藏窗口会
        # 连带结束进程，热键随之失效。
        app.setQuitOnLastWindowClosed(False)

        hotkey = GlobalHotkey(self._on_hotkey, self)
        self._hotkey = hotkey
        if not hotkey.register():
            # 注册失败必须当场说。沉默的表现是「按了没反应」，用户会归咎于
            # 程序坏了，而不是「这个键被别的软件占了」。
            self.statusBar().showMessage(
                f"热键 {HOTKEY_TEXT} 被其他程序占用，已改为只在托盘菜单里操作；"
                f"关掉占用它的程序后重启本程序即可恢复",
                10000,
            )

    def _build_tray_menu(self) -> QMenu:
        """托盘右键菜单：显示主窗口 / 退出。

        单独成方法不是为了复用，是为了**让界面测试摸得着**：菜单只在点托盘
        图标那一瞬间出现在系统托盘区，截图脚本抓不到；而托盘本身在离屏平台上
        建不起来（`isSystemTrayAvailable()` 为假），整条路径测不到。
        抽出这一层之后，测试直接用同一份代码建菜单、离屏渲染、量对比度——
        量的是真实链路，不是照着样式表另抄一份。
        """
        menu = QMenu(self)
        act_show = menu.addAction("显示主窗口")
        act_show.triggered.connect(self._restore_from_tray)
        menu.addSeparator()
        act_quit = menu.addAction("退出")
        act_quit.triggered.connect(self._quit_from_tray)
        return menu

    def _teardown_tray(self) -> None:
        """撤掉托盘与热键。重复调用安全。"""
        if self._hotkey is not None:
            self._hotkey.unregister()
            self._hotkey = None
        if self._tray is not None:
            self._tray.hide()
            self._tray.setContextMenu(None)
            self._tray.deleteLater()
            self._tray = None
        self._tray_menu = None

    def _apply_tray_enabled(self) -> None:
        """设置里改了「托盘常驻」之后就地生效，不用重启程序。"""
        want = bool(self.config.get("tray_enabled", True))
        if want and self._tray is None:
            self._setup_tray()
        elif not want and self._tray is not None:
            self._teardown_tray()
            app = QApplication.instance()
            if app is not None:
                app.setQuitOnLastWindowClosed(True)

    def _should_hide_to_tray(self) -> bool:
        """关窗口时该不该收进托盘，而不是真退出。

        四个条件缺一不可：不是真退出、这次会话还能用、托盘真的在、配置还开着。
        「会话还能用」这一条是恢复失败之后的出口：连接已关，窗口藏进托盘就成
        一个既不能用、也退不掉的进程。
        """
        return (
            not self._quitting
            and not self._session_dead
            and self._tray is not None
            and self._tray.isVisible()
            and bool(self.config.get("tray_enabled", True))
        )

    def _hint_hidden_to_tray(self) -> None:
        """第一次收进托盘时说一句，之后不再说。

        不说的话，「关窗口没退出」会被理解成关不掉；每次都说的话，就成了
        每次都要点掉的骚扰。
        """
        if self._tray_hinted or self._tray is None:
            return
        self._tray_hinted = True
        self._tray.showMessage(
            "ArcQuill 还在后台运行",
            f"按 {HOTKEY_TEXT} 随时唤出；不想要托盘的话，在设置里关掉「托盘常驻」。",
            QSystemTrayIcon.MessageIcon.Information,
            6000,
        )

    def _restore_from_tray(self) -> None:
        """把窗口从托盘 / 最小化状态提到前台。"""
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_tray_activated(self, reason) -> None:
        # 单击与双击都还原窗口。只认双击的话，不少用户（尤其是第一次用托盘
        # 图标的人）会点一下就觉得「没反应」。
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self._restore_from_tray()

    def _quit_from_tray(self) -> None:
        """托盘菜单里的「退出」：真的结束进程。"""
        self._quitting = True
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _on_hotkey(self) -> None:
        """热键触发：窗口提到前台，剪贴板里的词预填进输入框。

        预填的东西决定落到哪个集合：2 个词以上只可能是词组（导入侧同一条判据），
        留在生词本模式的话回车会把它拆成两个词分别去查。
        """
        self._restore_from_tray()
        seed = clipboard_seed(QApplication.clipboard().text())
        if not seed:
            self.input.setFocus()
            self.input.selectAll()
            self.statusBar().showMessage(
                f"剪贴板里没有可查的词。窗口已就绪，直接输入即可（{HOTKEY_TEXT} 随时唤出）",
                4000,
            )
            return
        target = MODE_PHRASES if len(seed.split()) >= 2 else MODE_WORDS
        if self._mode != target:
            self._switch_mode(target)
        self.input.setText(seed)
        self.input.selectAll()
        self.input.setFocus()
        # 这一次查词是从剪贴板来的。统计里区分手输与剪贴板，是为了知道热键
        # 到底有没有人用——这是判断「这个功能值不值得留」的唯一依据。
        self._pending_source = "clipboard"

    def _maybe_show_onboarding(self) -> None:
        """教程版本落后、或程序刚升级时，弹出欢迎页。

        两条判据是分开的，任意一条成立就弹：
        - `onboard_version < CURRENT_ONBOARD_VERSION`：教程大改，谁都要看一遍；
        - `last_seen_version` 比当前版本旧：刚从旧版升上来，第一屏换成更新说明。

        首装不显示更新说明。判据是 `onboard_version == 0`——它意味着欢迎页本身
        都没走过，那这个人没有「上一次」，讲「这次改了什么」对他没有意义。
        """
        from .onboarding import CURRENT_ONBOARD_VERSION, OnboardingDialog

        seen = self.config.get("onboard_version", 0)
        tutorial_due = not isinstance(seen, int) or seen < CURRENT_ONBOARD_VERSION
        notes = self._pending_update_notes()
        if not tutorial_due and not notes:
            self._remember_version()
            return

        dialog = OnboardingDialog(self._theme, parent=self, update_notes=notes)
        dialog.exec()
        self.config["onboard_version"] = CURRENT_ONBOARD_VERSION
        self.config["last_seen_version"] = APP_VERSION
        # 只有真显示了更新页、用户也真勾了，才写这个开关。首装路径上
        # `skip_note_box` 根本不存在，读它会 AttributeError。
        if notes and dialog.skip_update_notes:
            self.config["skip_update_note"] = True
        save_config(self.config)
        # 用户在第三页点了「带我查第一个词」。引导的真实动作在主窗口这边，
        # 因为要聚焦输入框、听查词结果、再等一次评分——都是窗口的职责。
        if dialog.practice:
            self._start_practice()

    def _pending_update_notes(self) -> tuple:
        """升级后该在欢迎页摊开哪些版本说明。两种人返回空：首装、勾过不再提示。"""
        from ..core import changelog

        if bool(self.config.get("skip_update_note", False)):
            return ()
        seen = self.config.get("onboard_version", 0)
        if not isinstance(seen, int) or seen <= 0:
            return ()
        last = str(self.config.get("last_seen_version", "") or "")
        return changelog.welcome_releases(last)

    def _remember_version(self) -> None:
        """把当前版本写回配置，下次启动才知道自己是升上来的。

        值没变就不落盘：这个方法每次启动都会走一遍，配置文件的修改时间不该
        跟着启动次数一起变。
        """
        if str(self.config.get("last_seen_version", "") or "") == APP_VERSION:
            return
        self.config["last_seen_version"] = APP_VERSION
        save_config(self.config)

    # ---------- 首启引导：跟着做一遍 ----------
    #
    # 三步都靠**已经发生的事**推进，不做假交互：第 1 步等真实查词成功，第 2 步
    # 等复习会话里真的评过分。用户中途放弃时状态就停在那里，不会因为「他点了
    # 跳过但引导还在」而出现一个永远走不完的流程。

    _PRACTICE_STEPS: tuple[str, str] = (
        "第 1 步：在上方输入框里打一个英文单词，按回车。查到的词会自己进生词本。",
        "第 2 步：右侧详情已经出来了。点左栏「待复习」，给它评一次分。",
    )

    def _start_practice(self) -> None:
        """进入第 1 步：把焦点放到输入框，并把该做什么写在状态栏。

        用状态栏而不是弹一个「第 1 步」的小窗：查词过程本来就在状态栏上报告，
        再开一个窗要用户去点掉，而他真正要做的是打字。
        """
        self._practice_step = 1
        if self._mode != MODE_WORDS:
            self._switch_mode(MODE_WORDS)
        self.input.setFocus()
        self.statusBar().showMessage(self._PRACTICE_STEPS[0], 20000)

    def _practice_after_lookup(self) -> None:
        if self._practice_step != 1:
            return
        self._practice_step = 2
        self.statusBar().showMessage(self._PRACTICE_STEPS[1], 20000)

    def _practice_after_review(self, graded: int) -> None:
        if self._practice_step != 2 or not graded:
            return
        self._practice_step = 0
        self.statusBar().showMessage(
            "引导做完了。以后想复习就点「待复习」，想查词还是直接回车。", 9000
        )

    # ---------- 检查更新 ----------

    def _start_update_check(self) -> None:
        """启动后静默问一次有没有新版本。

        失败时什么都不发生（`update.check` 自己吞掉所有异常并返回 None）：
        查不到更新是一件用户不关心也没法处理的事，为它弹窗等于用噪音换安全感。
        """
        if not _widget_alive(self):
            return
        if not bool(self.config.get("check_updates", True)):
            return
        submit(update_check.check, on_success=self._on_update_found)

    def _on_update_found(self, info) -> None:
        if info is None:
            return
        if self.config.get("skip_update_version") == info.version:
            return
        self._update_info = info
        self.update_label.setText(info.display())
        self.update_label.setToolTip(
            f"查看并更新（当前 {APP_VERSION}，最新 {info.version}）"
        )
        self.update_label.setVisible(True)

    def _open_update_page(self) -> None:
        if self._update_info is not None:
            self._show_update_dialog(self._update_info)

    def _check_updates_manual(self) -> None:
        self._show_update_dialog()

    def _show_update_dialog(self, info=None) -> None:
        from .update_dialog import UpdateDialog

        dialog = getattr(self, "_update_dialog", None)
        if dialog is None or not _widget_alive(dialog):
            dialog = UpdateDialog(self, info)
            self._update_dialog = dialog
        elif not dialog.isVisible() and not dialog.busy:
            dialog.deleteLater()
            dialog = UpdateDialog(self, info)
            self._update_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def _can_install_update(self) -> bool:
        from .workers import _ACTIVE, _ACTIVE_LOCK

        with _ACTIVE_LOCK:
            pending = any(w._fn.__module__ not in (
                "app.core.update", "app.core.self_update", "app.ui.update_dialog"
            ) for w in _ACTIVE)
        return (not pending and self.btn_query.isEnabled() and self.btn_export.isEnabled()
                and self._import_progress is None and self._refresh_progress is None
                and not self._session_dead and self._flush_edits())

    def _install_update(self, job: Path, dialog) -> None:
        from ..core.self_update import launch

        if not self._can_install_update():
            dialog._error("当前仍有任务或未保存的编辑，请稍后重试", "update")
            return
        try:
            self._save_state()
            launch(job)
        except Exception as exc:  # noqa: BLE001 - 保持原程序可用
            dialog._error(str(exc), "update")
            return
        self._quitting = True
        dialog.accept()
        self.close()
        QApplication.instance().quit()

    def _open_changelog(self) -> None:
        """打开全部版本的更新日志。顶栏的版本徽章点这里。"""
        from .changelog import ChangelogDialog

        ChangelogDialog(self._theme, parent=self).exec()

    def _maybe_show_first_run(self) -> None:
        """首启的两页按固定顺序弹：先欢迎页，后统计告知。

        两个都是模态框，必须串行。同时弹两个的结果是后者压住前者，用户关掉上面
        那个才发现底下还有一个；在没有窗口系统的环境里，则表现为整个进程卡在
        `exec()` 上，且不报错。
        """
        if not _widget_alive(self):
            return
        self._maybe_show_onboarding()
        self._maybe_show_consent()

    def _maybe_show_consent(self) -> None:
        """用户还没就本地统计表过态时问一次。

        **关掉窗口不算表态**：`choice` 仍是 None，配置不写，下次启动再问。
        把「无视弹窗」当成同意，是这类功能最容易越界的地方。
        """
        from .consent import ConsentDialog

        # 欢迎页的 `exec()` 是个嵌套事件循环，窗口可能就在那期间被 `deleteLater()`
        # 收走（`--selfcheck` 正是这条路径）。所以这里要再探一次，不能只靠
        # `_maybe_show_first_run` 入口那一道。
        if not _widget_alive(self):
            return
        if bool(self.config.get("analytics_consent_decided", False)):
            return
        dialog = ConsentDialog(self._theme, parent=self)
        dialog.exec()
        if dialog.choice is None:
            return
        self.config["analytics_enabled"] = bool(dialog.choice)
        self.config["analytics_consent_decided"] = True
        save_config(self.config)

    # ---------- 背景图 ----------

    def _apply_background(self) -> bool:
        """按当前配置加载 / 清除背景图，并让样式跟着切换。

        返回是否真的有一张可用的图。调用方（设置保存）据此决定状态栏要不要
        如实说明——图片没加载上却说「设置已保存」，用户会以为背景换好了。

        `hasBackground` 这个动态属性是给样式表用的：**没有图片时窗口必须铺回
        底色**，否则窗口会把底下没画东西的区域直接透出去（花屏）。属性变了
        必须 unpolish/polish 一次，Qt 不会主动重算样式。

        `bgVeil` 是「背景透出多少」的档位，决定面板铺白的不透明度（规则由
        theme.BG_VEIL_LEVELS 生成）。它**总是要设**，不能只在配了图时才设：
        档位切换发生在没有图的时刻时，属性若还留着上一次的值，等图配上来的
        那一瞬间就会先按旧档显示一次。
        """
        path = str(self.config.get("background_image") or "").strip()
        self._bg_blur = bool(self.config.get("background_blur", True))
        self._bg_veil = veil_level(self.config.get("background_veil"))
        loaded = self._background.set_source(path) if path else False
        if not path:
            self._background.clear()
        self._background_ok = loaded
        self.setProperty("bgVeil", self._bg_veil)
        for widget in (self, self.statusBar()):
            widget.setProperty("hasBackground", loaded)
        # 属性变了必须重算样式，Qt 不会自己做。而且**只 repolish 窗口本身不够**：
        # `QMainWindow[hasBackground="true"] QFrame#panel` 这类后代规则是挂在子控件
        # 的样式缓存上的，祖先的动态属性变了不会让那些缓存失效。实测踩过——面板
        # 一直沿用旧样式，现象是「背景换了，可面板还是不透」，而且不报任何错。
        # 子控件数量有限（百来个），只在这一刻重算一次，代价可以接受。
        self._repolish_all()
        self.update()
        return loaded

    def _repolish_all(self) -> None:
        """重算窗口与全部子控件的样式缓存。

        「祖先的动态属性变了，后代选择器不会失效」是 Qt 的行为，不是版本问题：
        `QMainWindow[hasBackground="true"] QFrame#panel` 挂在**子控件**的样式
        缓存上，光 repolish 窗口本身压不住它。换主题与换背景图都要走这一条，
        所以只有这一份实现——分两处写，迟早漏掉一处，而漏掉的那次不报任何错。
        """
        for widget in [self, self.statusBar(), *self.findChildren(QWidget)]:
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    # ---------- 主题 ----------

    def _apply_theme(self, theme_id: object) -> str:
        """切换界面主题并立即重绘。返回实际生效的主题名。

        换主题等价于换一整份样式表，走应用级 `setStyleSheet`。主题名**先归一化**：
        不认识的输入退回默认主题，因此「画出来的」与「存下来的」永远是同一套
        （配置被手改坏时，界面不该停在一个不存在的主题上）。
        """
        resolved = theme_id_of(theme_id)
        self._theme = resolved
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(stylesheet(resolved))
        if getattr(self, "review", None) is not None:
            self.review.setStyleSheet(stylesheet(resolved))
        # 字标是按主题深浅选素材的，不跟着换就会在深色主题下留一块浅色图形。
        self._refresh_brand()
        # setStyleSheet 会让 Qt 重算样式，但「重算样式」与「重画像素」是两件事；
        # 背景图是 paintEvent 画的，显式刷一次更稳。顺手把子控件缓存也过一遍，
        # 与换背景图走同一条路。
        self._repolish_all()
        self.update()
        return resolved

    def _refresh_brand(self) -> None:
        """按当前主题重取字标。素材缺失时退回文字，不留一块空白。"""
        if not hasattr(self, "brand"):
            return  # 主题可能在顶栏装好之前就被应用一次
        pixmap = _brand_pixmap(theme_id_of(getattr(self, "_theme", "")))
        if pixmap is None:
            self.brand.setPixmap(QPixmap())
            self.brand.setText(APP_NAME)
            return
        if hasattr(self, "navigation_rail"):
            available = self.navigation_rail.width() - 30
            if pixmap.width() / pixmap.devicePixelRatio() > available:
                pixmap = pixmap.scaledToWidth(round(available * pixmap.devicePixelRatio()), Qt.TransformationMode.SmoothTransformation)
            from .shell import refresh_navigation_icons
            refresh_navigation_icons(self)
        self.brand.setPixmap(pixmap)

    # ---------- 背景图：拖进来直接用 ----------

    def _remember_background(self, path: object) -> None:
        """把这张图记进「最近使用」。最新在前、去重、截断到上限。

        只记路径、不拷贝文件：用户换图只要改路径，不必先往程序目录里导入一份。
        """
        text = str(path or "").strip()
        if not text:
            return
        recent = [p for p in (self.config.get("background_recent") or []) if p != text]
        recent.insert(0, text)
        self.config["background_recent"] = recent[:RECENT_BACKGROUNDS_MAX]

    def _offer_background(self, path: Path, ignored: int = 0) -> None:
        """把拖进窗口的图片设为窗口背景。**先问一句**，不默默改配置。

        拖拽落点同时也是「导入生词表」的落点，同一个手势在两种文件上做两件完全
        不同的事。而「把我刚拖进来的照片写进配置文件」是用户没有要求过的副作用：
        他可能只是想拖个东西进来看一眼。问一句的成本，比让他事后翻设置找补低。

        `ignored` 是这次一起拖进来的**其它**图片数量（只取第一张）。不写出来就
        是静默丢弃——那正是这一轮要修掉的那类行为，只不过换了个地方。
        """
        extra = f"\n（另有 {ignored} 张图未处理，只取第一张）" if ignored > 0 else ""
        answer = QMessageBox.question(
            self,
            "设为窗口背景？",
            f"把这张图片设为窗口背景吗？\n\n{path.name}{extra}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.config["background_image"] = str(path)
        self._remember_background(path)
        save_config(self.config)
        loaded = self._apply_background()
        # 读不出来要如实说。只报「已设为背景」会让用户对着一动不动的窗口反复拖。
        self.statusBar().showMessage(
            f"已把 {path.name} 设为窗口背景"
            if loaded
            else f"没能把 {path.name} 读成图片，背景未变"
        )

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        """画窗口背景。

        顺序不能反：先让基类把 QSS 底色铺完（配了背景图时那条规则是 transparent，
        等于什么都不铺），再把自己的图片画上去。子控件在这之后才绘制，所以
        卡片、面板这些不透明控件仍然压在图片之上——也就是说，背景图出现在
        页边距与分割条这些留白处，不会跑到正文下面去干扰阅读。
        """
        super().paintEvent(event)
        if not self._background.has_image:
            return
        pixmap = self._background.pixmap_for(self.size(), self._bg_blur)
        if pixmap is None or pixmap.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        painter.drawPixmap(0, 0, pixmap)
        painter.end()

    # ---------- 窗口状态持久化 ----------

    @staticmethod
    def _settings() -> QSettings:
        """界面状态单独存一个 ini，与 config.json 分离。

        路径挂在 APP_DIR 下而非系统注册表，这样更换 ARCQUILL_HOME 或整个拷贝
        数据目录时，窗口尺寸与排序习惯会跟着一起走。
        """
        return QSettings(str(APP_DIR / "ui.ini"), QSettings.Format.IniFormat)

    def _restore_state(self) -> None:
        store = self._settings()
        geometry = store.value("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        state = store.value("window/state")
        if state is not None:
            self.restoreState(state)

        sizes = str(store.value("splitter/sizes", "") or "")
        parsed = [int(p) for p in sizes.split(",") if p.strip().isdigit()]
        if len(parsed) == 2 and all(p > 0 for p in parsed):
            self.splitter.setSizes(parsed)

        order = store.value("list/order", "recent")
        index = self.order.findData(str(order))
        if index >= 0:
            self.order.setCurrentIndex(index)

    def _save_state(self) -> None:
        store = self._settings()
        store.setValue("window/geometry", self.saveGeometry())
        store.setValue("window/state", self.saveState())
        store.setValue("splitter/sizes", ",".join(str(s) for s in (
            self.splitter.sizes() if self.splitter.widget(0).isVisible() and self.content.isVisible()
            else getattr(self, "_word_split_sizes", [300, 820])
        )))
        store.setValue("list/order", self.order.currentData())
        store.sync()

    # ---------- 界面搭建 ----------

    def _build_ui(self) -> None:
        # 当前页与复习页实例。复习页是按需挂上来的，切走即销毁
        # （见 `_show_page`），所以这里只留一个占位。
        self._page = PAGE_WORDS
        self._reading_view = False
        self._compact_list_mode = False
        self.review: ReviewDialog | None = None
        self._review_started = 0.0
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._build_top_bar(root)

        from .shell import build_shell
        build_shell(self, root)
        self.setCentralWidget(central)
        self._build_status_bar()
        self._build_toast()

    def _build_context_panel(self) -> QWidget:
        """语境输入区，默认收起。

        **为什么收在按钮后面而不是常驻**：查词是高频动作，而带语境查是偶尔才做
        的一次（读到读不懂的句子）。常驻一块输入框会把左栏压短一截，代价由
        每一次普通查词承担。

        **为什么不做字数截断**：边输边截会在粘贴超长文本时光标跳到开头，用户
        以为程序把内容弄丢了。这里放任输入，只在送进提示词时截到
        `prompts.CONTEXT_LIMIT`，并在上方小字里说清这件事。
        """
        from PySide6.QtWidgets import QPlainTextEdit

        self.context_panel = QWidget()
        layout = QVBoxLayout(self.context_panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        hint = QLabel(
            "贴一段英文，查词时按这段话解释词义；超出的部分不会带给接口。留空就是普通查词。"
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.context_edit = QPlainTextEdit()
        self.context_edit.setPlaceholderText(
            "例如：The charges against him were dropped after the witness withdrew."
        )
        self.context_edit.setFixedHeight(56)
        layout.addWidget(self.context_edit)

        self.context_panel.setVisible(False)
        return self.context_panel

    def _build_toast(self) -> None:
        """查词结果那条「已保存至生词表」。

        为什么是浮层而不是状态栏：状态栏那一行同时在说来源（「已从接口获取并
        保存」）与缺项（「但缺少同义语」），再塞一句「已保存」会互相盖掉。而
        「我查过的词去哪了」正是本产品最容易误解的一件事——查词即写库，界面上
        却没有「保存」这个动作，用户只能靠一句明确的回执确认它真的进去了。

        它**不是**模态框：查词是高频动作，每查一个词弹一个需要点「确定」的窗，
        读文章时每词多一次点击，等于把零摩擦的设计改回去。
        """
        self._toast = QLabel(self)
        self._toast.setObjectName("toast")
        self._toast.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._toast.hide()
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._toast.hide)

    def _show_toast(self, text: str) -> None:
        """在窗口下沿显示一句话，2.4 秒后自己消失。"""
        self._toast.setText(text)
        self._toast.adjustSize()
        self._place_toast()
        self._toast.show()
        self._toast.raise_()
        self._toast_timer.start(2400)

    def _place_toast(self) -> None:
        """贴着状态栏上沿居中。窗口缩放时也要重摆，否则它会飘在半空。"""
        bar = self.statusBar()
        bottom = bar.height() if bar is not None else 24
        x = max(12, (self.width() - self._toast.width()) // 2)
        y = max(12, self.height() - self._toast.height() - bottom - 12)
        self._toast.move(x, y)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        super().resizeEvent(event)
        if hasattr(self, "btn_reading_view"):
            self._update_workspace_layout()
        if getattr(self, "_toast", None) is not None and self._toast.isVisible():
            self._place_toast()

    def _build_top_bar(self, root: QVBoxLayout) -> None:
        """顶部一条：字标、版本徽章、输入框、主操作、常规与次要三档按钮。"""
        # 字标放在最左，是这块区域里唯一不随窗口宽度变化的东西：用户扫一眼就知道
        # 自己在哪个程序里，而后面的输入框与按钮该伸缩就伸缩。
        self.brand = QLabel()
        self.brand.setObjectName("brand")
        self.brand.setFixedHeight(_BRAND_HEIGHT)
        self.brand.setAlignment(
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        )
        self.brand.setToolTip(f"{APP_NAME} · 英语生词本")
        self._refresh_brand()

        # 版本徽章紧跟字标。位置从状态栏最右挪过来：它在状态栏里排在接入方式与
        # 条数之后，用户想确认「我这是哪一版」时视线要横扫过一整行；而版本号与
        # 品牌名本来就是同一件事。
        #
        # 它同时是更新日志的入口。回看「哪个版本加的功能」是版本号最自然的用途，
        # 挂在这里比藏在设置里少两次点击。
        self.btn_version = QPushButton(f"v{APP_VERSION}")
        self.btn_version.setObjectName("versionBadge")
        self.btn_version.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_version.setToolTip("查看更新日志")
        self.btn_version.clicked.connect(self._open_changelog)

        self.input = QLineEdit()
        self.input.setPlaceholderText("输入英语单词，回车查询并收藏")
        self.input.setMinimumHeight(33)
        self.input.setClearButtonEnabled(True)

        self.btn_query = QPushButton("查询")
        self.btn_query.setObjectName("primary")

        # 语境入口。默认收起：绝大多数查词不需要它，常驻一个 60px 高的输入框
        # 会把列表挤下去。勾上才展开（见 `_build_context_panel`）。
        self.btn_context = QPushButton("语境")
        self.btn_context.setObjectName("bare")
        self.btn_context.setCheckable(True)
        self.btn_context.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_context.setToolTip(
            "贴一段英文，查词时让接口按这段话解释词义（只有接口模式支持）"
        )

        self.btn_import = QPushButton("导入")
        self.btn_import.setToolTip(
            "从 txt / md / json 生词表批量收录（也可以直接把文件拖进窗口）"
        )

        self.btn_export = QPushButton("导出")
        self.btn_export.setToolTip(
            "导出为纯文本 / 单词表 / Markdown / PDF / 表格 / Anki / JSON"
            "（点一下会先让你选）"
        )
        self.btn_format_help = QPushButton("格式说明")
        self.btn_format_help.setToolTip("每种导出格式长什么样、适合用来做什么")
        self.btn_backup = QPushButton("备份")
        self.btn_backup.setToolTip("把整个生词本另存为一份数据库副本")
        self.btn_settings = QPushButton("设置")

        # 工具栏分三级，视线才有落点：主操作（查询，实心）→ 常规（导入 / 导出，
        # 描边）→ 次要（格式说明 / 备份 / 设置，无边框）。挂 `#bare` 是纯样式
        # 改动，不动控件结构——界面测试断言的是文案与链路，样式可以自由换。
        for button in (self.btn_format_help, self.btn_backup, self.btn_settings):
            button.setObjectName("bare")

        # The title strip stays quiet; query controls belong to the workspace.
        credit = QFrame()
        credit.setObjectName("appCredit")
        top = QHBoxLayout(credit)
        top.setContentsMargins(20, 2, 20, 2)
        top.setSpacing(10)
        title = QLabel(APP_NAME)
        title.setObjectName("creditName")
        top.addWidget(title)
        top.addWidget(self.btn_version)
        author = QLabel("made by whitede22")
        author.setObjectName("creditText")
        top.addWidget(author)
        top.addStretch(1)
        root.addWidget(credit)

        self.lookup_bar = QFrame()
        self.lookup_bar.setObjectName("lookupBar")
        query = QHBoxLayout(self.lookup_bar)
        query.setContentsMargins(28, 10, 28, 10)
        query.setSpacing(8)
        query.addWidget(self.input, 1)
        query.addWidget(self.btn_context)
        query.addWidget(self.btn_query)
        query.addWidget(self.btn_import)
        query.addWidget(self.btn_export)
        more = QToolButton()
        more.setText("更多")
        more.setObjectName("workspaceMore")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(more)
        for button in (self.btn_format_help, self.btn_backup):
            button.setParent(self)
            button.hide()
            menu.addAction(button.text(), button.click)
        more.setMenu(menu)
        query.addWidget(more)

    def _open_wordbooks(self) -> None:
        from .wordbook_dialog import WordbookDialog
        dialog = WordbookDialog(self._theme, self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected_word:
            self._focus_lookup()
            self._lookup_word(dialog.selected_word, context="")

    def _focus_filter(self) -> None:
        self.btn_page_words.click()
        self._compact_list_mode = self.width() < 1080
        self._update_workspace_layout()
        self.filter.setFocus()
        self.filter.selectAll()

    def _focus_lookup(self) -> None:
        self.btn_page_words.click()
        self.lookup_bar.show()
        self.input.setFocus()
        self.input.selectAll()

    def _toggle_reading_view(self) -> None:
        self._reading_view = not self._reading_view
        self._compact_list_mode = False
        self._update_workspace_layout()

    def _toggle_word_list(self) -> None:
        self._compact_list_mode = not self._compact_list_mode
        self._reading_view = False
        self._update_workspace_layout()

    def _update_workspace_layout(self) -> None:
        compact = self.width() < 1080
        words = self._page == PAGE_WORDS
        self.navigation_rail.setFixedWidth(170 if compact else 190)
        self._refresh_brand()
        show_list = words and not self._reading_view and (not compact or self._compact_list_mode)
        show_detail = not (words and compact and self._compact_list_mode)
        self.splitter.widget(0).setVisible(show_list)
        self.content.setVisible(show_detail)
        self.btn_list_toggle.setVisible(words and compact)
        self.btn_list_toggle.setText("返回词条" if self._compact_list_mode else "词条列表")
        self.btn_reading_view.setVisible(words and not compact)
        self.btn_reading_view.setText("返回词库" if self._reading_view else "阅读视图")
        self.lookup_bar.setVisible(words and not self._reading_view)
        self.context_panel.setVisible(words and not self._reading_view and self.btn_context.isChecked())

    def _build_splitter(self) -> QSplitter:
        """左栏与内容区分列，比例 3:5。"""
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(1)
        self.splitter.addWidget(self._build_left_panel())
        self.splitter.addWidget(self._build_content_stack())
        self.splitter.setSizes([300, 820])
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        return self.splitter

    def _build_content_stack(self) -> QWidget:
        """右侧内容区：详情、统计两页常驻，复习页按需挂上来。

        复习页不预先建：它的队列在构造时就从库里取到期词，常驻一个实例意味着
        用户第二次进来看到的是上一次的队列。改成每次进入时新建，代价是一次
        构造，换来的是「点进来看到的永远是当下到期的词」。
        """
        self.content = QStackedWidget()
        self.content.addWidget(self._build_detail_panel())
        self.stats = StatsPanel(self.repo, self._theme, self.config, self)
        self.content.addWidget(self.stats)
        return self.content

    def _build_left_panel(self) -> QWidget:
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left.setObjectName("wordListPane")
        left.setMinimumWidth(270)
        left_layout.setContentsMargins(16, 20, 16, 14)
        left_layout.setSpacing(8)
        # 列表与筛选整包进一个容器：切到复习或统计时要把它们一起藏起来，
        # 而分段留在原地。逐个 `setVisible` 得记住七个子控件，漏一个就会在
        # 复习页上留一条孤零零的筛选框。
        self._left_body = QWidget()
        body = QVBoxLayout(self._left_body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(8)
        body.addLayout(self._build_mode_row())
        body.addLayout(self._build_review_row())
        body.addLayout(self._build_filter_row())
        body.addLayout(self._build_state_row())
        body.addWidget(self._build_tag_row())
        body.addWidget(self._build_list(), 1)
        body.addWidget(self._build_count_label())
        left_layout.addWidget(self._left_body, 1)
        return left

    def _build_page_bar(self) -> QWidget:
        """左栏顶部的三页分段：生词本 / 复习 / 统计。

        与下面的 `#mode`（生词本 / 词组收藏）是两层：上层换页，下层换集合。
        两者都用 `setAutoExclusive`，而 Qt 的互斥范围是**同一个父控件**——
        所以这一组必须有自己的父容器，和 `#mode` 那组分开；放在同一个父里，
        点「复习」会把「词组收藏」的选中态一起清掉。
        """
        bar = QWidget()
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)

        self.btn_page_words = QPushButton("我的词库")
        self.btn_page_review = QPushButton("今日复习")
        self.btn_page_stats = QPushButton("统计")
        for button in (self.btn_page_words, self.btn_page_review, self.btn_page_stats):
            button.setObjectName("page")
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumHeight(44)
            layout.addWidget(button)

        self.btn_page_words.setToolTip("词条列表与详情")
        self.btn_page_review.setToolTip("到期的词逐条复习，评分推进记忆计划")
        self.btn_page_stats.setToolTip("生词规模、近七天新增与使用报告入口")
        self.btn_page_words.setChecked(True)

        self.btn_page_words.clicked.connect(lambda: self._show_page(PAGE_WORDS))
        self.btn_page_review.clicked.connect(lambda: self._show_page(PAGE_REVIEW))
        self.btn_page_stats.clicked.connect(lambda: self._show_page(PAGE_STATS))
        return bar

    def _build_mode_row(self) -> QHBoxLayout:
        """「生词本 / 词组收藏」切换。两个可勾选按钮，而不是 QTabBar。

        左栏很窄，标签页的页眉会白吃一行高度，而这里要表达的只是一个
        「在哪个集合里」。`setAutoExclusive` 保证永远恰好一个选中——互斥交给
        Qt，别在回调里手动一个个 setChecked（漏一处就会出现「两个都亮着」）。

        计数写进按钮文本：词组收藏是用户一条条攒出来的，他在生词本模式下也该
        看得见自己攒了多少；不写的话那一栏在他心里等于不存在。
        """
        self.btn_mode_words = QPushButton()
        self.btn_mode_phrases = QPushButton()
        for button in (self.btn_mode_words, self.btn_mode_phrases):
            button.setObjectName("mode")
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_mode_words.setToolTip("查词收下来的词条")
        self.btn_mode_phrases.setToolTip("从右侧「固定搭配」区收藏下来的词组")

        mode_row = QHBoxLayout()
        mode_row.setSpacing(2)
        mode_row.addWidget(self.btn_mode_words)
        mode_row.addWidget(self.btn_mode_phrases)
        mode_row.addStretch(1)
        return mode_row

    def _build_review_row(self) -> QHBoxLayout:
        """「待复习」与「重查全部」同处一行、左右分列。

        两者都是「拿当前这一栏的内容做一件事」，放在一起比塞进顶部工具栏
        更贴近它们的作用范围。
        """
        # 文本随时更新为到期条数（`_refresh_review_count`），点击打开复习会话。
        # 只在生词本模式下有意义——词组没有复习列，切过去就隐藏。
        self.btn_review = QPushButton("待复习 0")
        self.btn_review.setObjectName("review")
        self.btn_review.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_review.setToolTip(
            "开始复习到期词条：正面看词、翻面看义，再按「忘了 / 模糊 / 记住了」"
            "评分推进记忆计划"
        )
        self.btn_refresh_all = QPushButton("重查全部")
        self.btn_refresh_all.setObjectName("refresh")
        self.btn_refresh_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_refresh_all.setToolTip(
            "按当前接口把列表里的词条重新查一遍。已写的备注与标签保留，"
            "接口没答上来的词条保持原样。"
        )

        review_row = QHBoxLayout()
        review_row.setSpacing(6)
        review_row.addWidget(self.btn_review)
        review_row.addStretch(1)
        review_row.addWidget(self.btn_refresh_all)
        return review_row

    def _build_filter_row(self) -> QHBoxLayout:
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("搜索生词本（支持中文）")
        self.filter.setClearButtonEnabled(True)

        self.order = QComboBox()
        self.order.addItem("最近", "recent")
        self.order.addItem("最早", "oldest")
        self.order.addItem("字母", "alpha")
        # 96 而不是 86：86 时「最近」两个字与下拉箭头挤在一起。右侧再多留的
        # 那点空隙由样式表里的 QComboBox padding-right 提供。
        self.order.setFixedWidth(96)
        self.order.setToolTip("列表排序方式")

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        filter_row.addWidget(self.filter, 1)
        filter_row.addWidget(self.order)
        return filter_row

    def _build_state_row(self) -> QHBoxLayout:
        """学习状态与词性两个下拉，各占半行。

        **为什么是下拉而不是 chip**：与标签行同一条理由（左栏宽度固定，
        chip 排不下只能裁剪或横向滚动，而裁剪等于让某些选项无声消失）。
        两个条件都是有限的枚举，下拉是这里唯一不需要取舍的形态。

        词性下拉的选项**从库里现算**（`_refresh_pos_filter`），不写死
        adj./n./v. 那一套：库里有什么词性就列什么，用户看不到自己一条都
        筛不出来的选项。
        """
        self.state_filter = QComboBox()
        self.state_filter.setToolTip(
            "按学习进度筛选：到期待复习、还没复习过、或者已经记牢（间隔超过三周）"
        )
        for key in (STATE_ALL, STATE_DUE, STATE_NEW, STATE_MASTERED, STATE_ARCHIVED):
            self.state_filter.addItem(STATE_LABELS[key], key)
        self.state_filter.setMinimumWidth(96)

        self.pos_filter = QComboBox()
        self.pos_filter.setToolTip("按词性筛选；与搜索、标签、学习状态同时生效")
        self.pos_filter.addItem("全部词性", "")
        self.pos_filter.setMinimumWidth(86)

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.state_filter, 1)
        row.addWidget(self.pos_filter, 1)
        return row

    def _build_tag_row(self) -> QWidget:
        """标签筛选。做成一行的下拉而不是一排 chip。

        左栏宽度是固定的（拖一下分割条，详情区就跟着缩），chip 排不下时只能
        裁剪或横向滚动——裁剪等于让某些标签**无声消失**，而滚动条在一个 30px
        高的行里既难用又难发现。标签一多，下拉反而是唯一诚实的形态。

        没有标签时整行隐藏：一个永远只有「全部标签」一项的下拉是在占位。
        """
        self.tag_row = QWidget()
        tag_layout = QHBoxLayout(self.tag_row)
        tag_layout.setContentsMargins(0, 0, 0, 0)
        tag_layout.setSpacing(6)
        tag_label = QLabel("标签")
        tag_label.setObjectName("muted")
        tag_layout.addWidget(tag_label)
        self.tag_filter = QComboBox()
        self.tag_filter.addItem("全部标签", "")
        self.tag_filter.setToolTip("只看带某个标签的词条；与搜索框同时生效。")
        tag_layout.addWidget(self.tag_filter, 1)
        self.tag_row.setVisible(False)
        return self.tag_row

    def _build_list(self) -> QListWidget:
        self.list = QListWidget()
        self.list.setUniformItemSizes(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # 卡片之间的间隙交给列表的 spacing，而不是给卡片加外边距：外边距要作用在
        # 卡片上，就得再套一层容器，行高也不再等于卡片高度，uniformItemSizes 的
        # 一致性假设会被打破。
        self.list.setSpacing(6)
        return self.list

    def _build_count_label(self) -> QLabel:
        self.count_label = QLabel("共 0 条")
        # 自带一个对象名（而不是复用 #muted）：配了背景图时，它需要单独垫一层
        # 底——它不在面板里、也没有列表那样的轨道衬底，字是直接压在原图上的。
        # 复用 #muted 的话，垫底会把面板里每个次要标签也垫上一块白药丸。
        self.count_label.setObjectName("countLabel")
        return self.count_label

    def _build_detail_panel(self) -> QFrame:
        # 存一份引用：切页时要 `setCurrentWidget`，而它是堆栈里的一页，
        # 从内容区反查父控件既绕又容易拿到包装对象。
        self.detail_panel = QFrame()
        self.detail_panel.setObjectName("panel")
        panel_layout = QVBoxLayout(self.detail_panel)
        panel_layout.setContentsMargins(1, 1, 1, 1)
        self.detail = EntryDetail()
        self.detail.set_networked(self._is_networked())
        panel_layout.addWidget(self.detail)
        return self.detail_panel

    def _build_status_bar(self) -> None:
        """接入状态常驻右下角，撤销按钮也在这里。

        接入状态用 addPermanentWidget 而不是 showMessage：showMessage 会被每次
        查询结果覆盖，用户最需要看到它的时候恰好看不到。

        「撤销删除」**必须**在永久区：showMessage 的临时消息会把普通区
        （addWidget）的控件整个盖住，于是「已删除「X」」一出现，撤销按钮就跟着
        消失——它恰好只在那一刻有用。
        """
        self.btn_undo = QPushButton("撤销删除")
        self.btn_undo.setObjectName("statusButton")
        self.btn_undo.setToolTip("把刚刚删掉的那条放回去（词条含备注与标签，词组含简释与例句）")
        self.btn_undo.setVisible(False)
        self.statusBar().addPermanentWidget(self.btn_undo)

        # 「有新版本」只在真发现新版时才出现。做成状态栏上的一个可点按钮而不是
        # 弹窗：更新是「知道一下就行」的信息，不该打断用户正在做的事。
        #
        # 用 `#statusButton` 而不是带 `<a>` 的 QLabel：QLabel 的链接颜色只能靠
        # 富文本内联写，而那正是「界面代码里不许出现字面颜色」这条约定要防的东西
        # （内联色在深色主题下必然有一处失效）。这个 objectName 的样式表是透明的。
        self.update_label = QPushButton()
        self.update_label.setObjectName("statusButton")
        self.update_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.update_label.setVisible(False)
        self.update_label.clicked.connect(self._open_update_page)
        self._update_info = None
        self.statusBar().addPermanentWidget(self.update_label)

        self.mode_label = QLabel()
        self.mode_label.setObjectName("muted")
        self.statusBar().addPermanentWidget(self.mode_label)
        self._refresh_mode_label()

    def _is_networked(self) -> bool:
        """当前接入方式是否会联网。

        只有接口模式会。离线与示例模式都不出网，而 `build_provider` 也只在
        接口模式下挂兜底——两者用的是同一个判据，不能各判一套。
        """
        return self.config.get("provider") == "openai-compat"

    def _refresh_mode_label(self) -> None:
        self.mode_label.setText(provider_status(self.config, load_api_key(KEY_PATH)))
        self.mode_label.setToolTip(
            "当前查词来源。切换或配置请点击右上角「设置」。"
        )

    def _wire_signals(self) -> None:
        self.input.returnPressed.connect(self._do_lookup)
        self.btn_query.clicked.connect(self._do_lookup)
        self.btn_import.clicked.connect(self._do_import)
        self.btn_export.clicked.connect(self._do_export)
        self.btn_format_help.clicked.connect(self._show_format_help)
        self.btn_backup.clicked.connect(self._do_backup)
        self.btn_settings.clicked.connect(self._open_settings)

        self.list.currentItemChanged.connect(self._on_item_changed)
        self.list.itemClicked.connect(self._select_compact_detail)
        self.list.verticalScrollBar().valueChanged.connect(self._on_list_scrolled)
        self.btn_context.toggled.connect(self._on_context_toggled)
        self.state_filter.currentIndexChanged.connect(self._on_state_filter_changed)
        self.pos_filter.currentIndexChanged.connect(self._on_pos_filter_changed)
        self.detail.speakRequested.connect(self._speak)
        # 点同义语 chip 是「再查一下这个词」，不带语境：用户点的是词本身，
        # 不是「把刚才那段话套到这个词上」。
        self.detail.synonymClicked.connect(
            lambda w: self._lookup_word(w, context="")
        )
        self.detail.refreshRequested.connect(self._refresh_word)
        self.detail.restoreRequested.connect(self._restore_entry)
        self.detail.deleteRequested.connect(self._request_delete)
        self.detail.noteChanged.connect(self._on_note_changed)
        self.detail.tagsChanged.connect(self._on_tags_changed)
        self.detail.collocationCollected.connect(self._on_collocation_collected)
        self.detail.phraseDeleteRequested.connect(self._request_phrase_delete)
        self.btn_undo.clicked.connect(self._undo_delete)
        self.tag_filter.currentIndexChanged.connect(self._on_tag_filter_changed)
        self.btn_mode_words.clicked.connect(lambda _=False: self._switch_mode(MODE_WORDS))
        self.btn_mode_phrases.clicked.connect(
            lambda _=False: self._switch_mode(MODE_PHRASES)
        )
        # 「待复习」不再是弹窗，而是切到复习页：同一个入口，两种深度。
        self.btn_review.clicked.connect(lambda: self._show_page(PAGE_REVIEW))
        self.btn_refresh_all.clicked.connect(self._do_refresh_all)

        # 输入即搜，但需要防抖，避免每个字符都打一次数据库
        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(280)
        self._filter_timer.timeout.connect(self._reload_list)
        self.filter.textChanged.connect(lambda _: self._filter_timer.start())
        self.order.currentIndexChanged.connect(self._on_order_changed)

        # 备注自动保存：停顿 600ms 后落库，避免逐字写盘
        self._note_timer = QTimer(self)
        self._note_timer.setSingleShot(True)
        self._note_timer.setInterval(600)
        self._note_timer.timeout.connect(self._flush_edits)

        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_filter)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=self._focus_lookup)
        QShortcut(QKeySequence("Ctrl+I"), self, activated=self._do_import)
        QShortcut(QKeySequence("Escape"), self, activated=self.input.clear)

    # ---------- 列表 ----------

    def _switch_mode(self, mode: str) -> None:
        """切换左栏在看哪个集合（生词本 / 词组收藏）。

        切之前必须把压在内存里的备注与标签落库：切走之后详情区会被整份重建
        （`show_entry` / `show_phrase` 都会 `_reset()`），那两个待写值若还挂在
        防抖定时器上，就再也没有机会写回去了——用户会看到自己刚敲的字消失，
        而落库侧一声不响。
        """
        if mode == self._mode:
            return
        self._flush_edits()
        self._mode = mode
        # 换了集合等于换了整套数据：当前高亮的卡片与「详情区显示的是哪一条」
        # 都不再属于这一屏。留着它们，下一次选中就会拿旧 id 去比对而跳过渲染。
        self._selected_card = None
        self._displayed_id = None
        if mode == MODE_PHRASES:
            self.detail.show_phrase(None)
        else:
            self.detail.show_entry(None)
        self._reload_list()

    def _sync_mode_buttons(self) -> None:
        """把「现在在哪个集合」与两个集合的条数反映到切换按钮上。

        条数每次重载都重算，不做增量维护：它会因为**好几条互不相干的路径**
        变化（查词、批量查词、导入、删除、撤销、收藏词组），增量维护等于在
        每一处都补一段同步逻辑——漏掉任何一处都只是「数字不对」，不报错，
        而且很久都不会有人发现。
        """
        self.btn_mode_words.setText(f"生词本 {self.repo.count()}")
        self.btn_mode_phrases.setText(f"词组收藏 {self.repo.count_phrases()}")
        words = self._mode == MODE_WORDS
        self.btn_mode_words.setChecked(words)
        self.btn_mode_phrases.setChecked(not words)
        # 重查只对词条有意义：词组没有提示词版本列，也就没有「过时」这个概念
        # （见 `DictionaryService.lookup_phrase` 的说明）。切到词组模式就藏起来，
        # 别留一个点了没反应的按钮。
        self.btn_refresh_all.setVisible(words)
        self.filter.setPlaceholderText(
            "搜索生词本（支持中文）" if words else "搜索词组收藏"
        )
        # 输入框的语义随集合变：同一个框在两个模式下查的是两种东西。占位文字
        # 必须跟着改，否则用户在词组模式里输入 `take off`，看到提示还写着
        # 「输入英语单词」，会以为是程序把词组拆错了。
        self.input.setPlaceholderText(
            "输入英语单词，回车查询并收藏"
            if words
            else "输入英语词组，回车查询并收藏，如 take off"
        )

    def _refresh_review_count(self) -> None:
        """把「待复习」按钮更新为到期条数，并按当前集合显隐。

        复习只对词条有意义——词组没有复习列，切过去就隐藏；生词本模式下显示
        `待复习 N`。条数每次重载都重算，不做增量维护：它会因查词、导入、删除、
        撤销、评分等多条路径变化，增量维护漏一处就只是「数字不对」，不报错。
        """
        if self._mode == MODE_PHRASES:
            self.btn_review.setVisible(False)
            return
        self.btn_review.setVisible(True)
        self.btn_review.setText(f"待复习 {self.repo.due_count(review.now_timestamp())}")

    def _show_page(self, page: str) -> None:
        """切到某一页。顶部分段与「待复习」按钮都走这里。

        顺序有讲究：先结算上一页的复习成绩，再切控件。反过来的话，切到统计页
        时 `_teardown_review` 触发的那次列表重载会落在已经隐藏的左栏上，
        多刷一遍而已，但「复习中间那几个词算不算进统计」会因此取决于点击顺序。
        """
        if self._page == PAGE_WORDS and page != PAGE_WORDS and self.splitter.widget(0).isVisible():
            self._word_split_sizes = self.splitter.sizes()
        if page != PAGE_REVIEW:
            self._teardown_review()
        self._page = page
        # 筛选与列表只在生词本页有意义。把它们留在复习页上，用户会以为筛选
        # 还能用，而它筛的是一栏看不见的东西。
        self._left_body.setVisible(page == PAGE_WORDS)
        self.splitter.widget(0).setVisible(page == PAGE_WORDS)
        self.lookup_bar.setVisible(page == PAGE_WORDS)
        self.btn_add_word.setVisible(page == PAGE_WORDS)
        self._reading_view = False
        self._compact_list_mode = False
        self._update_workspace_layout()
        self.context_panel.setVisible(page == PAGE_WORDS and self.btn_context.isChecked())
        self.page_title.setText({PAGE_WORDS: "我的词库", PAGE_REVIEW: "今日复习", PAGE_STATS: "学习统计"}[page])
        self.page_subtitle.setText({PAGE_WORDS: "Keep the words you find", PAGE_REVIEW: "给记忆一点时间，也给自己一点耐心", PAGE_STATS: "看见一点一滴的积累"}[page])
        {PAGE_WORDS: self.btn_page_words, PAGE_REVIEW: self.btn_page_review, PAGE_STATS: self.btn_page_stats}[page].setChecked(True)
        # 复习与统计是整页内容，左栏留下分段就够。收窄之后内容区拿回宽度，
        # 而分段仍然在原地，一眼就知道怎么回去。
        if page == PAGE_WORDS:
            self.splitter.setSizes(getattr(self, "_word_split_sizes", [300, 820]))
        if page == PAGE_REVIEW:
            self._open_review()
            return
        if page == PAGE_STATS:
            self.stats.refresh()
            self.content.setCurrentWidget(self.stats)
            return
        self.content.setCurrentWidget(self.detail_panel)

    def _open_review(self) -> None:
        """进入复习页，按**当下**到期的词排一轮队。

        先把手上的备注 / 标签落库：复习页会重建列表与详情，待写的编辑若还挂在
        防抖定时器上，就再也没有机会写回去了。

        每次进来都新建实例而不是复用一个：队列是构造时从库里取的，复用会让
        第二次进来看到上一次的队列——用户在别处查了几个词，回头复习却排不上。

        **已经在复习页时不能再建一个。** 顶部分段是互斥按钮组，点已经选中的那颗
        照样会发 `clicked`，而 `_show_page` 只在「目标页不是复习页」时才拆。少了
        这一句，连点两下就多出一个会话：新实例盖在上面，旧实例还挂在内容区里，
        那一轮的成绩永远等不到结算。判据用 `self.review` 而不是 `self._page`，
        因为页面名在拆之前就已经改了，它不能说明「现在有没有活着的会话」。
        """
        if self.review is not None:
            self.content.setCurrentWidget(self.review)
            return
        self._flush_edits()
        self._review_started = time.monotonic()
        dialog = ReviewDialog(
            self.repo, self._theme, parent=self.content, embedded=True
        )
        # 「返回生词本」走与顶部分段相同的一条路：点按钮而不是直接改控件，
        # 这样分段上的选中态由 Qt 的互斥组自己纠正，不必再同步一遍。
        dialog.leaveRequested.connect(self.btn_page_words.click)
        self.review = dialog
        self.content.addWidget(dialog)
        self.content.setCurrentWidget(dialog)

    def _teardown_review(self) -> None:
        """结算并销毁复习页。没有实例时什么都不做。"""
        dialog = self.review
        if dialog is None:
            return
        self.review = None
        self._finish_review(dialog, getattr(self, "_review_started", time.monotonic()))
        self.content.removeWidget(dialog)
        dialog.deleteLater()

    def _finish_review(self, dialog: ReviewDialog, started: float) -> None:
        """把这一轮的成绩记进统计，并刷新受影响的界面。

        时长含「进来但一个都没评」的整段停留时间，所以只有真评过才记：记了
        没评的那次，会把「平均一轮复习多久」拉得毫无意义。

        `graded` 是 property 不是方法。这里早先写成了 `dialog.graded()`，
        于是每完成一次复习都在槽函数里抛 TypeError：统计不记、角标不刷、
        引导那一步不推进，而 PySide6 只会把 traceback 打到 stderr，界面上
        一切正常，所以它一直没被发现。
        """
        graded = dialog.graded
        if graded:
            analytics.record_event(
                "review_completed",
                {
                    "count": int(graded),
                    "duration_ms": int(max(0.0, time.monotonic() - started) * 1000),
                    # 三档分布 + 归档数。没有分布就只能知道「评了几条」，
                    # 调不了 SM-2 的间隔与难度系数——全评「记住了」和半数
                    # 「忘了」的会话在原来的记录里长得一模一样。
                    **dialog.ratings(),
                    "archived": int(dialog.archived),
                },
            )
        # 会话里评过分，到期集合变了，按钮上的数字要跟着刷新。
        self._refresh_review_count()
        # 复习里可能把词判成了「太简单」，它们已经从生词本移走：列表、状态
        # 计数、标签与词性下拉都要跟着变，否则用户离开复习页还能在列表里看到
        # 刚刚移走的那个词。
        self._refresh_state_filter()
        self._reload_list()
        self._practice_after_review(graded)

    def _current_entries(self, *, unlimited: bool = False) -> list[Entry]:
        """当前这一屏该显示的**全部**词条（不做渲染截断）。

        列表与导出共用这一份数据源，保证「所见即所导」。`unlimited` 参数留着
        只为兼容导出侧的调用点：列表改成按需加载之后，这里本来就不设上限
        ——旧版本用一个硬上限保护渲染性能，代价是「第 1001 条之后永远看不见」。

        四个筛选条件是**与**的关系：搜索框、标签、学习状态、词性。它们各自单独
        占满列表的场景很好想，但真正会发生的是「我要在这个标签里找那个词」——
        若后一个条件把前一个顶掉，用户会以为前一个被清空了。
        """
        query = self.filter.text().strip()
        if self._mode == MODE_PHRASES:
            # 词组走同一条「所见即所导」的路：这里返回的也是 `Entry`（由
            # `Phrase.to_entry()` 适配），因此列表卡片、导出、格式说明样例
            # 一个分支都不用再写。**排序与筛选也从这里分派**，不另开一条。
            #
            # 学习状态与词性对词组不适用：phrases 表没有 review_* 列，词组
            # 也没有词性这回事。那两个条件在这里刻意不参与。
            return [
                item.to_entry()
                for item in self.repo.search_phrases(
                    query, order=self.order.currentData(), limit=None
                )
            ]
        return self.repo.query_entries(
            order=str(self.order.currentData() or "recent"),
            state=self._state_filter,
            pos=self._pos_filter,
            tag=self._tag_filter,
            keyword=query,
            now=review.now_timestamp(),
        )

    @staticmethod
    def _list_text(entry: Entry) -> str:
        """列表项的**文本表示**。

        界面上看到的是卡片（`EntryCard`），项自身的文字被卡片整个盖住——但它不是
        废物：无障碍接口、`item` 的默认提示、以及测试都靠它读「这一行是什么」。
        丢掉它，卡片就只剩像素，任何不经过渲染的检查手段都只能去猜。
        """
        gloss = (entry.definition_zh or entry.definition_en or "").replace("\n", " ")
        # 左栏宽度有限，中文按双宽计算，截断到 15 字以免横向溢出
        if len(gloss) > 15:
            gloss = gloss[:15] + "…"
        return f"{entry.lemma}  ·  {gloss}" if gloss else entry.lemma

    def _reload_list(self, select_id: int | None = None) -> None:
        """重算「这一屏该有哪些词条」，并画出第一页。

        **查询与渲染分开**：`_current_entries` 给出完整结果（可能是几万条），
        而这里只把前 `LIST_PAGE` 条变成控件。滚动到底时 `_on_list_scrolled`
        接着画下一段，所以列表不再有上限。
        """
        self._visible_entries = self._current_entries()
        phrases_mode = self._mode == MODE_PHRASES

        self.list.blockSignals(True)
        self.list.clear()
        # clear() 已把旧卡片一并销毁，这里必须把引用放掉：持着已删除的卡片去
        # set_selected 会抛 RuntimeError，而「删掉一条 → 重载列表」正好必经此处。
        self._selected_card = None
        self.list.blockSignals(False)
        self._rendered = 0
        self._append_rows(LIST_PAGE)
        # 第一页填不满可视区时滚动条的最大值还是 0，滚动事件永远不会来，
        # 剩下的词就再也画不出来。这里补到「出现滚动条」或「没有更多」为止。
        self._fill_viewport()
        self._update_count_label()

        # 切换按钮上的条数要跟着这次重载走（这一次的数据才是刚查出来的）
        self._sync_mode_buttons()
        # 「待复习」条数同理：查词、导入、删除、撤销、评分都会改它，每次重载重算。
        self._refresh_review_count()

        # 标签与两个筛选下拉只对词条有意义——词组没有标签、没有词性、没有
        # 复习状态。切到词组模式时必须把它们藏掉，否则那一行会永远显示
        # 「全部标签」，一个只有一项的下拉就是在占位。
        if phrases_mode:
            self.tag_row.setVisible(False)
            self.state_filter.setVisible(False)
            self.pos_filter.setVisible(False)
        else:
            # 下拉放在最后重建：它们会读库（tag_counts / pos_counts / 状态计数），
            # 而上面那些步骤才是「这一屏该显示什么」的判据来源。顺序反过来的话，
            # 删掉最后一条带某标签的词条时，下拉里那个标签会先消失、列表随后才
            # 重排，中间那一瞬的界面自相矛盾（下拉显示「全部标签」而列表还是空的）。
            self.state_filter.setVisible(True)
            self.pos_filter.setVisible(True)
            self._refresh_state_filter()
            self._refresh_pos_filter()
            self._refresh_tag_filter()

        if select_id is not None:
            self._select_row(select_id)

    def _append_rows(self, count: int) -> int:
        """把接下来 `count` 条变控件，返回这次实际新增的行数。

        `_loading_more` 是重入闸：`addItem` 会挪动滚动条，滚动条变化又会触发
        `_on_list_scrolled`——不挡的话一次滑动能连锁补好几页，表现是「一碰滚轮
        就卡一下」。
        """
        if self._loading_more:
            return 0
        start = self._rendered
        end = min(start + max(0, int(count)), len(self._visible_entries))
        if end <= start:
            return 0
        phrases_mode = self._mode == MODE_PHRASES

        self._loading_more = True
        self.list.blockSignals(True)
        try:
            for entry in self._visible_entries[start:end]:
                item = QListWidgetItem(self._list_text(entry))
                item.setData(_USER_ROLE, entry.id)
                item.setToolTip(entry.definition_zh or entry.definition_en)
                # 行高与卡片同高：卡片由 setItemWidget 铺满项矩形，行高给错就会被压扁
                item.setSizeHint(QSize(0, EntryCard.HEIGHT))
                self.list.addItem(item)
                card = EntryCard(entry)
                # 卡片长什么样是共用的，**但删除落到哪张表必须分派**：词条与词组
                # 是两张各自从 1 发号的表，拿词组的 id 去删词条会安静地删掉别人。
                if phrases_mode:
                    card.deleteRequested.connect(self._request_phrase_delete)
                else:
                    card.deleteRequested.connect(self._request_delete)
                self.list.setItemWidget(item, card)
        finally:
            self.list.blockSignals(False)
            self._loading_more = False
        self._rendered = end
        return end - start

    def _fill_viewport(self) -> None:
        """首屏填不满时继续补页，直到出现滚动条或者没有更多。

        上限 20 页（`LIST_PAGE × 20`）是防呆：窗口被拉到极高、或者每行特别矮时，
        理论上可以一直补下去。真要一屏装下四千条，那也不是补能解决的问题。
        """
        for _ in range(20):
            if self._rendered >= len(self._visible_entries):
                return
            if self.list.verticalScrollBar().maximum() > 0:
                return
            if not self._append_rows(LIST_PAGE):
                return

    def _on_list_scrolled(self, value: int) -> None:
        """滚到离底部 `LIST_PREFETCH` 像素以内时补下一页。"""
        if self._loading_more or self._rendered >= len(self._visible_entries):
            return
        bar = self.list.verticalScrollBar()
        if bar.maximum() - value > LIST_PREFETCH:
            return
        if self._append_rows(LIST_PAGE):
            self._update_count_label()

    def _update_count_label(self) -> None:
        """计数标签：说清「匹配多少 / 总共多少 / 已经画了多少」。

        「已显示 N 条」只在**没画完**时出现。画完了还挂一句「已显示 3200 条」
        会让用户以为还有更多没显示——而那正是旧版本那句「已显示 1000 条 ·
        请用搜索缩小范围」给人的错觉。
        """
        phrases_mode = self._mode == MODE_PHRASES
        total = self.repo.count_phrases() if phrases_mode else self.repo.count()
        shown = len(self._visible_entries)
        filtered = bool(
            self.filter.text().strip()
            or (not phrases_mode and (self._tag_filter or self._state_filter or self._pos_filter))
        )
        text = f"匹配 {shown} 条 · 共 {total} 条" if filtered else f"共 {total} 条"
        if self._rendered < shown:
            text += f" · 已显示 {self._rendered} 条"
        self.count_label.setText(text)

    def _select_row(self, entry_id: int) -> None:
        """选中某一行。它可能还没被画出来（在第 N 页之后），那就先补到它。"""
        for _ in range(200):
            for i in range(self.list.count()):
                if self.list.item(i).data(_USER_ROLE) == entry_id:
                    self.list.setCurrentRow(i)
                    return
            if self._rendered >= len(self._visible_entries):
                return
            if not self._append_rows(LIST_PAGE):
                return

    def _refresh_state_filter(self) -> None:
        """在学习状态下拉里补上条数。

        与标签下拉同款：每次重载都重算，不做增量维护。条数会在查词、导入、删除、
        撤销、评分之后变化，增量维护要在每一处补一句，漏一处只是「数字不对」。

        重建的是**文案**不是选项：四个状态是固定枚举，永远都在。选中项保持不变
        ——「到期待复习」筛出来是 0 条时把它自己重置成「全部」，用户会以为筛选
        被他点掉了。
        """
        counts = self.repo.state_counts(review.now_timestamp())
        self.state_filter.blockSignals(True)
        for key in (STATE_ALL, STATE_DUE, STATE_NEW, STATE_MASTERED, STATE_ARCHIVED):
            index = self.state_filter.findData(key)
            if index < 0:
                continue
            count = counts.get(key, 0)
            label = STATE_LABELS[key]
            self.state_filter.setItemText(index, f"{label} {count}" if count else label)
        self.state_filter.blockSignals(False)

    def _refresh_pos_filter(self) -> None:
        """按库里的词性重建下拉，规则与 `_refresh_tag_filter` 相同。

        词性来自 `split_pos`（唯一一份解析），所以「adj., n.」这样的多词性
        词条会同时出现在两个选项里——这是对的：按 adj 筛应当能筛到它。
        """
        counts = self.repo.pos_counts()
        self.pos_filter.blockSignals(True)
        self.pos_filter.clear()
        self.pos_filter.addItem("全部词性", "")
        for key, count in counts:
            self.pos_filter.addItem(f"{pos_label(key)} {count}", key)
        index = self.pos_filter.findData(self._pos_filter)
        # 正在筛的词性没了（最后一条带它的词条被删了或改了词性）：筛选必须跟着
        # 撤销，否则列表永远空着而下拉显示「全部词性」。
        if index < 0:
            self._pos_filter = ""
            index = 0
        self.pos_filter.setCurrentIndex(index)
        self.pos_filter.blockSignals(False)
        self.pos_filter.setVisible(bool(counts))

    def _on_state_filter_changed(self, _index: int) -> None:
        self._flush_edits()
        self._state_filter = str(self.state_filter.currentData() or "")
        self._reload_list()

    def _on_pos_filter_changed(self, _index: int) -> None:
        self._flush_edits()
        self._pos_filter = str(self.pos_filter.currentData() or "")
        self._reload_list()

    def _refresh_tag_filter(self) -> None:
        """按库里的标签重建筛选下拉。

        每次都整份重建，不做增量维护：标签会因为**三条互不相干的路径**变化
        （详情区编辑标签、导入带回标签、删除词条），增量维护等于在这三处各写
        一份同步逻辑——漏掉任何一处都只是「下拉里少一个标签」，不报错，而且
        很久都不会被发现。标签的数量是用户自己打出来的，量级很小，重建很便宜。

        重建期间必须挡住信号：`setCurrentIndex` 会触发筛选变化，而那会再走一次
        `_reload_list` —— 于是「重建下拉」变成「重建中又重建一遍」，最外那一次
        用的是已经过期的标签清单。
        """
        counts = self.repo.tag_counts()
        self.tag_filter.blockSignals(True)
        self.tag_filter.clear()
        self.tag_filter.addItem("全部标签", "")
        for tag, count in counts:
            self.tag_filter.addItem(f"{tag}（{count}）", tag)
        index = self.tag_filter.findData(self._tag_filter)
        # 正在筛的那个标签没了（最后一条带它的词条被删了或改了标签）时，
        # 筛选必须跟着撤销。留着它，列表会永远空着而下拉显示「全部标签」——
        # 用户看到的是一份「明明是全部却什么都没有」的列表。
        if index < 0:
            self._tag_filter = ""
            index = 0
        self.tag_filter.setCurrentIndex(index)
        self.tag_filter.blockSignals(False)
        self.tag_row.setVisible(bool(counts))

    def _on_tag_filter_changed(self, _index: int) -> None:
        self._flush_edits()
        self._tag_filter = str(self.tag_filter.currentData() or "")
        self._reload_list()

    def _on_item_changed(self, current: QListWidgetItem | None, _previous=None) -> None:
        # 切换词条前先落盘未保存的备注，否则会丢
        self._flush_edits()
        # 高亮必须在下面那两处 return **之前**处理。两处 return 都不渲染新词条
        # （一处是无选中，一处是「已经在显示了」），但它们仍然是一次真实的选中
        # 变化：把高亮放在后面，点卡片时背景与边框就不会动，看起来像点不动。
        self._apply_card_selection(current)
        if current is None:
            return
        self._select_compact_detail()
        entry_id = int(current.data(_USER_ROLE))
        # 已经显示的就是这一条：直接返回，不要从库里重读一遍再渲染。
        #
        # 这不是省一次查询的优化，而是修一个会让功能失效的覆盖问题：
        # `_present_entry()` 先渲染刚查到的词条，紧接着 `_reload_list(select_id=…)`
        # 会程序化选中该项并触发本回调；从 `repo.get_by_id()` 读回来的对象是
        # 由 `Entry.from_row` 构造的，**不含任何运行时字段**，于是
        # 「接口请求失败，以下内容来自本机离线词库」这句提示会被立刻抹掉，
        # 而它正是兜底功能存在的意义。
        if entry_id == self._displayed_id:
            return
        if self._mode == MODE_PHRASES:
            # 词组详情走另一条渲染路径（`show_phrase`），**绝不复用 `show_entry`**：
            # 那条路径会建出备注与标签两个输入框，而它们发信号时带的是词条的 id
            # ——词组的 id 落进去会指到另一张表里的同号词条。详见 `show_phrase`。
            phrase = self.repo.get_phrase_by_id(entry_id)
            self._displayed_id = None if phrase is None else entry_id
            self.detail.show_phrase(phrase)
            return
        entry = self.repo.get_by_id(entry_id)
        # 点击列表打开的词条不经过 DictionaryService 的缓存装饰，需在此补上
        # 「提示词版本是否落后」的标记，否则同一个词条搜索打开会提示、点击打开不提示。
        self._displayed_id = None if entry is None else entry_id
        self._show_entry(self.service.mark_stale(entry))

    def _select_compact_detail(self, _item=None) -> None:
        if self.width() < 1080 and self._page == PAGE_WORDS:
            self._compact_list_mode = False
            self._update_workspace_layout()

    def _show_entry(self, entry: Entry | None) -> None:
        """把词条渲染到详情区（**唯一入口**，两个调用点共用）。

        「已收藏的含本词的词组」由这里查好传进去，而不是让详情面板自己去访问
        仓储：那样渲染器就有了第二个数据来源，任何一次写库都可能只更新了其中
        一个，而界面上完全看不出来。
        """
        collected = [] if entry is None else self.repo.phrases_containing(entry.lemma)
        self.detail.show_entry(entry, collected)

    def _apply_card_selection(self, current: QListWidgetItem | None) -> None:
        """把「当前选中项」反映到卡片外观上。

        列表项自身的选中底色在这派不上用场——卡片把项矩形整个盖住了，看不见。
        所以选中态由卡片自己画，这里只负责告诉它该不该亮。
        """
        if self._selected_card is not None:
            self._selected_card.set_selected(False)
        card = self.list.itemWidget(current) if current is not None else None
        if isinstance(card, EntryCard):
            card.set_selected(True)
            self._selected_card = card
        else:
            self._selected_card = None

    def _on_order_changed(self, _index: int) -> None:
        self._flush_edits()
        self._reload_list()

    # ---------- 备注与标签（自动保存） ----------

    def _on_note_changed(self, entry_id: int, text: str) -> None:
        self._pending_note = (entry_id, text)
        self._note_timer.start()

    def _on_tags_changed(self, entry_id: int, text: str) -> None:
        self._pending_tags = (entry_id, text)
        self._note_timer.start()

    def _flush_edits(self) -> bool:
        """把压在内存里的备注与标签落库。全部写成功返回 True。

        两条待写值各自**重新从库里读一次**再写，而不是复用同一份 entry 对象：
        `repo.upsert()` 写的是整行，若两次写入共用一份旧副本，后写的那次会把
        先写的改动覆盖回去——两条都报「已保存」，其中一条静默消失。重新读一次
        的代价是一次 SELECT，而它换来的是「谁先写谁后写都不丢」。

        落库的形态也要在这里统一（`join_tags`）：界面输入允许逗号与空格混用，
        而库里存的必须是单空格分隔，否则按标签筛选只能退化成子串匹配。

        **写失败时不能先把待写值清掉。** 原先的顺序是「清空待写 → 逐条写库」，
        磁盘满或锁超时时 `repo.upsert` 一抛，这次编辑在内存里也没了：输入框还
        显示着刚写的字，库里没有，用户以为已经保存。现在改成先写、成功的那条
        才销账，失败的那条放回待写位，等下一次防抖或下一次切换词条再试。
        """
        if self._session_dead:
            # 连接已经关了（恢复失败后的状态）。再试一次只会把 sqlite 的
            # `Cannot operate on a closed database` 糊到用户脸上；而且这次失败
            # 会让 closeEvent 弹出「还有内容没保存」——那句话说反了，此刻根本
            # 没有能保存的地方。返回 True 让关闭流程安静走完。
            return True
        jobs: list[tuple[int, str, str]] = []
        if self._pending_note is not None:
            entry_id, text = self._pending_note
            jobs.append((entry_id, "notes", text))
        if self._pending_tags is not None:
            entry_id, text = self._pending_tags
            jobs.append((entry_id, "tags", text))
        self._pending_note = None
        self._pending_tags = None

        ok = True
        for entry_id, field, value in jobs:
            label = "备注" if field == "notes" else "标签"
            try:
                entry = self.repo.get_by_id(entry_id)
                if entry is None:
                    continue  # 写回之前那条已被删掉：没什么可保存的
                if field == "tags":
                    value = join_tags(value)
                # 「值没变就不写」：落库会顺带重建 FTS 行，而这条路径由输入防抖
                # 触发，用户在备注里每停 600ms 就写一次库是没必要的。
                if getattr(entry, field) == value:
                    continue
                setattr(entry, field, value)
                self.repo.upsert(entry)
            except Exception as exc:  # noqa: BLE001 - 写库失败必须让用户看见
                ok = False
                # 只记字段名与异常类型：备注正文不进日志（见 core/log.py）。
                log_exception(
                    get_logger("ui.edit"), f"{label}写入失败 field={field}", exc
                )
                self._restore_pending(field, entry_id, value)
                self.statusBar().showMessage(
                    f"{label}没能保存，稍后会再试一次（日志里有记录）"
                )
                continue
            self.statusBar().showMessage(f"{label}已保存 · {entry.lemma}")
        return ok

    def _restore_pending(self, field: str, entry_id: int, value: str) -> None:
        """把没写成功的那条放回待写位。

        若用户在等待期间又输入了新的内容（`_pending_*` 已非空），**不覆盖**：
        新输入比旧输入更接近用户想要的最终状态，而旧的那份已经被这次失败证明
        写不进去，留着它只会在下一次 flush 时把新内容压掉。
        """
        if field == "notes" and self._pending_note is None:
            self._pending_note = (entry_id, value)
        elif field == "tags" and self._pending_tags is None:
            self._pending_tags = (entry_id, value)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        updating = getattr(self, "_update_dialog", None)
        if updating is not None and updating.busy and not self._should_hide_to_tray():
            updating.cancelled.set()
            self.statusBar().showMessage("正在结束更新任务，请稍后再退出")
            event.ignore()
            return
        flushed = self._flush_edits()
        self._save_state()
        # 有托盘时，「关窗口」只是收起来。这一步必须排在下面那些取消动作**之前**：
        # 收进托盘之后导入、重查都还在跑，把它们取消掉属于另一个 bug。
        if self._should_hide_to_tray():
            event.ignore()
            self.hide()
            self._hint_hidden_to_tray()
            return
        # 真的退出，而刚才那次 flush 没写成：这一走内存里那份就没了，得先问一句。
        # 收进托盘的分支不问——进程还活着，待写值还在，下次 flush 会再试。
        if not flushed:
            answer = QMessageBox.question(
                self,
                "还有内容没保存",
                "刚才的备注或标签没能写进数据库。现在退出，这次编辑会丢失。\n\n"
                "仍然退出吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        # 真的退出：先撤托盘与热键。热键是系统级独占资源，进程走了却没撤，
        # 下一次启动会注册失败，而用户看到的只是「热键突然不好使了」。
        self._teardown_tray()
        # 导入 / 重查正跑到一半被关窗口：进度框是 `self` 的 WindowModal 子窗口，
        # 父窗口关掉之后它可能留在屏幕上——而到那时已经没有任何东西能把它的状态
        # 收回来，用户看到的就是一个「关不掉的 100%」。先取消，再把框撤掉。
        #
        # 这里不走 `_dismiss_progress`：那个函数会跑一次 processEvents，而在
        # closeEvent 里再进一次事件循环，等于在关闭过程中触发重绘与回调。
        self._import_cancelled = True
        self._refresh_cancelled = True
        for attr in ("_import_progress", "_refresh_progress"):
            progress = getattr(self, attr, None)
            setattr(self, attr, None)
            if progress is not None:
                progress.setCancelButton(None)
                progress.hide()
                progress.close()
        super().closeEvent(event)

    # ---------- 查询 ----------

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.btn_query.setEnabled(not busy)
        self.input.setEnabled(not busy)
        self.btn_query.setText("查询中…" if busy else "查询")
        if busy and message:
            self.statusBar().showMessage(message)

    def _do_lookup(self) -> None:
        """输入框回车：一个词就查一个词，一串词就批量收录；词组模式下查词组。

        **模式决定语义**，不靠猜。生词本模式下这是「用户实际的使用姿势」：
        读文章时攒一串生词一次粘进来。此前这里把整串当作一个词去查——粘 10
        个词得到 1 条 lemma 是「hello world warm …」的记录，既不报错也不提示，
        用户以为 10 个词都收进去了。

        「一串」的判据不是「有没有空格」，而是**整串在本地有没有**：`ice cream`
        与 `New York` 都是带空格的单个词条，盲拆会把它们拆成四个词。所以先拿
        整串查一次本地缓存（只在本地找，不发网络请求），命中就当词组。

        词组模式下**整行当作一条词组**：`take off` 不该被拆成 take 与 off 收进
        生词本——那是写错集合，而且两条词条看着都正常，用户很难发现。
        """
        text = self.input.text().strip()
        if not text:
            return
        if self._session_dead:
            self.statusBar().showMessage("数据库连接已关闭，请重启程序后再查词")
            return
        if self._import_progress is not None or self._refresh_progress is not None:
            # 批量查词与文件导入共用同一条队列与 id 快照，同时在飞会互相抢；
            # 批量重查虽自成一套，但它也在同一张表上连续写，混进来同样会把
            # 进度与报告搅乱。
            QMessageBox.information(self, "查询", "上一批还在处理，请稍等片刻。")
            return
        if self._mode == MODE_PHRASES:
            self._lookup_phrase(text)
            return
        words = split_words(text)
        if len(words) <= 1:
            self._lookup_word(text)
            return
        if self.service.cached(text) is not None:
            # 整串本身就是一个收过的词条（词组），照词组查——「ice cream」不该
            # 因为中间有空格就被拆成两个词。
            self._lookup_word(text)
            return
        self.input.clear()
        self._start_batch_lookup(words)

    def _start_batch_lookup(self, words: list[str]) -> None:
        """把一串词交给导入链路批量收录。

        **复用导入而不是另写一条批量**：分批、进度、取消、失败清单、「新增 /
        已存在」统计那一整套已经在那里了，重写一遍只会得到一份行为略有出入的
        副本（而两份的差异恰恰会在最不常走的那条路上）。唯一的区别是入口——
        没有文件，也不需要核对：这些词是用户刚刚亲手打进来的。
        """
        parsed = ParseResult(
            words=[ParsedWord(word=word, line=index) for index, word in enumerate(words, 1)],
            total_lines=1,
            source_format="输入框",
        )
        self._import_origin = "批量查词"
        self._start_import(parsed)

    def _worker_service(self) -> tuple[DictionaryService, Repository]:
        """为后台线程准备一套自带连接的服务。

        主线程这条连接有线程归属（见 `db.connect`）。把 `self.service` 直接
        丢给 worker，等于让两个线程在同一条连接上提交事务；CPython 不报错，
        事务却会互相踩。所以 worker 拿到的服务必须用 `Repository.clone()` 另开
        一条连接。

        Provider 跟着服务一起共享：它是无状态的 HTTP 客户端配置，每次请求自建
        `httpx.Client`，没有可被两个线程同时写的东西。库连接才是那个不能共享的。
        """
        repo = self.repo.clone()
        return DictionaryService(repo, self.service.provider), repo

    def _worker_lookup(self, word: str, context: str = ""):
        """后台线程里的查词。连接用完必须关，否则每查一次开一条。"""
        service, repo = self._worker_service()
        try:
            return service.lookup(word, context=context)
        finally:
            repo.close()

    def _worker_lookup_phrase(self, text: str):
        service, repo = self._worker_service()
        try:
            return service.lookup_phrase(text)
        finally:
            repo.close()

    def _worker_refresh(self, word: str, accept_fallback: bool = True):
        service, repo = self._worker_service()
        try:
            return service.refresh(word, accept_fallback=accept_fallback)
        finally:
            repo.close()

    def _worker_import(self, batch, known, is_cancelled):
        service, repo = self._worker_service()
        try:
            return run_import(
                service, repo, batch, known=known, is_cancelled=is_cancelled
            )
        finally:
            repo.close()

    def _lookup_word(self, word: str, context: str | None = None) -> None:
        """查一个词。`context` 为 None 时取语境框里的内容。

        显式传空串与不传是两件事：从同义语 chip 点进来的查词不该顺着语境框
        走——用户点的是「再查一下这个词」，不是「按刚才那段话再解释一次」。
        所以调用方想不带语境就必须明说 `context=""`。
        """
        # 查询会切换当前词条，压在内存里的备注先落盘，否则会丢
        self._flush_edits()
        snippet = self._current_context() if context is None else context
        self._lookup_context = snippet
        self._begin_timing("lookup")
        seq = self._next_seq()
        self._set_busy(
            True,
            f"正在按语境查询「{word}」…" if snippet else f"正在查询「{word}」…",
        )
        submit(
            self._worker_lookup,
            word,
            snippet,
            on_success=lambda result, s=seq: self._on_lookup_ok(result, s),
            on_error=lambda message, kind, s=seq: self._on_error(message, kind, s),
            on_finished=lambda s=seq: self._finish_content(s),
        )

    def _current_context(self) -> str:
        """语境框里现在这段话。收起、隐藏、为空时都返回空串。"""
        panel = getattr(self, "context_panel", None)
        if panel is None or not panel.isVisible():
            return ""
        return self.context_edit.toPlainText().strip()

    def _on_context_toggled(self, checked: bool) -> None:
        self.context_panel.setVisible(bool(checked))
        if checked:
            self.context_edit.setFocus()

    def _sync_context_available(self) -> None:
        """按当前来源决定语境入口在不在。

        离线词库与示例模式给不出「这段话里指什么」，入口就直接不出现——让用户
        贴一段话、然后拿到一条与那段话无关的释义，比没有这个入口更糟。

        切回接口后要重新显示，所以这里不缓存判断结果，每次调用现问 provider。
        """
        ok = self.service.supports_context()
        self.btn_context.setVisible(ok)
        if not ok:
            self.btn_context.setChecked(False)
            self.context_panel.setVisible(False)
            self.context_edit.clear()

    def _speak(self, word: str) -> None:
        """朗读一个词。失败时说明一句，不弹窗。

        系统没有语音包这件事在启动时已经探测过（喇叭按钮根本不会出现），
        走到这里的失败只可能是朗读本身出错——一次朗读失败不值得打断查词。
        """
        if not speech_speaker().say(word):
            self.statusBar().showMessage("系统语音这次没能朗读，可以稍后再点一次", 4000)

    def _phrase_blocked_reason(self) -> str:
        """当前来源给不出词组时返回一句说明，否则返回空串。

        判据看**真实生效的 provider**，不看 `config["provider"]`——接口模式下
        没配密钥时 `build_provider()` 会静默退回离线词库，而 config 里仍写着
        "openai-compat"。按 config 判的话，用户会在「接口模式」下点查询词组、
        然后拿到一句「离线词库未收录」，完全对不上自己看到的那行状态。
        """
        name = str(getattr(self.service.provider, "name", "") or "")
        if supports_phrases(name):
            return ""
        return (
            "本机离线词库只收单词，不含词组，没有可以查询的来源。\n\n"
            "先到右上角「设置」接上接口，词组才有内容可查。"
        )

    def _lookup_phrase(self, text: str) -> None:
        """查一条词组：结果落进词组收藏，**不进生词本**。

        与 `_lookup_word` 分开而不是复用：两者的产物进不同的表，回调里要刷新的
        也是不同的集合（词组列表 vs 词条列表），合并只会得到一个到处判断
        「这次是哪种」的函数。
        """
        reason = self._phrase_blocked_reason()
        if reason:
            QMessageBox.information(self, "查询词组", reason)
            return
        self._flush_edits()
        self._begin_timing("phrase")
        seq = self._next_seq()
        self._set_busy(True, f"正在查询词组「{text}」…")
        submit(
            self._worker_lookup_phrase,
            text,
            on_success=lambda result, s=seq: self._on_phrase_ok(result, s),
            on_error=lambda message, kind, s=seq: self._on_error(message, kind, s),
            on_finished=lambda s=seq: self._finish_content(s),
        )

    def _on_phrase_ok(self, result, seq: int) -> None:
        if not self._is_current(seq):
            return
        phrase, created = result
        self._present_phrase(phrase, created)

    def _present_phrase(self, phrase: Phrase, created: bool) -> None:
        """把查到的词组呈现到界面。

        顺序与 `_present_entry` 同一套理由：先切集合（切过去会清空
        `_displayed_id` 并重载一次列表），再声明「详情区显示的是哪一条」，
        最后带 select_id 重载。反过来的话，重载触发的选中回调会拿这个 id 去
        比对，发现「已在显示」而跳过——它跳过的是**整份重渲染**，而此刻详情区
        里还是切换模式时那个空占位。
        """
        self.input.clear()
        if self._mode != MODE_PHRASES:
            self._switch_mode(MODE_PHRASES)
        self._displayed_id = phrase.id
        self.detail.show_phrase(phrase)
        self._reload_list(select_id=phrase.id)
        if created:
            self.statusBar().showMessage(f"{phrase.phrase} — 已收藏到词组收藏")
        else:
            self.statusBar().showMessage(
                f"{phrase.phrase} — 已在词组收藏里，内容以先前那条为准"
            )

    def _refresh_word(self, word: str) -> None:
        if self._refresh_progress is not None:
            # 批量正在跑：同一条词条被两条路径同时写，最终留下谁的内容取决于
            # 谁后到，而界面上完全看不出差别。等这一轮结束再单独重查。
            self.statusBar().showMessage("正在批量重查，请等这一轮结束再单独重查")
            return
        # 重新查询会用接口内容整条覆盖，压在内存里的备注必须先落盘，
        # 否则回填时库里根本没有值可保留
        self._flush_edits()
        seq = self._next_seq()
        # 只改操作名，不走 `_begin_timing`：那条路会设下计时起点，收尾时就会被
        # 记成一次「查词」。重查与查词在报告里是两件事，混成一件事会让耗时
        # 平均值同时混进两种完全不同的等待。
        self._op_name = "refresh"
        self._set_busy(True, f"正在重新查询「{word}」…")
        # 注意：refresh() 返回的是单个 Entry，不是 (entry, cached) 元组，
        # 因此必须走专用回调。两者契约不同，接错会抛 TypeError，
        # 界面表现为「重新查询必失败」（尽管库里其实已经更新成功）。
        submit(
            self._worker_refresh,
            word,
            on_success=lambda entry, s=seq: self._on_refresh_ok(entry, s),
            on_error=lambda message, kind, s=seq: self._on_error(message, kind, s),
            on_finished=lambda s=seq: self._finish_content(s),
        )

    # ---------- 请求时序 ----------
    # 异步请求的返回顺序不保证与发起顺序一致：先发的慢请求可能后到。
    # 没有这道闸门时，旧结果会把界面「抢」回上一个词条——而输入框已经清空，
    # 用户根本察觉不到自己看的是别的词。因此每次内容请求都领一个序号，
    # 只有序号仍是最新的结果才允许上屏（成功 / 失败 / 收尾一律适用）。

    def _next_seq(self) -> int:
        self._content_seq += 1
        return self._content_seq

    def _is_current(self, seq: int) -> bool:
        return seq == self._content_seq

    def _finish_content(self, seq: int) -> None:
        if self._is_current(seq):
            self._set_busy(False)
            self._record_lookup()
        # 否则说明还有更新的请求在飞，忙碌态由它负责解除

    def _begin_timing(self, op: str) -> None:
        """记下这次操作的起点与名字。

        只留耗时与成败：统计不关心用户查的是哪个词，那是他最私人的东西之一。
        """
        self._lookup_started = time.monotonic()
        self._lookup_failed = False
        self._op_name = op
        # 请求还没出发，先记下这一趟会走哪条路。失败时拿不到词条，只能靠
        # 这个预判；成功时再用词条本身的来源覆盖。
        self._lookup_kind = self._current_provider_kind()
        self._lookup_cached = False

    def _current_provider_kind(self) -> str:
        """这一趟会走接口还是离线词库。

        取**真实生效**的 provider，不读 `config["provider"]`：接口模式下没配
        密钥时，`build_provider()` 会静默退回离线，而配置里仍写着 openai-compat。
        按配置判的话，报告里会把一批离线查词记成接口查词，两条耗时就再也分不开。
        """
        name = str(getattr(self.service.provider, "name", "") or "")
        return "offline" if name == "offline" else "online"

    @staticmethod
    def _kind_of_entry(entry) -> str:
        """按词条定来源：接口、离线、还是接口失败后的兜底。

        兜底必须看 `fallback_reason`，不能看 `source`——兜底词条的 source 也是
        `offline`，与用户主动选离线完全同值。
        """
        if (getattr(entry, "fallback_reason", "") or "").strip():
            return "fallback"
        return "offline" if str(getattr(entry, "source", "")) == "offline" else "online"

    def _record_lookup(self) -> None:
        """收尾时补一条查词事件。

        没有起点就不记：批量重查走的是 `service.refresh`，它不经过
        `_begin_timing`，而「重查」和「查词」在报告里是两件事。
        """
        started = self._lookup_started
        if not started:
            return
        self._lookup_started = 0.0
        duration = int(max(0.0, time.monotonic() - started) * 1000)
        analytics.record_event(
            "dictionary_lookup",
            {
                "duration_ms": duration,
                "success": not self._lookup_failed,
                "provider_kind": self._lookup_kind,
                "cached": self._lookup_cached,
            },
        )

    def _on_lookup_ok(self, result, seq: int) -> None:
        if not self._is_current(seq):
            return
        entry, cached = result
        # 拿到的词条才是这次请求真实的结果，覆盖出发时那个预判。
        self._lookup_cached = bool(cached)
        self._lookup_kind = self._kind_of_entry(entry)
        # 没走缓存说明这次真的写了库。来源区分手输与剪贴板，用来判断热键有没有人用。
        # 词是什么不进统计——报告里只需要「新增了几个」。
        if not cached:
            analytics.record_event(
                "word_added", {"source_type": self._pending_source}
            )
        self._pending_source = "manual"
        self._present_entry(
            entry,
            self._origin_of(entry, cached),
            saved=not cached,
            context_used=bool(self._lookup_context),
        )
        # 首启引导的第一步：用户真的查到了一个词。放在呈现之后而不是发起请求时，
        # 因为失败的那一次不该把引导推进到「去看详情」——详情里什么都没有。
        self._practice_after_lookup()

    @staticmethod
    def _origin_of(entry, cached: bool) -> str:
        """把「这条内容是怎么来的」说成一句人话。

        不能只按「是否命中缓存」二分：非缓存的来源至少有三种——接口、离线
        词库（用户主动选）、以及接口失败后的离线兜底。把后两种一律说成
        「已从接口获取并保存」，等于在常驻可见的状态栏上把离线内容冒充成接口
        结果——正是兜底功能专门要避免的那件事，而且状态栏比详情区更难不看见。

        **判「是不是兜底」只能看 `fallback_reason`，不能看 `source`**：
        兜底词条的 source 也是 `"offline"`，与「用户主动选离线模式」完全同值。
        （同样的混同在详情区的缺项提示里也犯过——那里错用了 source 分支，
        于是接口模式下拿到兜底内容的用户被指引去「切到接口模式」。）
        """
        if cached:
            return "来自本地缓存"
        reason = (getattr(entry, "fallback_reason", "") or "").strip()
        if reason:
            # 兜底必须把「接口这次失败了」一并说出来。只报来源（离线词库）
            # 会让用户以为一切正常，直到某天发现内容一直是旧的。
            label = provider_label(entry.source) or "离线词库"
            return f"接口请求失败，已回落到{label}并保存"
        return f"已从{provider_label(entry.source) or '接口'}获取并保存"

    def _on_refresh_ok(self, entry, seq: int) -> None:
        """refresh() 只返回 Entry，与 lookup() 的元组契约不同，故单独处理。"""
        if not self._is_current(seq):
            return
        self._present_entry(entry, "已重新查询并更新")

    def _present_entry(
        self,
        entry,
        origin: str,
        *,
        saved: bool | None = None,
        context_used: bool = False,
    ) -> None:
        """把查到的词条呈现到界面（两个入口共用，避免呈现逻辑各自漂移）。

        `saved` 回答「这一次有没有真的写进库」：True 是新写入，False 是命中缓存
        或重查（库里的那条本来就在）。None 表示这个入口不弹回执。判据由调用方
        给，不在这里猜——只有它知道 `lookup()` 返回的 `cached` 是真是假。

        `context_used` 只影响状态栏那一句：用户贴了上下文却拿到一条没有语境
        解释的结果时必须说出来，否则他会以为模型读过那段话、只是没什么可说的。
        """
        self.input.clear()
        # 查词的结果属于生词本。若用户此刻正在看词组收藏，先切回去：否则会出现
        # 「右侧显示刚查到的词、左栏列的全是词组」这种自相矛盾的一屏，而下面那句
        # `_reload_list(select_id=…)` 在词组集合里根本找不到这个词条的 id——
        # 它不会报错，只是什么都不选中。
        if self._mode != MODE_WORDS:
            self._switch_mode(MODE_WORDS)
        # 先声明「详情区显示的是哪一条」，再重载列表。顺序不能反：
        # 重载会用 select_id 程序化选中该项并触发 _on_item_changed，那里靠
        # 这个 id 判断「已显示、不必重读渲染」——晚一步就会把刚渲染好的
        # 运行时字段（兜底失败原因）用库里的副本覆盖掉。
        self._displayed_id = entry.id
        self._show_entry(entry)
        self._reload_list(select_id=entry.id)
        # 缺项必须按**来源能力**过滤，与详情区用同一个判据。离线词库结构上
        # 不含同义语，若在这里照喊，每查一个离线词，状态栏都会挂一句
        # 「缺少同义语」——状态栏是常驻的，恒定提示等于没有提示，
        # 真正的缺项（接口这次少给了一条）反而被淹没。
        missing = entry.missing_parts(provided_fields(entry.source))
        if missing:
            self.statusBar().showMessage(
                f"{entry.lemma} — {origin}，但缺少{'、'.join(missing)}"
            )
        elif context_used and not (entry.contextual_meaning or "").strip():
            self.statusBar().showMessage(
                f"{entry.lemma} — {origin}，这次没有给出语境解释"
            )
        else:
            self.statusBar().showMessage(f"{entry.lemma} — {origin}")

        # 「收进去了」的回执。查词即写库是这个产品的语义，而界面上没有「保存」
        # 这个动作，用户只能凭这一句确认。命中缓存时也照实说：说「已保存」会
        # 让他以为又存了一条，说「已在」才是他此刻该知道的事。
        if saved is True:
            self._show_toast("已保存至生词表")
        elif saved is False:
            self._show_toast("已在生词表中")

    def _on_error(self, message: str, kind: str, seq: int) -> None:
        # 已被更新的请求取代时静默丢弃：用户已经在等新结果，
        # 为一次过期的失败弹窗只会造成困惑
        if not self._is_current(seq):
            return
        # 统计记两样：失败类别与操作名。异常文本不进统计——里面常带绝对路径、
        # 用户输入的词、甚至接口返回的片段。类别在后台线程里算好传过来，因为
        # 到这一层只剩一句话，判不出是超时、限流还是返回格式不对。
        self._lookup_failed = True
        analytics.record_event(
            "app_error", {"error_code": kind, "op": self._op_name}
        )
        # 鉴权失败要给出可执行的下一步。原来只有一句「请检查密钥是否正确」，
        # 而用户此刻看到的是「查询失败」加一段技术说明——他知道坏了，但不知道
        # 去哪改。这一类失败**不再兜底**（见 providers/fallback.py），所以这条
        # 提示是他唯一的指引，必须把入口与验证方式一起写出来。
        if kind == "auth":
            message = (
                f"{message}\n\n"
                "到右上角「设置」核对密钥与接口地址，填完用旁边的「测试连接」验一次；"
                "通过之后再查词。"
            )
            self.statusBar().showMessage("查询失败 — 密钥未通过验证")
        else:
            self.statusBar().showMessage("查询失败")
        QMessageBox.warning(self, "查询失败", message)

    # ---------- 批量重查 ----------
    # 详情区那条「重新查询」解决的是「这一条结果不理想」；接上接口之后真正要
    # 处理的是另一件事：整本生词本是离线词库攒下来的，现在全都要换成接口内容。
    # 逐个点的问题不是慢，而是**点了也没法知道查到哪儿了、还剩多少**。

    def _refresh_blocked_reason(self) -> str:
        """当前来源不足以支撑「重查」时返回一句说明，否则返回空串。

        判据必须看**真实生效的 provider**，不能看 `config["provider"]`：接口模式下
        没配密钥时，`build_provider()` 会静默退回离线词库，而 config 里仍然写着
        "openai-compat"。按 config 判的话，一键重查会一路跑完，逐条把接口内容
        换成离线内容——那是**降级覆盖**，而且不可撤销。
        """
        name = str(getattr(self.service.provider, "name", "") or "")
        if name == "offline":
            return (
                "当前用的是本机离线词库，没有可以重新获取的来源。\n\n"
                "先到右上角「设置」接上接口，词条才有更完整的内容可拿。"
            )
        if name == "mock":
            return (
                "当前是离线示例模式，只有几个演示词条，重查也拿不到真实内容。\n\n"
                "先到右上角「设置」接上接口。"
            )
        return ""

    def _do_refresh_all(self) -> None:
        if self._import_progress is not None or self._refresh_progress is not None:
            QMessageBox.information(self, "重新查询", "上一批还在处理，请稍等片刻。")
            return
        if self._mode != MODE_WORDS:
            # 按钮在词组模式下是隐藏的，正常点不到；这条挡的是程序化路径
            # （测试、快捷键、将来的右键菜单），以及隐藏之前已经排进队列的那一次。
            QMessageBox.information(
                self,
                "重新查询",
                "词组没有「过时」这回事（词组表没有提示词版本列），"
                "暂不支持批量重查。\n\n"
                "想换某条词组的释义：先在词组收藏里把它移出，"
                "再在词组模式下重新输入——已收藏的同名词组不会被覆盖。",
            )
            return
        blocked = self._refresh_blocked_reason()
        if blocked:
            QMessageBox.information(self, "重新查询", blocked)
            return
        # 批量重查会用接口内容整条覆盖内容字段。压在防抖里还没落库的备注与
        # 标签必须先写进去，否则回填时库里没有值可保留，那就是静默丢失。
        self._flush_edits()
        rows = self._refresh_candidates()
        if not rows:
            QMessageBox.information(self, "重新查询", "当前列表里没有可重查的词条。")
            return

        outdated = [row for row in rows if row[2]]
        dialog = RefreshDialog(
            total=len(rows),
            outdated=len(outdated),
            scope=self._refresh_scope(),
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        chosen = outdated if dialog.only_outdated else rows
        if not chosen:
            return
        self._start_refresh([(entry_id, lemma) for entry_id, lemma, _ in chosen])

    def _refresh_candidates(self) -> list[tuple[int, str, bool]]:
        """当前列表的 (id, 词形, 是否需要更新)。

        范围与列表完全一致：`_current_entries()` 同时管着搜索、标签筛选与排序，
        重查跟着它走，所以「看到的」就是「会被重查的」。

        上限必须放开（`unlimited=True`）：`LIST_LIMIT` 是**渲染**上限，不是重查
        范围的上限。沿用它会静默漏掉第 1001 条以后的词条，而进度条按漏掉之后的
        总数走完，看上去还「完成」了——少查的部分没有任何痕迹。
        """
        rows: list[tuple[int, str, bool]] = []
        for entry in self._current_entries(unlimited=True):
            if not entry.id:
                continue
            # 「需要更新」= 内容来自本机离线词库（含接口失败后的兜底），或由旧版
            # 提示词生成。这两种都能靠接口重查变好；已经是接口内容的则大概率
            # 只会拿到同一份结果，白白消耗额度。
            outdated = (entry.source or "") == "offline" or self.service.is_stale(entry)
            rows.append((entry.id, entry.lemma, outdated))
        return rows

    def _refresh_scope(self) -> str:
        """一句话说清这次会动到哪一批，用在对话框那句「重新查询…」里。"""
        query = self.filter.text().strip()
        if self._tag_filter and query:
            return f"标签「{self._tag_filter}」里搜索「{query}」命中的词条"
        if self._tag_filter:
            return f"带标签「{self._tag_filter}」的词条"
        if query:
            return f"搜索「{query}」命中的词条"
        return "生词本里的全部词条"

    def _start_refresh(self, rows: list[tuple[int, str]]) -> None:
        self._refresh_queue = list(rows)
        self._refresh_total = len(rows)
        self._refresh_done = 0
        self._refresh_updated = []
        self._refresh_kept = []
        self._refresh_cancelled = False

        progress = QProgressDialog(
            "正在重新查询…", "取消", 0, self._refresh_total, self
        )
        progress.setWindowTitle("重新查询")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        # 与导入不同，这里第一条就要一次接口往返（秒级起步），进度框必须立刻
        # 出现：让它等 500ms 才冒出来，用户先看到的是「按钮点了没反应」。
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.canceled.connect(self._cancel_refresh)
        progress.setValue(0)
        self._refresh_progress = progress
        self._next_refresh()

    def _cancel_refresh(self) -> None:
        # 只置标志：正在飞的那一条回来后会看到它，不再发下一条。从这里直接拆
        # 队列，等于和正在执行的回调抢着收尾。
        self._refresh_cancelled = True
        progress = self._refresh_progress
        if progress is not None:
            # 与导入同理：不立刻反馈的话，用户点完取消看到的是「原样不动」。
            progress.setLabelText("正在停止，等这一条结束…")
            progress.setCancelButton(None)

    def _next_refresh(self) -> None:
        """发一条、等它回来、再发下一条。

        刻意串行，不并发：接口一般按请求数计费，也有频率限制；一次撒出去几十个
        并发请求，换来的是「快一点」和一堆 429，以及一个没法按顺序解释的失败清单。
        """
        if self._refresh_cancelled or not self._refresh_queue:
            self._finish_refresh()
            return
        _entry_id, lemma = self._refresh_queue.pop(0)
        progress = self._refresh_progress
        if progress is not None:
            progress.setLabelText(
                f"正在重新查询「{lemma}」…"
                f"（{self._refresh_done + 1}/{self._refresh_total}）"
            )
        # `accept_fallback=False`：接口这次没答上来的词条抛错而不是拿兜底内容，
        # 于是它保持原样。批量跑几十条时没人盯得住每一条，这个判定必须由程序做。
        submit(
            self._worker_refresh,
            lemma,
            accept_fallback=False,
            on_success=self._on_refresh_one_ok,
            on_error=lambda message, kind, word=lemma: self._on_refresh_one_kept(
                message, word
            ),
        )

    def _on_refresh_one_ok(self, entry) -> None:
        # refresh 返回单个 Entry（与 lookup 的元组契约不同，接错会抛 TypeError）
        self._refresh_updated.append(entry.id)
        self._advance_refresh()

    def _on_refresh_one_kept(self, message: str, word: str) -> None:
        """这一条没换掉：内容、备注、标签全都还在库里，只是这一轮没更新。"""
        self._refresh_kept.append((word, message))
        self._advance_refresh()

    def _advance_refresh(self) -> None:
        self._refresh_done += 1
        progress = self._refresh_progress
        if progress is not None:
            progress.setValue(min(self._refresh_done, self._refresh_total))
        self._next_refresh()

    def _finish_refresh(self) -> None:
        progress, self._refresh_progress = self._refresh_progress, None
        if progress is not None:
            _dismiss_progress(progress)

        updated = set(self._refresh_updated)
        keep = self._displayed_id
        self._reload_list(select_id=keep)
        # 详情区那条若正好被重查过，必须重读一遍再渲染：`_reload_list(select_id=…)`
        # 会程序化选中它，而 `_on_item_changed` 看到 id 没变就直接返回——少了这一步，
        # 屏幕上留着的还是重查前的旧内容，看上去像重查没生效。
        if keep is not None and keep in updated:
            fresh = self.repo.get_by_id(keep)
            if fresh is not None:
                self._displayed_id = keep
                self._show_entry(self.service.mark_stale(fresh))
        self._report_refresh()

    def _report_refresh(self) -> None:
        if not self.isVisible():
            # 与 `_report_import` 同理：关窗口途中不该再弹结果框。
            return
        total = self._refresh_total
        done = self._refresh_done
        ok = len(self._refresh_updated)
        kept = self._refresh_kept
        stopped = self._refresh_cancelled

        bits = [f"更新 {ok} 条"]
        if kept:
            bits.append(f"保持原样 {len(kept)} 条")
        if stopped:
            bits.append(f"未处理 {total - done} 条")
        self.statusBar().showMessage(
            f"重新查询{'已停止' if stopped else '完成'} · " + " · ".join(bits)
        )

        # 一切顺利就不弹窗打断：结果已经在列表与状态栏里。用户要的是「一键」，
        # 不是「一键之后再点一次确定」。
        if not (stopped or kept):
            return

        lines: list[str] = []
        if stopped:
            lines.append(f"已停止，还有 {total - done} 条没处理。已经更新的不会撤销。")
            lines.append("")
        lines.append(f"更新 {ok} 条 · 保持原样 {len(kept)} 条")
        if kept:
            lines.append("")
            lines.append("保持原样（接口这次没返回可用内容）：")
            for word, why in kept[:8]:
                lines.append(f"　{word} — {_brief(why)}")
            extra = len(kept) - 8
            if extra > 0:
                saved = self._save_refresh_kept_list(kept)
                lines.append(f"　……另有 {extra} 条")
                if saved is not None:
                    lines.append(f"\n完整清单已写入：\n{saved}")

        QMessageBox.information(self, "重新查询结果", "\n".join(lines))

    @classmethod
    def _save_refresh_kept_list(cls, kept: list[tuple[str, str]]) -> Path | None:
        """把「这一轮没更新」的词条连同原因写下来。

        只说「有 5 条没更新」等于把问题丢回去：既不知道是哪几个，也没法拿这份
        清单到别处补查。
        """
        return cls._save_report(
            "refresh_kept",
            f"# 重新查询时接口未返回可用内容的词条（共 {len(kept)} 条）",
            [f"{word}\t{why}" for word, why in kept],
        )

    # ---------- 词条操作 ----------

    def _restore_entry(self, entry_id: int) -> None:
        """把归档的词放回生词本。推迟一拍再动手，理由同 `_request_delete`：
        重建列表会销毁此刻正压在处理栈上的那个按钮。"""
        QTimer.singleShot(0, lambda: self._do_restore(entry_id))

    def _do_restore(self, entry_id: int) -> None:
        entry = self.repo.get_by_id(entry_id)
        if entry is None:
            return
        # 先落库压在输入框里的备注：它一旦写进去，这条词就已经被 upsert
        # 写活了（见 `Repository._update_row`），不必再走 unarchive。
        self._flush_edits()
        entry = self.repo.get_by_id(entry_id)
        if entry is None:
            return
        if entry.archived_at and not self.repo.unarchive(entry_id, datetime.now()):
            return
        self.statusBar().showMessage(f"「{entry.lemma}」已放回生词本", 4000)
        # 当前筛「已归档」时，放回去的词会立刻从这一屏消失。切回全部状态更贴合
        # 意图：用户刚说「这个词我还要」，下一步通常就是在生词本里看它。
        if self._state_filter == STATE_ARCHIVED:
            self.state_filter.setCurrentIndex(self.state_filter.findData(STATE_ALL))
        else:
            self._reload_list(select_id=entry_id)

    def _request_delete(self, entry_id: int) -> None:
        """删除请求的统一入口：推迟到本轮事件处理结束，再真正执行。

        删除会重建整个列表（`_reload_list()` → `clear()`），而此刻发出 `clicked`
        的按钮正压在自己的处理栈上——立刻把它连同所在卡片一起销毁，属于 Qt 明确
        不保证的行为（按钮 emit 之后还要访问自身成员）。确认框又会开一个嵌套
        事件循环，让风险更大。`singleShot(0)` 等按钮的处理栈退干净再动手。

        详情区的删除按钮走同一条路，虽然它目前的容器是 `deleteLater()` 销毁、
        当场不炸：那条安全性依赖**另一个类的实现细节**，哪天 `_reset()` 改成立即
        销毁就会变成偶发崩溃。同一个动作只留一条路径，才只有一处需要守。
        """
        QTimer.singleShot(0, lambda: self._delete_entry(entry_id))

    def _delete_entry(self, entry_id: int) -> None:
        entry = self.repo.get_by_id(entry_id)
        if entry is None:
            return
        answer = QMessageBox.question(
            self,
            "删除词条",
            f"确定要从生词本中删除「{entry.lemma}」吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        was_displayed = entry_id == self._displayed_id
        # 删除前把**整条**留下来，而不只是记一个 id：撤销要放回去的不只是那一行，
        # 还有备注、标签与收录变体——它们只存在这条记录里。
        #
        # 这里原先写的理由是「SQLite 会把删掉的行号分给下一个新词条，带着旧 id
        # 写回去会覆盖掉别人」。**取证后不成立**：`entries.id` 是
        # `INTEGER PRIMARY KEY AUTOINCREMENT`，SQLite 用 `sqlite_sequence`
        # 记住用过的最大值，删行之后也不会再把那个号发出去（自检里有一条断言
        # 专门拿它当反例钉住）。真正必须清空 id 的理由见 `_undo_delete`。
        #
        # 写库失败要当场说：删不掉的词条还留在列表里，界面上那句「已删除」就是
        # 假话，而用户会以为它已经没了。
        try:
            self.repo.delete(entry_id)
        except sqlite3.Error as exc:
            log_exception(get_logger("ui.delete"), "删除词条失败", exc)
            QMessageBox.warning(
                self,
                "删除失败",
                f"没能删除「{entry.lemma}」，它还在生词本里。\n\n{exc}",
            )
            return
        self._last_deleted = ("word", entry)
        # 「撤销」只在刚刚删过之后才有意义，所以它跟着这次删除出现；下一次删除
        # 会把候选换成新的那一条（见 _undo_delete）。
        self.btn_undo.setVisible(True)
        self.statusBar().showMessage(f"已删除「{entry.lemma}」")

        if not was_displayed:
            # 删的是别人：右侧正在看的那条毫发无伤，重载后把它选回来。列表上删一条
            # 本该是「随手清掉」，不该顺手把当前阅读位置也清掉。
            self._reload_list(select_id=self._displayed_id)
            return

        # 删的正是详情区显示的那条。这个标记必须清掉，**理由是「它记的是详情区
        # 此刻显示着谁」，而不是「行号会被复用」**——后者曾写在这里，取证后不
        # 成立（`entries.id` 是 AUTOINCREMENT，删行之后不会再把那个号发出去，
        # 自检里有反例钉着）。与 `_undo_delete` 里那句假声明同源，一并改掉：
        # 留下一条错的理由，下一个人会照着它去改代码。
        self._displayed_id = None
        self.detail.show_entry(None)
        self._reload_list()

    # ---------- 词组收藏 ----------

    def _on_collocation_collected(self, phrase: Phrase) -> None:
        """把搭配区那个「收藏」落库。

        **先落库、后改按钮**（`mark_collected`）：先改按钮再写库等于替数据库
        打包票，写失败时界面说着「已收藏」而库里什么都没有，而用户不会再去点
        第二次。

        「新增」与「本来就有」靠**收藏条数有没有涨**判定，不看别的：`add_phrase`
        是幂等的（同一条词组只写一次），它返回的行在两种情况下长得一样，
        分不出这次到底写没写进去。
        """
        before = self.repo.count_phrases()
        try:
            saved = self.repo.add_phrase(phrase)
        except (ValueError, sqlite3.Error) as exc:  # noqa: BLE001 - 落库失败要说人话
            QMessageBox.warning(self, "收藏失败", f"没能保存这条词组：{exc}")
            return
        if self.repo.count_phrases() > before:
            self.statusBar().showMessage(f"已收藏「{saved.phrase}」到词组收藏")
        else:
            self.statusBar().showMessage(
                f"「{saved.phrase}」已在词组收藏里（内容以先前那条为准）"
            )
        self.detail.mark_collected(phrase.phrase)
        self.detail.add_collected_phrase(phrase.phrase)
        self._sync_mode_buttons()

    def _request_phrase_delete(self, phrase_id: int) -> None:
        """词组删除请求的统一入口。推迟一轮的理由与 `_request_delete` 完全相同。"""
        QTimer.singleShot(0, lambda: self._delete_phrase(phrase_id))

    def _delete_phrase(self, phrase_id: int) -> None:
        phrase = self.repo.get_phrase_by_id(phrase_id)
        if phrase is None:
            return
        answer = QMessageBox.question(
            self,
            "移出词组收藏",
            f"确定要把「{phrase.phrase}」移出词组收藏吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        was_displayed = phrase_id == self._displayed_id
        # 与删除词条同一个取舍：留**整条**快照，而不是只记一个 id——撤销要放回去
        # 的是简释与例句，它们只存在这条记录里。
        try:
            self.repo.delete_phrase(phrase_id)
        except sqlite3.Error as exc:
            log_exception(get_logger("ui.delete"), "移出词组失败", exc)
            QMessageBox.warning(
                self,
                "移出失败",
                f"没能把「{phrase.phrase}」移出词组收藏，它还在里面。\n\n{exc}",
            )
            return
        self._last_deleted = ("phrase", phrase)
        self.btn_undo.setVisible(True)
        self.statusBar().showMessage(f"已移出词组收藏「{phrase.phrase}」")

        if not was_displayed:
            self._reload_list(select_id=self._displayed_id)
            return
        self._displayed_id = None
        self.detail.show_phrase(None)
        self._reload_list()

    # ---------- 撤销删除 ----------

    def _undo_delete(self) -> None:
        """把刚刚删掉的那条放回去（词条含备注、标签与收录变体；词组含简释与例句）。

        快照是一对 **(类别, 整条数据)**。类别不能省：两类数据分属两张表、
        各自从 1 发号，同一个数字在两边是毫不相干的两条记录。

        恢复词条时走的是 `upsert()`，但**入口形态不同**：`entry.id` 先被清空。

        清空它是必须的，理由是**用户自有字段不被回填覆盖**——而这条理由换过
        两版才站住，前两版都是假的，别再改回去：

        ① 「SQLite 会把删掉的行号分给下一个新词条」。不成立：`entries.id` 声明
           了 AUTOINCREMENT，行号不复用（自检里有反例钉住）。
        ② 「带着旧 id 会 UPDATE 到一行不存在的记录，于是静默落空」。也不成立：
           `upsert()` 的查找条件是 `WHERE lemma = ?`，**根本不按 id 找行**。

        站得住的是：`entry.id` 在这里唯一的用途是 `upsert()` 里
        `entry.id is None` 那个分支开关，它决定「同名声词条已存在时，备注与
        标签听谁的」。撤回来的是一份**删除前的快照**，而删除之后用户完全可能
        又把这个词查了回来、并在上面写下新的备注。保留快照的 id 会让它走
        「用户编辑过的对象」那一支，把用户新写的那句静默盖掉——两条路径都会
        报「已恢复」，看不到任何异常。走「回填」那一支则只补内容、不碰用户
        字段，与本程序其余地方的取舍一致。

        （`created_at` 一并清空是顺带的对齐，不影响分支：INSERT 时它会被写成
        当前时间，回填时会被库里的原值覆盖。）

        备注与标签能不能一起回来，正是上面那条取舍的两面：删除之后没有人把这个
        词再查回来时，整条快照原样落库（用户删除前写的东西一处不少）；而中间
        已经重新收录过它时，以库里现有的用户字段为准。所以「撤销」留下的不是
        一串 id，而是整条 `Entry`——用户删除前写的那部分往往是他唯一没别处
        备份的东西。
        """
        snapshot = self._last_deleted
        self._clear_undo()
        if snapshot is None:
            return
        # 撤销必须认得出删的是哪一类：词条与词组是两张各自从 1 发号的表，
        # 拿错表的 id 去恢复，轻则什么都不发生，重则把同号的那条**另一类数据**
        # 顶掉——而界面上两种情况都显示「已恢复」。
        kind, payload = snapshot
        if kind == "phrase":
            phrase = payload
            # 先把左栏切到词组收藏，再选中恢复的那条：`_reload_list(select_id=…)`
            # 是在**当前集合**里找那个 id，集合不对时它会安静地什么都不选中，
            # 更糟的是同一个数字往往真的存在——那次选中的是另一张表里的同号数据。
            if self._mode != MODE_PHRASES:
                self._switch_mode(MODE_PHRASES)
            # `add_phrase` 是幂等的：删掉之后用户又把它收藏过一次时，这里不会
            # 变出第二条（内容也仍然以先前那条为准）。
            restored = self.repo.add_phrase(phrase)
            self.statusBar().showMessage(f"已恢复词组「{restored.phrase}」")
            self._reload_list(select_id=restored.id)
            return
        entry = payload
        if self._mode != MODE_WORDS:
            self._switch_mode(MODE_WORDS)
        aliases = list(entry.aliases)
        entry.id = None
        entry.created_at = ""
        saved = self.repo.upsert(entry)
        for alias in aliases:
            self.repo.link_alias(alias, saved.id)
        self.statusBar().showMessage(f"已恢复「{saved.lemma}」")
        self._reload_list(select_id=saved.id)

    def _clear_undo(self) -> None:
        """撤销只保留最近一条，用过即失效。

        做成单步而不是撤销栈：删除本身已经有确认框拦一道，撤销是「事后救」，
        而栈会把「撤销」变成「撤销到哪一层」——用户要救的永远是刚刚手滑的
        那一下。按钮放在状态栏永久区，不会被后来的提示消息盖掉。
        """
        self._last_deleted = None
        self.btn_undo.setVisible(False)

    # ---------- 导入 ----------
    # 只有一条批量链路：读文件 → 解析 → 用户核对 → 分块后台导入 → 报告。
    # 三个入口都汇到 `_import_paths`（按钮与快捷键给一个文件，拖拽可能给多个），
    # 而输入框粘进来的一串词走 `_start_batch_lookup`——它从核对之后接入，因为
    # 那些词是用户刚亲手打的，没有「认错了」这回事。

    def _do_import(self) -> None:
        if self._import_progress is not None or self._refresh_progress is not None:
            # 进度框要等 minimumDuration 才会显示，在那之前窗口并不模态，
            # 用户完全来得及再点一次「导入」。两条导入线同时写库会互相
            # 抢 id 快照，报告里的「新增 / 已存在」也就不成立了。
            QMessageBox.information(self, "导入", "上一次导入还没结束，请稍等片刻。")
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "导入生词表",
            str(Path.home()),
            _WORD_FILTER,
        )
        if path:
            self._import_paths([Path(path)])

    def _import_paths(self, paths: list[Path]) -> None:
        """导入一批文件。**一个文件走老路，多个文件先合并成一次核对。**

        为什么不「依次调用 `_import_path`」：那个函数每份文件都会弹一次核对框、
        开一轮进度、报一次结果，拖 3 个文件就是 3 次模态加 3 次进度条——而用户
        做的是一个动作，期待的是一个结果。合并之后「新增 / 已存在」的数字才是
        对的：逐次导入时，第二次会把第一次刚收进去的词报成「已存在」。
        """
        if not paths:
            return
        if len(paths) == 1:
            self._import_path(paths[0])
            return
        self._flush_edits()
        self._import_origin = "导入"

        merged, detail_lines, failed_lines, recognized, recognized_phrases = (
            self._merge_paths(paths)
        )
        words = list(merged.values())
        if not words:
            self._warn_nothing_recognized(paths, detail_lines, failed_lines)
            return

        lines = self._import_summary(
            paths, words, detail_lines, failed_lines, recognized, recognized_phrases
        )
        if (
            QMessageBox.question(
                self,
                "导入生词表",
                "\n".join(lines),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self._start_import(ParseResult(words=words, total_lines=recognized))

    def _merge_paths(
        self, paths: list[Path]
    ) -> tuple[dict[str, ParsedWord], list[str], list[str], int, int]:
        """读全部文件并按「东西本身」去重，返回合并结果与四组计数。"""
        merged: dict[str, ParsedWord] = {}
        detail_lines: list[str] = []
        failed_lines: list[str] = []
        recognized = 0
        recognized_phrases = 0
        for path in paths:
            try:
                text = read_import_text(path)
            except (OSError, ValueError) as exc:
                failed_lines.append(f"{path.name} — 读不出：{exc}")
                continue
            parsed = parse_text(text)
            recognized += parsed.count
            recognized_phrases += parsed.phrase_count
            detail_lines.append(
                f"　{path.name} — {parsed.count} 条（{parsed.source_format}）"
            )
            for item in parsed.words:
                # 键带上 kind：同一个字符串不可能既是单词又是词组，但**列表里
                # 同时出现两种候选时**，跨文件合并必须按「东西本身」去重，
                # 而不是按字符串——将来若允许一条词组与某个词同形，这里不会
                # 悄悄替用户丢掉一条。
                merged.setdefault(f"{item.kind}:{item.word.lower()}", item)
        return merged, detail_lines, failed_lines, recognized, recognized_phrases

    def _warn_nothing_recognized(
        self, paths: list[Path], detail_lines: list[str], failed_lines: list[str]
    ) -> None:
        QMessageBox.information(
            self,
            "导入",
            "这次拖入的 "
            f"{len(paths)} 个文件里没有认出任何单词或词组。\n\n"
            + "\n".join(detail_lines + failed_lines),
        )

    def _import_summary(
        self,
        paths: list[Path],
        words: list[ParsedWord],
        detail_lines: list[str],
        failed_lines: list[str],
        recognized: int,
        recognized_phrases: int,
    ) -> list[str]:
        """核对框的正文：认了多少、每个文件各多少、跨文件合并了几条。"""
        lines = [
            f"这次拖入 {len(paths)} 个文件，共认出 {recognized} 条"
            f"（单词 {recognized - recognized_phrases} 条 · "
            f"词组 {recognized_phrases} 条）。"
        ]
        lines.extend(detail_lines)
        if failed_lines:
            lines.append("")
            lines.extend(failed_lines)
        cross = recognized - len(words)
        if cross > 0:
            lines.append(f"\n跨文件重复 {cross} 个，已合并。")
        lines.append(f"实际要收录 {len(words)} 条。")
        if recognized_phrases and self._phrase_blocked_reason():
            lines.append(
                "\n注意：当前用的是本机离线词库，不含词组，"
                "词组会被记为未能收录。要收词组请先到「设置」接上接口。"
            )
        lines.append("\n现在开始收录吗？已经收过的会自动跳过。")
        return lines

    def _import_path(self, path: Path) -> None:
        """导入一个文件。读不动、认不出词都在这里收住并说明原因。"""
        self._flush_edits()
        self._import_origin = "导入"
        try:
            text = read_import_text(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "导入失败", f"无法读取「{path.name}」：{exc}")
            return

        parsed = parse_text(text)
        if not parsed.words:
            # 说清「按什么规则找词」，用户才知道该怎么改文件；
            # 只回一句「没有单词」，等于让他自己猜。
            QMessageBox.information(
                self,
                "导入",
                f"没有从「{path.name}」里认出单词或词组。\n\n"
                f"文件共 {parsed.total_lines} 行。本程序认这些来源：\n"
                "　· 生词表 —— 每行取第一个英文词，自动忽略行首编号、音标、"
                "括号和中文释义\n"
                "　· 词组 —— 整行是 2–4 个纯英文词时按词组收录，进词组收藏\n"
                "　· ArcQuill 导出的纯文本 / Markdown / JSON —— 按导出格式读\n"
                "　· 有道单词本导出的 XML —— 按 <word> 与 <trans> 读\n\n"
                "如果这是本程序导出的纯文本文件，请确认词条行首的编号还在"
                "（少了编号就没法把它和释义行区分开）。",
            )
            return

        if not self._confirm_import(path, parsed):
            return
        self._start_import(parsed)

    def _confirm_import(self, path: Path, parsed: ParseResult) -> bool:
        """导入前让用户核对识别结果。

        这一步不能省：解析终究是猜的，而导入会**写入**生词本。把认出来的词
        摆到眼前，用户一眼就能发现「我的文件被理解错了」，而不是等导入完
        再去一堆词条里翻找哪些是垃圾。

        「怎么认出来的」也要写明白：同一份文件被当成两种格式读会得到不同的
        结果（比如本程序导出的文件按逐行取词会把释义行挖成假词条），用户
        只有知道程序走的是哪条路，才能判断结果是否可信。
        """
        # 映射表在模块级：它与解析器返回的 source_format 是两份定义，自检里
        # 有一条断言盯着它们不许分家（见 `_FORMAT_HOW` 上方的说明）。
        how = _FORMAT_HOW.get(parsed.source_format, _FORMAT_HOW_DEFAULT)

        lines = [
            f"从「{path.name}」里认出 {parsed.count} 条"
            f"（单词 {parsed.word_count} 条 · 词组 {parsed.phrase_count} 条，"
            f"{parsed.source_format}）。",
            f"识别依据：{how}。",
            "",
            f"　{parsed.preview()}",
        ]
        if parsed.phrase_count:
            # 词组与单词进的是两个集合。不写明的话，用户在生词本里找不到刚
            # 导进来的那几条，会以为收失败了。
            lines.append(
                f"\n其中 {parsed.phrase_count} 条是词组，会进「词组收藏」，"
                "不占生词本的条数。"
            )
        if parsed.duplicates:
            lines.append(f"\n文件里重复 {parsed.duplicates} 个，已合并。")
        if parsed.skipped:
            lines.append(f"\n跳过 {len(parsed.skipped)} 行：")
            for no, why in parsed.skipped[:3]:
                lines.append(f"　第 {no} 行 — {why}")
            if len(parsed.skipped) > 3:
                # 只列 3 行是为了让框不至于撑散，但这个框存在的意义恰恰是
                # 「让用户看出文件被理解错了」——只给前 3 行时，他看不出全局
                # （跳过的行往往集中在文件后半段）。所以剩余的**整份落盘**，
                # 与「未能收录」那份清单走同一个写法。
                lines.append(f"　……另有 {len(parsed.skipped) - 3} 行")
                saved = self._save_skipped_list(parsed.skipped)
                if saved is not None:
                    lines.append(f"（完整清单已写入：{saved}）")
        if parsed.phrase_count and self._phrase_blocked_reason():
            # 明知会失败就别装没事：离线词库结构上没有词组，这 N 条会一条条
            # 报「本机离线词库只收单词」。先说清楚，用户还能当场取消去接接口。
            lines.append(
                f"\n注意：当前用的是本机离线词库，不含词组，"
                f"这 {parsed.phrase_count} 条词组会被记为未能收录。"
                "要收词组，请先到「设置」接上接口。"
            )
        lines.append("\n现在开始收录吗？已经收过的会自动跳过。")

        return (
            QMessageBox.question(
                self,
                "导入生词表",
                "\n".join(lines),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            == QMessageBox.StandardButton.Yes
        )

    def _start_import(self, parsed: ParseResult) -> None:
        self._import_queue = list(parsed.words)
        self._import_total = len(self._import_queue)
        self._import_done = 0
        self._import_outcome = ImportOutcome()
        # id 快照整批共用，取一次。每批重扫全库既慢，又会在「同一个词在文件里
        # 出现两次」时把第二次误判成新增——快照是导入前的，两次都查出来的
        # 是同一个 id。
        self._import_known = self.repo.all_ids()
        self._import_cancelled = False
        self._import_error = ""

        progress = QProgressDialog(
            "正在导入…", "取消", 0, self._import_total, self
        )
        progress.setWindowTitle("导入生词")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        # 离线词库导入几百个词是瞬间的事，别让进度条闪一下反而碍眼；
        # 接口模式下一个词一次请求，那时它才该出现。
        progress.setMinimumDuration(500)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.canceled.connect(self._cancel_import)
        progress.setValue(0)
        self._import_progress = progress
        self._next_import_batch()

    def _cancel_import(self) -> None:
        # 只置标志。正在飞的那一批会在词与词之间看到它，批次之间也会；
        # 从这里直接把队列拆掉，等于和正在执行的回调抢着收尾。
        self._import_cancelled = True
        progress = self._import_progress
        if progress is None:
            return
        # 光是置标志的话，界面在接下来这一批跑完之前**一动不动**：接口模式下
        # 那是 10 个词、几十秒。用户点完取消，看到进度值停住、按钮还在，读到的
        # 结论就是「取消没用、这框关不掉」。所以立刻给出受理反馈，并把按钮摘掉，
        # 让它不可能被再点一次。
        progress.setLabelText("正在停止，等这一批结束…")
        progress.setCancelButton(None)

    def _next_import_batch(self) -> None:
        if self._import_cancelled or not self._import_queue:
            self._finish_import()
            return
        batch = self._import_queue[:IMPORT_BATCH]
        del self._import_queue[:IMPORT_BATCH]
        size = len(batch)
        submit(
            self._worker_import,
            batch,
            known=self._import_known,
            is_cancelled=lambda: self._import_cancelled,
            on_success=lambda outcome, n=size: self._on_import_batch(outcome, n),
            on_error=self._on_import_batch_failed,
        )

    def _on_import_batch(self, outcome: ImportOutcome, size: int) -> None:
        self._import_outcome.merge(outcome)
        self._import_done += size
        progress = self._import_progress
        if progress is not None:
            progress.setValue(min(self._import_done, self._import_total))
        self._next_import_batch()

    def _on_import_batch_failed(self, message: str, kind: str) -> None:
        """整批失败——不是某一个词的问题，而是环境级故障。

        但**不能因此把已写进去的那些词说成没写**：仍然按真实清单收尾，
        只把这次的问题附在后面。
        """
        # 导入失败原本只在 import_completed 里留一个 success=False，读不出
        # 是文件坏了、磁盘满了还是词库被锁。类别在这里补上，操作名固定 import。
        analytics.record_event("app_error", {"error_code": kind, "op": "import"})
        self._import_queue.clear()
        self._import_error = message
        self._finish_import()

    def _finish_import(self) -> None:
        progress, self._import_progress = self._import_progress, None
        if progress is not None:
            _dismiss_progress(progress)

        self._reload_list(select_id=self._focus_after_import())
        self._report_import()
        # 统计只留「这一批进了几条、有没有半路停下」，不留导入了哪些词。
        # 放进条数而不是文件名：文件名常带日期、书名甚至人名。
        _added = len(self._import_outcome.added) + len(
            self._import_outcome.phrases_added
        )
        analytics.record_event(
            "import_completed",
            {
                "count": _added,
                "success": not (
                    self._import_outcome.cancelled or bool(self._import_error)
                ),
            },
        )
        # 报告读完这一轮的计数之后把它们清干净。窗口不会为下一次导入重建，这些
        # 字段会一直挂着上一轮的数字——任何读它们的地方（调试、日志、将来的功能）
        # 都会把旧数字当成这一轮的结果。`_import_outcome` 刻意留着：它承载的是
        # 「刚刚这一批干了什么」，本来就该在报告之后还能查。
        self._import_queue.clear()
        self._import_total = 0
        self._import_done = 0
        self._import_cancelled = False
        self._import_error = ""

    def _focus_after_import(self) -> int | None:
        """批量查词结束后，把详情区切到刚收进来的第一条。

        导入文件时不需要这个（用户要的是「收进生词本」，结果在列表里看得见）；
        而从输入框粘一串词时，用户的注意力在右侧详情区——不给他切过去，
        「粘了 10 个词只收进 1 个」与「收进 10 个」在屏幕上几乎看不出差别。
        """
        if self._import_origin != "批量查词" or not self._import_outcome.added:
            return None
        entry = self.repo.get(self._import_outcome.added[0])
        return entry.id if entry else None

    def _report_import(self) -> None:
        if not self.isVisible():
            # 窗口已经在关闭途中：状态栏没人看，模态框还会在关掉之后弹出来。
            # 收尾该做的事（重载列表、清状态）上面已经做完，这里只是不报告。
            return
        outcome = self._import_outcome
        bits = [f"新增 {len(outcome.added)} 条"]
        # 词组单独报：它与生词本不是一个集合，合并成一个数字，用户对账时
        # 会发现「说新增 5 条，生词本只多了 3 条」。
        if outcome.phrases_added:
            bits.append(f"新增词组 {len(outcome.phrases_added)} 条")
        if outcome.existing:
            bits.append(f"已存在 {len(outcome.existing)} 条")
        if outcome.phrases_existing:
            bits.append(f"词组已存在 {len(outcome.phrases_existing)} 条")
        if outcome.failed:
            bits.append(f"未能收录 {len(outcome.failed)} 条")
        if outcome.notes_restored:
            bits.append(f"带回备注 {outcome.notes_restored} 条")
        summary = " · ".join(bits)

        # 这一批是「导入文件」还是「输入框批量查词」，报告里必须说清：两者走的
        # 是同一条链路，但从用户的视角是两件事——把批量查词说成「导入完成」，
        # 他会去找自己什么时候导入了文件。
        source = self._import_origin
        stopped = outcome.cancelled or bool(self._import_error)
        self.statusBar().showMessage(
            f"{source}{'已停止' if stopped else '完成'} · {summary}"
        )

        # 一切顺利就不再弹窗打断：结果已经在状态栏和列表里了。用户要的是
        # 「一键」，不是「一键之后再点一次确定」。
        if not (stopped or outcome.failed):
            return

        lines: list[str] = []
        if self._import_error:
            lines.append(f"{source}过程中出错：{self._import_error}")
            lines.append("")
        if outcome.cancelled:
            lines.append(
                f"已停止，还有 {len(self._import_queue)} 个词没处理。"
                "已经收进去的不会撤销。"
            )
            lines.append("")
        lines.append(
            f"新增 {len(outcome.added)} 条 · 已存在 {len(outcome.existing)} 条"
            f" · 未能收录 {len(outcome.failed)} 条"
        )
        if outcome.phrases_added or outcome.phrases_existing:
            lines.append(
                f"词组：新增 {len(outcome.phrases_added)} 条"
                f" · 已存在 {len(outcome.phrases_existing)} 条（在「词组收藏」里）"
            )
        if outcome.notes_restored:
            lines.append(f"其中 {outcome.notes_restored} 条从文件里带回了备注。")

        if outcome.failed:
            lines.append("")
            lines.append("未能收录：")
            for word, why in outcome.failed[:8]:
                lines.append(f"　{word} — {_brief(why)}")
            extra = len(outcome.failed) - 8
            if extra > 0:
                saved = self._save_failed_list(outcome.failed)
                lines.append(f"　……另有 {extra} 条")
                if saved is not None:
                    lines.append(f"\n完整清单已写入：\n{saved}")

        QMessageBox.information(self, f"{source}结果", "\n".join(lines))

    @staticmethod
    def _save_report(prefix: str, header: str, rows: list[str]) -> Path | None:
        """把一份清单写进数据目录，返回落盘路径（失败返回 None）。

        「未能收录」与「跳过的行」两份清单共用这一处实现：它们的差别只在标题
        与行的写法，而**落盘这件事本身**（目录要先建、失败要安静）是一样的。
        各写一份的话，其中一份迟早会忘了 `ensure_dir()`——那会在第一次使用时
        抛 OSError，而它被同一个 except 收住，表现成「清单没生成」，看不出原因。
        """
        try:
            ensure_dir()
            path = APP_DIR / f"{prefix}_{datetime.now():%Y%m%d_%H%M%S}.txt"
            path.write_text(
                "\n".join([header, "", *rows]) + "\n", encoding="utf-8"
            )
        except OSError:
            return None
        return path

    @classmethod
    def _save_failed_list(cls, failed: list[tuple[str, str]]) -> Path | None:
        """把未能收录的词连同原因写成一份清单。

        只报一句「有 5 条没进来」等于把问题丢回给用户：既不知道是哪几个，
        也没法拿这份东西去别处补。
        """
        return cls._save_report(
            "import_failed",
            f"# 导入时未能收录的单词（共 {len(failed)} 条）",
            [f"{word}\t{why}" for word, why in failed],
        )

    @classmethod
    def _save_skipped_list(cls, skipped: list[tuple[int, str]]) -> Path | None:
        """把「整行跳过」的清单写下来（核对框里只列得下前 3 行）。"""
        return cls._save_report(
            "import_skipped",
            f"# 导入时跳过的行（共 {len(skipped)} 行）",
            [f"第 {no} 行\t{why}" for no, why in skipped],
        )

    # ---------- 拖拽导入 ----------

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if self._dropped_paths(event) or self._dropped_images(event):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        if self._dropped_paths(event) or self._dropped_images(event):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        """一次拖入 N 个文件：**一个都不丢，也不静默丢弃任何一个**。

        以前这里在循环里「第一个后缀匹配就 return」，于是拖 3 个 txt 只导入
        第一个、另外两个无声消失；拖「txt + jpg」时图片分支先命中，**生词表被
        整个忽略**。两种都不报错、不影响任何断言，只是让用户丢文件。

        现在图片与词表**都要处理**：它们的落点是同一个手势下的两类文件，不是
        二选一。图片先问（那是会改配置的动作），词表随后整批进导入。
        """
        images = self._dropped_images(event)
        paths = self._dropped_paths(event)
        if not images and not paths:
            return
        event.acceptProposedAction()
        if images:
            self._offer_background(images[0], ignored=len(images) - 1)
        if paths:
            self._import_paths(paths)

    @staticmethod
    def _pick_drops(event, suffixes: tuple[str, ...]) -> list[Path]:
        """从拖拽内容里挑出**全部**后缀匹配的本地文件（按拖入顺序，去重）。

        返回列表而不是「第一个」：原来的「第一个匹配就 return」正是这个缺陷
        本身——它在签名上就把「其余的被忽略」写成了既定事实，调用方连「还有
        没有别的文件」都无从知道，也就没有任何地方能提示用户。
        """
        data = event.mimeData()
        if not data.hasUrls():
            return []
        out: list[Path] = []
        for url in data.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.suffix.lower() in suffixes and path.is_file() and path not in out:
                out.append(path)
        return out

    @classmethod
    def _dropped_paths(cls, event) -> list[Path]:
        """从拖拽内容里取出全部生词表文件。

        **只认 .txt / .md / .json / .xml**：拖进来一张图或一个 exe 时应当安静地
        不接手，而不是弹一句「无法读取」——用户本来就没打算往这里拖它。
        （图片有它自己的去处，见 `_dropped_images`。）
        """
        return cls._pick_drops(event, _WORD_SUFFIXES)

    @classmethod
    def _dropped_images(cls, event) -> list[Path]:
        """从拖拽内容里取出全部图片文件——用来设为窗口背景。

        后缀表必须与设置里文件对话框的过滤器一致：两处各写一份的话，会出现
        「对话框里选得到、拖进来却不认」这种自相矛盾的行为。
        """
        return cls._pick_drops(event, _IMAGE_SUFFIXES)

    # ---------- 导出 ----------

    def _do_export(self) -> None:
        # 先问格式与范围。**导出不受列表显示上限约束**是默认值：列表为流畅只
        # 显示前若干条，若导出跟着它走，打印稿会少掉一截而用户看不出来。
        #
        # 导出的对象是**当前集合**（生词本或词组收藏），与左栏所见一致。
        # 两个集合各有各的条数，因此这里的 total 必须与 `_current_entries`
        # 走同一个分派——两边不一致时会出现「说有 N 条可导出，实际导出 0 条」。
        phrases_mode = self._mode == MODE_PHRASES
        total = self.repo.count_phrases() if phrases_mode else self.repo.count()
        if not total:
            QMessageBox.information(
                self,
                "导出",
                "当前没有可导出的内容。" if phrases_mode else "当前没有可导出的词条。",
            )
            return

        query = self.filter.text().strip()
        dialog = ExportDialog(
            total,
            filtered=bool(query),
            last_export_at=str(self.config.get("last_export_at") or ""),
            # 日期区间的默认起点取库里最早那条：用户多半是要「从头导一遍」，
            # 默认给今天的话他得自己往回拨半年。
            earliest="" if phrases_mode else self.repo.earliest_created(),
            can_filter_by_date=not phrases_mode,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        entries = self._collect_export_entries(dialog, query)
        if not entries:
            QMessageBox.information(
                self, "导出", "这个范围里没有词条，换个范围试试。"
            )
            return
        # 导出以字母序排版，便于打印后查阅；列表顺序是浏览用的，不适用于纸质版
        entries = sorted(entries, key=lambda item: item.lemma.lower())

        default_title = "词组收藏" if phrases_mode else "英语生词本"
        scope_note = self._export_scope_note(dialog, query)
        title = default_title + (f"（{scope_note}）" if scope_note else "")
        key, label, _hint, ext = next(
            (k, lab, h, e) for k, lab, h, e in EXPORT_FORMATS if k == dialog.format_key
        )

        path = self._ask_export_path(key, label, default_title, ext)
        if not path:
            return
        self._start_export(key, entries, title, path, scope_note)

    def _collect_export_entries(
        self, dialog: ExportDialog, query: str
    ) -> list[Entry]:
        """按对话框选定的范围取词条。

        「全部」必须真的**绕开筛选框**：它早先和「跟随当前筛选」共用
        `_current_entries`，于是搜索框里留着上次的关键字时，选「全部（200 条）」
        只会导出 3 条，而对话框上的数字写着 200。那条数字是 `repo.count()`，
        本来就是全库口径，两边不一致本身就是证据。
        """
        scope = dialog.scope_key
        phrases_mode = self._mode == MODE_PHRASES
        if scope == "range":
            start = f"{dialog.date_from_text} 00:00:00"
            end = f"{dialog.date_to_text} 23:59:59"
            if start > end:
                # 起止写反了：换过来而不是报错。这是明显的手误，按用户显然
                # 想要的区间给结果，比让他改一遍再点一次导出更省事。
                start = f"{dialog.date_to_text} 00:00:00"
                end = f"{dialog.date_from_text} 23:59:59"
            return self.repo.entries_added_between(start, end)
        if scope == "since_last":
            since = str(self.config.get("last_export_at") or "")
            if not since:
                return []
            return self.repo.entries_added_between(since, strict_start=True)
        if scope == "filtered":
            return self._current_entries(unlimited=True)
        if phrases_mode:
            return [item.to_entry() for item in self.repo.list_phrases(limit=None)]
        return self.repo.list_entries(limit=None)

    def _export_scope_note(self, dialog: ExportDialog, query: str) -> str:
        """范围的简短说法，写进标题与完成提示，便于事后分清哪份是哪份。

        不带括号：调用方要拼进「（…）」里，也要单独塞进「已导出 N 条（…）到」，
        让这里统一去掉外层括号，两处就不必各剥一次。
        """
        scope = dialog.scope_key
        if scope == "filtered" and query:
            return f"筛选：{query}"
        if scope == "range":
            return f"{dialog.date_from_text} 至 {dialog.date_to_text}"
        if scope == "since_last":
            return "自上次导出以来"
        return ""

    def _ask_export_path(
        self, key: str, label: str, default_title: str, ext: str
    ) -> str:
        """问保存位置。返回空串表示用户取消。"""
        # 单词表与纯文本同为 .txt。默认文件名必须区分开，否则同一目录下第二次
        # 导出会弹出「已存在，是否覆盖」，而用户以为自己导的是另一种格式。
        name_suffix = "_单词表" if key == "wordlist" else ""
        suggested = str(
            Path.home() / f"{default_title}{name_suffix}_{datetime.now():%Y%m%d}{ext}"
        )
        filters = {
            "text": "纯文本 (*.txt)",
            "wordlist": "单词表 (*.txt)",
            "markdown": "Markdown (*.md)",
            "pdf": "PDF (*.pdf)",
            "csv": "表格 (*.csv)",
            "anki": "Anki 卡片 (*.txt)",
            "json": "JSON (*.json)",
        }[key]
        path, _ = QFileDialog.getSaveFileName(
            self, f"导出为{label}", suggested, filters
        )
        return path

    def _start_export(
        self, key: str, entries: list[Entry], title: str, path: str, scope_note: str
    ) -> None:
        """把写盘交给后台线程，先给一个「在干活」的可见状态。

        **为什么必须移出 UI 线程**：取数与排版都在这条路径上（PDF 尤其重，几百条
        要在 QTextDocument 里排一遍），而它此前是同步跑的——条数一多，窗口就整段
        时间不响应，用户点哪里都没反应，看起来像卡死。

        进度条而不是模态框：导出没有「取消到一半」这种有意义的中间态（文件可能
        已经写了一半），弹一个带取消按钮的进度框等于给出一个假选项。所以用状态栏
        一句话 + 等待光标，导出按钮先禁用，避免连点两次写同一个文件。
        """
        self.btn_export.setEnabled(False)
        self.statusBar().showMessage(f"正在导出 {len(entries)} 条…")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        submit(
            self._worker_export,
            key,
            entries,
            title,
            Path(path),
            on_success=lambda result: self._on_export_done(
                key, entries, path, scope_note, result
            ),
            on_error=lambda message, _kind: self._on_export_failed(path, message),
            on_finished=self._finish_export,
        )

    @staticmethod
    def _worker_export(key: str, entries: list[Entry], title: str, path: Path) -> tuple:
        """后台线程里写文件，返回 `(错误类别, 说明)`；成功时是 `("", "")`。

        **异常在这里被吃掉并转成值**：`OversizedFile` / `PdfFontUnavailable` /
        `OSError` 要给出三种完全不同的说法，而 worker 的失败回调只传得回一句话，
        类型信息在跨线程那一刻就丢了。转成元组之后，主线程还能按类别分派文案。
        """
        try:
            MainWindow._write_export(key, entries, title, path)
        except PdfFontUnavailable as exc:
            return ("pdf_font", str(exc))
        except OSError as exc:
            return ("io", str(exc))
        except Exception as exc:  # noqa: BLE001 - 导出失败不该让程序崩
            return ("other", str(exc) or exc.__class__.__name__)
        return ("", "")

    def _finish_export(self) -> None:
        QApplication.restoreOverrideCursor()
        self.btn_export.setEnabled(True)

    def _on_export_done(
        self, key: str, entries: list[Entry], path: str, scope_note: str, result
    ) -> None:
        kind, message = result if isinstance(result, tuple) else ("other", "")
        if kind:
            self._on_export_failed(path, message, kind=kind)
            return
        # 格式与条数足够判断「哪种导出真有人用」，路径与文件名不进统计。
        analytics.record_event(
            "export_completed", {"format": key, "count": len(entries)}
        )
        # 「自上次导出以来」的锚点在这里推进，而不是在发起导出时：写盘失败
        # 也算导出过的话，那批词下次就再也导不出来了。
        #
        # 锚点取完成时刻，与本次覆盖的范围无关。所以只导了 9 月那一批时，
        # 中间几个月的新词不在这次文件里，却又被锚点挡在下次「自上次导出以来」
        # 之外——这一点必须在完成提示里说出来，否则用户会以为已经导全了。
        self.config["last_export_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        save_config(self.config)
        self.statusBar().showMessage(f"已导出 {len(entries)} 条")
        self._offer_open_export(key, entries, scope_note, path)

    def _on_export_failed(self, path: str, message: str, kind: str = "") -> None:
        """把写盘失败就地说明。三类原因各有各的说法。

        字体缺失那条必须说清「是环境的问题、不是你的词条有问题」，否则用户
        会开始怀疑数据——而数据一个字都没错。
        """
        if kind == "pdf_font":
            QMessageBox.warning(self, "无法导出 PDF", message)
        elif kind == "io" or not kind:
            QMessageBox.warning(self, "导出失败", f"无法写入文件：{message}")
        else:
            QMessageBox.warning(self, "导出失败", message)
        self.statusBar().showMessage("导出失败", 5000)

    def _export_extra_note(self, key: str) -> str:
        """完成提示里的格式说明，按格式各说一句它会损失什么。"""
        if key == "csv":
            return "\n\n已写入 BOM，Excel 打开不会乱码。同义语被压在一格里，是有损的。"
        if key == "json":
            return "\n\n不含本机的编号与时间戳，可以安全地拷到别的机器。"
        if key == "anki":
            return (
                "\n\n开头几行 `#` 是给 Anki 认的指令（分隔符、富文本、标签列），"
                "它导入时会自己读掉；用别的方式打开时删掉那几行即可。"
            )
        if key == "wordlist":
            # 这里必须把「它不是备份」说清楚：两种 .txt 摆在同一个对话框里，
            # 用户很容易拿单词表当备份，等换机器时才发现例句与搭配都没了。
            return (
                "\n\n只有单词与中文释义两列，没有标题也没有表尾，"
                "整份文件可以再导回来。\n"
                "它不是备份：音标、例句、搭配、备注都没有带上，"
                "要完整备份请用 JSON。"
            )
        return ""

    def _offer_open_export(
        self, key: str, entries: list[Entry], scope_note: str, path: str
    ) -> None:
        scope = f"（{scope_note}）" if scope_note else ""
        extra = self._export_extra_note(key)
        extra += (
            "\n\n已记下这次导出的时刻，下次选「自上次导出以来」只会拿到"
            "此刻之后新加的词。"
        )
        if (
            QMessageBox.question(
                self,
                "导出完成",
                f"已导出 {len(entries)} 条{scope}到：\n{path}{extra}\n\n现在打开它吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            == QMessageBox.StandardButton.Yes
        ):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    @staticmethod
    def _write_export(key: str, entries: list[Entry], title: str, path: Path) -> None:
        """把选定格式写到磁盘。**统一用 `utf-8` 编码**：

        `export_csv` 的返回值自带 BOM，所以这里不需要（也不该）用 `utf-8-sig`
        ——两处都加 BOM 会写出两个。把这件事收在一个函数里，就不存在
        「这个分支记得加、那个分支忘了加」的问题。

        静态方法而不是实例方法：它不碰窗口上任何状态，而导出路径现在跑在
        后台线程里，拿 `self` 过去等于把一个主线程对象交给另一个线程。
        """
        if key == "pdf":
            export_pdf(entries, path, title)
            return
        writers = {
            "text": export_text,
            "wordlist": export_wordlist,
            "markdown": export_markdown,
            "csv": export_csv,
            "anki": export_anki,
            "json": export_json,
        }
        content = writers[key](entries, title)
        path.write_text(content, encoding="utf-8")

    def _show_format_help(self) -> None:
        FormatHelpDialog(self).exec()

    # ---------- 备份 ----------

    def _do_backup(self) -> None:
        self._flush_edits()  # 备注可能还压在内存里，先落库再备份，否则会漏
        suggested = str(APP_DIR / f"arcquill_backup_{datetime.now():%Y%m%d_%H%M}.db")
        path, _ = QFileDialog.getSaveFileName(
            self, "备份数据库", suggested, "SQLite 数据库 (*.db)"
        )
        if not path:
            return
        try:
            saved = backup_to(self.repo.conn, path)
        except (OSError, sqlite3.DatabaseError) as exc:
            # backup_to 先写临时文件再原子替换，因此失败时目标文件保持原样
            QMessageBox.warning(
                self, "备份失败", f"未能完成备份：{exc}\n\n原有文件未被改动。"
            )
            return
        total = self.repo.count()
        self.statusBar().showMessage(f"已备份 {total} 条到 {saved.name}")
        QMessageBox.information(
            self,
            "备份完成",
            f"已备份 {total} 条词条到：\n{saved}\n\n"
            "这是一份完整的数据库文件，需要还原时直接覆盖 arcquill.db 即可。",
        )

    # ---------- 设置 ----------

    def _rebuild_search_index(self) -> int:
        """按当前词条重建全文索引，返回索引条数。供设置页那个按钮调用。

        事务边界收在这一处：成功才提交，失败先回滚再往上抛。不做回滚的话，
        连接会停在未提交状态，下一次任意 `commit()` 都会把 DROP 之后的半成品
        一并写下去，这正是「索引没了但程序不报错」的成因。

        重建后不需要刷新列表与详情区：索引只参与搜索召回，不参与它们的取数。
        """
        try:
            count = rebuild_fts(self.repo.conn)
            self.repo.conn.commit()
        except Exception:
            self.repo.conn.rollback()
            raise
        self.statusBar().showMessage(f"搜索索引已重建：{count} 条")
        return count

    def _restore_from_backup(self) -> None:
        """从备份恢复：选文件 → 校验 → 二次确认 → 交给 main 里的替换流程。

        校验放在问「确定吗」之前：让用户先为一份坏文件紧张一次，再告诉他
        「这份用不了」，是多余的惊吓。

        恢复完成后**主动退出**，不在运行中热切数据库。连接、FTS 索引、
        列表缓存、详情区全都指向旧文件，要「切完继续用」就得把每一层重建
        一遍，漏掉任何一处都会变成「看起来恢复了，其实还在写旧库」。
        """
        from ..core.db import inspect_backup

        hook = self.restore_hook
        if hook is None:
            self.statusBar().showMessage("恢复功能不可用：没有拿到数据库连接")
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "选择备份文件", str(APP_DIR), "ArcQuill 备份 (*.db);;所有文件 (*)"
        )
        if not path:
            return
        backup = Path(path)
        problem = inspect_backup(backup)
        if problem:
            QMessageBox.warning(
                self, "无法恢复", f"这份备份不可用：{problem}\n\n当前数据没有被改动。"
            )
            return
        answer = QMessageBox.question(
            self,
            "从备份恢复",
            "将用这份备份覆盖当前生词本。\n\n"
            "覆盖前会先把当前数据另存一份，但覆盖之后，词条、备注、"
            "复习进度都以后者为准。继续吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            guard = hook(backup)
        except RestoreFailed as exc:
            self._handle_restore_failure(exc)
            return
        except Exception as exc:  # noqa: BLE001 - 文件锁、权限、坏库都要如实说
            QMessageBox.critical(
                self, "恢复失败", f"{exc}\n\n当前数据没有被改动。"
            )
            return
        QMessageBox.information(
            self,
            "恢复完成",
            f"已从备份恢复。程序会退出，请重新打开。\n\n"
            f"替换前的那份数据另存为：\n{guard}",
        )
        self._quitting = True
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def _handle_restore_failure(self, exc: RestoreFailed) -> None:
        """恢复失败的两条路径，说两句不同的话。

        差别不在措辞，在**用户接下来该做什么**：

        - 连接还在：数据确实没动，继续用就是了；
        - 连接已关：文件替换那一步崩了（多半是被别的进程占着）。库文件本身
          也没动，但这个进程的数据库连接已经关了，界面上的每一次读写都会抛
          `ProgrammingError`。这时候必须停手、重启，而不是说「没有被改动」
          让用户继续点。
        """
        if not exc.conn_closed:
            QMessageBox.critical(self, "恢复失败", f"{exc}\n\n当前数据没有被改动。")
            return

        self._mark_session_dead()
        where = (
            f"\n\n替换前的那份数据已经另存为：\n{exc.guard}" if exc.guard else ""
        )
        QMessageBox.critical(
            self,
            "恢复未完成，需要重启",
            f"覆盖文件这一步失败了：\n{exc}\n\n"
            "生词本文件没有被改动，但这个程序已经关掉了数据库连接，"
            "继续操作会一直报错。\n\n"
            "请关掉程序重新打开，数据还是原来的那份。" + where,
        )

    def _mark_session_dead(self) -> None:
        """把界面切到「只能看，不能用」，直到重启。

        连接已经关了，而主窗口与工具栏还挂在这条死连接上。与其指望每个入口都
        自己记住这件事，不如一次性把能点的东西关掉：漏一个入口的表现就是用户
        点下去、界面弹一个 `Cannot operate on a closed database`。

        **托盘菜单不关**：它只有「显示主窗口」与「退出」两条，都不碰数据库，
        而关掉它等于让用户连退出都找不到。同时把「关窗口收进托盘」这条路径
        停掉（见 `_should_hide_to_tray`），否则用户点了关闭、窗口藏进托盘、
        而它已经不能用，就只剩强杀进程一条路。
        """
        self._session_dead = True
        central = self.centralWidget()
        if central is not None:
            central.setEnabled(False)
        self.statusBar().showMessage("数据库连接已关闭，请重启程序")

    def _open_settings(self) -> None:
        # 主题走即时预览：配色是**看着挑**的，若要先保存再看效果，用户得在设置
        # 与主窗口之间来回跑。取消时对话框会把主题还原（见 SettingsDialog.reject）。
        dialog = SettingsDialog(
            self.config,
            load_api_key(KEY_PATH),
            self,
            on_theme_preview=self._apply_theme,
            on_restore=self._restore_from_backup,
            on_rebuild_index=self._rebuild_search_index,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.config = dialog.result_config()
        # 主题在对话框里已经即时生效过，这里再应用一次是为了钉住「存下来的」与
        # 「画出来的」一致——它同时兜住那条没有回调的调用路径（自检 / 截图）。
        self._apply_theme(self.config.get("theme"))
        image = str(self.config.get("background_image") or "").strip()
        if image:
            self._remember_background(image)
        save_config(self.config)
        # 托盘开关就地生效：改完还要重启程序才生效的开关，用户会以为它坏了。
        self._apply_tray_enabled()
        self.service.set_provider(build_provider(self.config, load_api_key(KEY_PATH)))
        # 详情面板的「出路」文案取决于是否联网，切模式后必须同步，
        # 否则会沿用上一次的说法（离线内容让你去切接口模式，而你现在就在接口模式）
        self.detail.set_networked(self._is_networked())
        # 语境入口同理，而且判据更细：接口模式下没填密钥会退回离线，那时
        # 语境入口也不该在（`supports_context()` 读的是真实生效的 provider）。
        self._sync_context_available()
        self._refresh_mode_label()
        # 背景图跟着配置走。加载失败要如实说出来——一句「设置已保存」会让用户
        # 以为背景换上了，然后对着一张没变化的窗口反复改设置。
        loaded = self._apply_background()
        if str(self.config.get("background_image") or "").strip() and not loaded:
            self.statusBar().showMessage(
                "设置已保存，但背景图没能加载（路径或文件格式有问题），已忽略背景"
            )
        elif self._background.auto_blur and not self.config.get("background_blur", True):
            # 开关关着、画面却糊了，不说一句就成了「开关坏了」。只说事实。
            self.statusBar().showMessage(
                "设置已保存；这张图图案较碎，已自动加模糊，免得挡住正文"
            )
        else:
            self.statusBar().showMessage("设置已保存")
