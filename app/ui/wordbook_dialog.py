"""Browse the three bundled wordbooks without adding a whole book to the user DB."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPushButton, QVBoxLayout
from ..core.wordbooks import BOOK_IDS, BOOK_LABELS, wordbooks
from .typography import stylesheet


class WordbookDialog(QDialog):
    def __init__(self, theme_id: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("四六级与考研词书")
        self.setMinimumSize(620, 520)
        self.resize(720, 660)
        self.setStyleSheet(stylesheet(theme_id))
        self.selected_word = ""
        self.index = wordbooks()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 25, 28, 24)
        layout.setSpacing(16)
        title = QLabel("四六级与考研词书")
        title.setObjectName("workspaceTitle")
        layout.addWidget(title)
        subtitle = QLabel("从一个词开始，把积累慢慢变成自己的语言")
        subtitle.setObjectName("muted")
        layout.addWidget(subtitle)
        tools = QHBoxLayout()
        self.book = QComboBox()
        for key in BOOK_IDS:
            self.book.addItem(f"{BOOK_LABELS[key]} · {self.index.count(key):,} 词", key)
        tools.addWidget(self.book)
        self.search = QLineEdit()
        self.search.setPlaceholderText("在当前词书中搜索英文单词")
        tools.addWidget(self.search, 1)
        layout.addLayout(tools)
        self.list = QListWidget()
        self.list.setObjectName("wordbookList")
        self.list.setUniformItemSizes(True)
        layout.addWidget(self.list, 1)
        self.count = QLabel()
        self.count.setObjectName("muted")
        layout.addWidget(self.count)
        source = QLabel("来源：ECDICT 1.0.28 考试标签 · MIT\n词表供学习参考；未命中不代表不在考试范围内。双击单词可查词收录。")
        source.setObjectName("muted")
        source.setWordWrap(True)
        layout.addWidget(source)
        actions = QHBoxLayout()
        actions.addStretch(1)
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        actions.addWidget(close)
        self.lookup = QPushButton("查词收录")
        self.lookup.setObjectName("primary")
        self.lookup.clicked.connect(self._pick)
        actions.addWidget(self.lookup)
        layout.addLayout(actions)
        self.list.itemDoubleClicked.connect(lambda _item: self._pick())
        self.search.returnPressed.connect(self._pick)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(160)
        self._timer.timeout.connect(self._reload)
        self.search.textChanged.connect(lambda: self._timer.start())
        self.book.currentIndexChanged.connect(self._reload)
        self.list.currentRowChanged.connect(lambda row: self.lookup.setEnabled(row >= 0))
        self._reload()

    def _reload(self) -> None:
        self._timer.stop()
        words = self.index.entries(self.book.currentData(), self.search.text())
        self.list.clear()
        self.list.addItems(words)
        if words:
            self.list.setCurrentRow(0)
        self.lookup.setEnabled(bool(words))
        self.count.setText(f"显示 {len(words):,} 词" if self.index.available else "内置词书资源缺失，请重新安装完整包")

    def _pick(self) -> None:
        if self._timer.isActive():
            self._reload()
        if self.list.currentItem() is not None:
            self.selected_word = self.list.currentItem().text()
            self.accept()
