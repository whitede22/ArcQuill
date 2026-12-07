"""Desktop workspace: persistent navigation and a three-column vocabulary page."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPointF, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from .theme import palette
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget


class _NavigationFeedback(QObject):
    def eventFilter(self, button, event):
        if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave, QEvent.Type.EnabledChange):
            hover = event.type() == QEvent.Type.Enter or (
                event.type() == QEvent.Type.EnabledChange and button.underMouse()
            )
            button.setIcon(button._nav_hover_icon if hover and button.isEnabled() else button._nav_normal_icon)
        return super().eventFilter(button, event)


def build_shell(window, root: QVBoxLayout) -> None:
    shell = QHBoxLayout()
    shell.setContentsMargins(0, 0, 0, 0)
    shell.setSpacing(0)
    rail = QFrame()
    rail.setObjectName("navigationRail")
    window.navigation_rail = rail
    rail.setFixedWidth(190)
    nav = QVBoxLayout(rail)
    nav.setContentsMargins(15, 27, 15, 18)
    nav.setSpacing(10)
    nav.addWidget(window.brand)
    nav.addSpacing(22)
    lookup = QPushButton("查词")
    lookup.setObjectName("navigationLookup")
    lookup.setMinimumHeight(44)
    lookup.clicked.connect(window._focus_lookup)
    nav.addWidget(lookup)
    window.btn_wordbooks = QPushButton("词书")
    window.btn_wordbooks.setObjectName("navigationLookup")
    window.btn_wordbooks.setMinimumHeight(44)
    window.btn_wordbooks.clicked.connect(window._open_wordbooks)
    nav.addWidget(window.btn_wordbooks)
    nav.addWidget(window._build_page_bar())
    window._navigation_buttons = [(lookup, "lookup"), (window.btn_page_words, "words"),
                                  (window.btn_page_review, "review"), (window.btn_page_stats, "stats"),
                                  (window.btn_settings, "settings"), (window.btn_wordbooks, "words")]
    refresh_navigation_icons(window)
    nav.addStretch(1)
    nav.addWidget(window.btn_settings)
    window.btn_settings.setMinimumHeight(42)
    local = QLabel("本地词库")
    local.setObjectName("creditText")
    nav.addSpacing(12)
    nav.addWidget(local)
    shell.addWidget(rail)

    workspace = QWidget()
    workspace.setObjectName("workspace")
    body = QVBoxLayout(workspace)
    body.setContentsMargins(0, 0, 0, 0)
    body.setSpacing(0)
    header = QFrame()
    header.setObjectName("workspaceHeader")
    head = QHBoxLayout(header)
    head.setContentsMargins(30, 21, 30, 21)
    titles = QVBoxLayout()
    titles.setSpacing(6)
    window.page_title = QLabel("我的词库")
    window.page_title.setObjectName("workspaceTitle")
    window.page_subtitle = QLabel("Keep the words you find")
    window.page_subtitle.setObjectName("workspaceSubtitle")
    titles.addWidget(window.page_title)
    titles.addWidget(window.page_subtitle)
    head.addLayout(titles, 1)
    window.btn_list_toggle = QPushButton("词条列表")
    window.btn_list_toggle.setObjectName("bare")
    window.btn_list_toggle.clicked.connect(window._toggle_word_list)
    window.btn_list_toggle.hide()
    head.addWidget(window.btn_list_toggle)
    window.btn_reading_view = QPushButton("阅读视图")
    window.btn_reading_view.setObjectName("bare")
    window.btn_reading_view.clicked.connect(window._toggle_reading_view)
    head.addWidget(window.btn_reading_view)
    window.btn_add_word = QPushButton("＋ 查词收录")
    window.btn_add_word.setObjectName("primary")
    window.btn_add_word.clicked.connect(window._focus_lookup)
    head.addWidget(window.btn_add_word)
    body.addWidget(header)
    body.addWidget(window.lookup_bar)
    window.context_panel = window._build_context_panel()
    body.addWidget(window.context_panel)
    body.addWidget(window._build_splitter(), 1)
    shell.addWidget(workspace, 1)
    root.addLayout(shell, 1)


def refresh_navigation_icons(window) -> None:
    if not hasattr(window, "_navigation_feedback"):
        window._navigation_feedback = _NavigationFeedback(window)
    for button, name in getattr(window, "_navigation_buttons", []):
        image = QPixmap(48, 48)
        image.fill(Qt.GlobalColor.transparent)
        image.setDevicePixelRatio(2)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(str(palette(window._theme)["text2"])), 1.5))
        def line(points):
            painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in points]))
        if name == "lookup":
            painter.drawEllipse(QPointF(10, 10), 6, 6)
            line([(15, 15), (21, 21)])
        elif name == "words":
            line([(3, 4), (9, 4), (12, 6), (15, 4), (21, 4), (21, 20), (15, 20), (12, 22), (9, 20), (3, 20), (3, 4)])
            line([(12, 6), (12, 22)])
        elif name == "review":
            painter.drawEllipse(QPointF(12, 12), 8, 8)
            line([(12, 7), (12, 12), (16, 14)])
            line([(3, 3), (3, 9), (8, 9)])
        elif name == "stats":
            line([(4, 3), (4, 21), (22, 21)])
            for x, y in ((8, 13), (13, 9), (18, 5)):
                line([(x, 18), (x, y)])
        else:
            painter.drawEllipse(QPointF(12, 12), 7, 7)
            painter.drawEllipse(QPointF(12, 12), 2.5, 2.5)
            for points in ([(12, 2), (12, 5)], [(12, 19), (12, 22)], [(2, 12), (5, 12)], [(19, 12), (22, 12)]):
                line(points)
        painter.end()
        colors = palette(window._theme)
        icon = QIcon()
        for mode, state, token in (
            (QIcon.Mode.Normal, QIcon.State.Off, "text2"),
            (QIcon.Mode.Normal, QIcon.State.On, "accent"),
            (QIcon.Mode.Active, QIcon.State.Off, "on_accent"),
            (QIcon.Mode.Active, QIcon.State.On, "on_accent"),
            (QIcon.Mode.Disabled, QIcon.State.Off, "text3"),
        ):
            tinted = image.copy()
            tint = QPainter(tinted)
            tint.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            tint.fillRect(tinted.rect(), QColor(str(colors[token])))
            tint.end()
            icon.addPixmap(tinted, mode, state)
            if mode == QIcon.Mode.Active and state == QIcon.State.Off:
                hover_icon = QIcon(tinted)
        button._nav_normal_icon = icon
        button._nav_hover_icon = hover_icon
        button.installEventFilter(window._navigation_feedback)
        button.setIcon(hover_icon if button.underMouse() else icon)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setIconSize(QSize(18, 18))
