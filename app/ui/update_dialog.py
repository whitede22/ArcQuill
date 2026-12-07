"""Manual and startup update flow; downloads never block the Qt event loop."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import threading

from PySide6.QtCore import Signal, QTimer, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton,
    QTextBrowser, QVBoxLayout, QFrame, QMenu, QToolButton,
)

from ..core import self_update, update
from ..version import APP_VERSION
from .workers import submit
from .theme import palette
from .typography import stylesheet


class UpdateDialog(QDialog):
    progress = Signal(int, int)

    def __init__(self, owner, info=None) -> None:
        super().__init__(owner)
        self.owner = owner
        self.info = info
        self.package = None
        self.busy = False
        self.preparing = False
        self.cancelled = threading.Event()
        self.setWindowTitle("ArcQuill · 软件更新")
        self.setObjectName("updateDialog")
        self.resize(800, 540)
        self.setMinimumSize(720, 500)
        self.setStyleSheet(stylesheet(owner.config.get("theme")))
        self._build_ui()
        self._wire_actions()
        if info is None:
            self.busy = True
            self._visual_state("checking")
            submit(update.check, strict=True, include_current=True,
                   on_success=self._checked, on_error=self._error)
        else:
            self._checked(info)

    @staticmethod
    def _label(text, name):
        label = QLabel(text)
        label.setObjectName(name)
        return label

    def _build_rail(self):
        rail = QFrame()
        rail.setObjectName("updateRail")
        rail.setFixedWidth(194)
        layout = QVBoxLayout(rail)
        layout.setContentsMargins(22, 28, 22, 24)
        layout.setSpacing(7)
        layout.addWidget(self._label("ArcQuill", "updateBrand"))
        layout.addWidget(self._label("每一个单词，都是新的发现", "updateEyebrow"))
        layout.addSpacing(30)
        layout.addWidget(self._label("软件更新", "updateNav"))
        layout.addStretch(1)
        layout.addWidget(self._label("当前版本", "updateEyebrow"))
        layout.addWidget(self._label(f"v{APP_VERSION}", "updateRailTitle"))
        layout.addSpacing(16)
        layout.addWidget(self._label("更新来源", "updateEyebrow"))
        layout.addWidget(self._label("GitHub Releases", "updateRailTitle"))
        layout.addSpacing(6)
        layout.addWidget(self._label("正式版 · Windows x64", "updateEyebrow"))
        return rail

    def _build_ui(self):
        self.heading = QLabel(f"当前版本 v{APP_VERSION}")
        self.heading.hide()  # Accessible full version comparison; visible summary is below.
        self.title = self._label("检查更新", "updateTitle")
        self.version = self._label("—", "updateVersion")
        self.badge = self._label("正式版", "updateBadge")
        self.details = self._label("正在获取最新版本信息", "updateSubtext")
        self.details.setWordWrap(True)
        self.notes = QTextBrowser()
        self.notes.setObjectName("updateNotes")
        self.notes.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.notes.setFrameShape(QFrame.Shape.NoFrame)
        self.notes.setOpenExternalLinks(True)
        self.notes.document().setDocumentMargin(0)
        pal = palette(self.owner.config.get("theme"))
        self.notes.document().setDefaultStyleSheet(
            "body { font-family: 'Microsoft YaHei UI'; font-size: 13px; }"
            "h1, h2 { font-size: 16px; margin-top: 8px; margin-bottom: 10px; }"
            "h3 { font-size: 14px; margin-top: 10px; }"
            "p, li { line-height: 150%; margin-top: 4px; margin-bottom: 7px; }"
            f"a {{ color: {pal['accent']}; }}"
        )
        self.status = QLabel("正在检查更新…")
        self.status.setObjectName("updateStatus")
        self.status.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setObjectName("updateProgress")
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        self.transfer = self._label("", "updateSubtext")
        self.action = QPushButton("下载更新")
        self.action.setObjectName("primary")
        self.action.setProperty("updateAction", True)
        self.action.setEnabled(False)
        self.more = QToolButton()
        self.more.setText("更多选项  ···")
        self.more.setObjectName("updateMore")
        self.more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu = QMenu(self)
        self.page = self.menu.addAction("在浏览器查看发布页")
        self.local = self.menu.addAction("从本地更新包安装…")
        self.local.setEnabled(False)
        self.menu.addSeparator()
        self.skip = self.menu.addAction("跳过此版本")
        self.skip.setEnabled(False)
        self.more.setMenu(self.menu)
        self.later = QPushButton("稍后")
        self.later.setObjectName("updateLater")
        self.action.setDefault(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._build_rail())
        self._build_content(layout)

    def _build_content(self, layout):
        content = QVBoxLayout()
        content.setContentsMargins(28, 28, 28, 22)
        content.setSpacing(13)
        content.addWidget(self.title)
        release = QHBoxLayout()
        release.setSpacing(12)
        release.addWidget(self.version)
        release.addWidget(self.badge)
        release.addStretch(1)
        content.addLayout(release)
        content.addWidget(self.details)
        card = QFrame()
        card.setObjectName("updateNotesCard")
        notes = QVBoxLayout(card)
        notes.setContentsMargins(20, 16, 20, 16)
        notes.setSpacing(12)
        notes.addWidget(self._label("更新内容", "updateSectionTitle"))
        notes.addWidget(self.notes, 1)
        content.addWidget(card, 1)
        status_row = QHBoxLayout()
        status_row.addWidget(self.status, 1)
        status_row.addWidget(self.transfer)
        content.addLayout(status_row)
        content.addWidget(self.bar)
        row = QHBoxLayout()
        row.addWidget(self.more)
        row.addStretch(1)
        row.addWidget(self.later)
        row.addWidget(self.action)
        content.addLayout(row)
        layout.addLayout(content, 1)

    def _wire_actions(self):
        self.action.clicked.connect(self._action)
        self.local.triggered.connect(self._choose)
        self.page.triggered.connect(self._page)
        self.skip.triggered.connect(self._skip)
        self.later.clicked.connect(self._cancel_or_close)
        self.progress.connect(self._progress)

    def _visual_state(self, state):
        self.status.setProperty("state", state)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.bar.setVisible(state in ("checking", "downloading", "preparing"))
        self.bar.setRange(0, 0 if state in ("checking", "preparing") else 100)
        if state != "downloading":
            self.transfer.clear()

    def _retry_check(self) -> None:
        self._set_busy("正在重新检查更新…")
        self._visual_state("checking")
        submit(update.check, strict=True, include_current=True,
               on_success=self._checked, on_error=self._error)

    def _checked(self, info) -> None:
        self.busy = False
        self.info = info
        self.action.setText("下载更新")
        self.later.setText("稍后")
        self.later.setEnabled(True)
        if info is None:
            self._visual_state("idle")
            self.title.setText("暂未发现正式版本")
            self.status.setText("没有可用的正式版本。")
            self.action.setText("重新检查")
            self.action.setEnabled(True)
            return
        self.heading.setText(f"当前 v{APP_VERSION} → 最新 v{info.version}")
        self.notes.setMarkdown(info.notes)
        newer = update.is_newer(info.version)
        self._visual_state("available" if newer else "current")
        self.title.setText("有新版本可用" if newer else "已是最新版本")
        self.version.setText(f"v{info.version}")
        self.details.setText(f"完整更新包  ·  {info.size / 1048576:.1f} MiB" if newer else "你正在使用最新正式版，继续安心查词吧。")
        self.status.setText(f"发现新版本，下载大小 {info.size / 1048576:.1f} MiB。" if newer
                            else "当前已是最新版本。")
        frozen = bool(getattr(sys, "frozen", False))
        self.action.setEnabled(newer and frozen and bool(info.sha256))
        self.skip.setEnabled(newer)
        self.local.setEnabled(newer and frozen and bool(info.sha256))
        if not newer:
            self.action.setText("重新检查")
            self.action.setEnabled(True)
        if newer and not frozen:
            self.status.setText("源码运行时请通过 Git 更新；免安装版支持一键更新。")
        elif newer and not info.sha256:
            self.status.setText("发布页缺少更新校验信息，请打开发布页手动下载。")

    def _page(self) -> None:
        from ..version import REPO_URL
        QDesktopServices.openUrl(QUrl(self.info.url if self.info else REPO_URL + "/releases/latest"))

    def _skip(self) -> None:
        if self.info:
            from ..config import save_config
            self.owner.config["skip_update_version"] = self.info.version
            save_config(self.owner.config)
            self.owner.update_label.hide()
        self.accept()

    def _set_busy(self, text: str) -> None:
        self._visual_state("preparing" if self.preparing else "downloading")
        self.busy = True
        self.cancelled.clear()
        self.action.setEnabled(False)
        self.local.setEnabled(False)
        self.skip.setEnabled(False)
        self.later.setText("取消下载" if not self.preparing else "正在准备…")
        self.later.setEnabled(not self.preparing)
        self.status.setText(text)

    def _action(self) -> None:
        if self.busy:
            return
        if not self.info or not update.is_newer(self.info.version):
            self._retry_check()
            return
        if self.package is not None:
            if not self.owner._can_install_update():
                self.status.setText("请等待当前任务结束并保存编辑后，再安装更新。")
                return
            self.preparing = True
            self._set_busy("正在准备更新，旧程序将被保留用于恢复…")
            submit(self_update.prepare, self.package, self.info.version,
                   Path(sys.executable).parent, os.getpid(),
                   expected_sha=self.info.sha256,
                   on_success=self._prepared, on_error=self._error)
        else:
            self._set_busy("正在下载更新，可以继续等待或取消…")
            cache = Path(sys.executable).parent.parent / ".ArcQuill-downloads"
            submit(self_update.download, self.info, cache, self.cancelled,
                   lambda done, total: self.progress.emit(done, total),
                   on_success=self._downloaded, on_error=self._error)

    def _choose(self) -> None:
        if not self.info:
            return
        filename, _ = QFileDialog.getOpenFileName(self, "选择最新正式版完整包", "", "更新包 (*.zip)")
        if filename:
            self._set_busy("正在核对本地更新包…")
            submit(self._verify_local, Path(filename), self.info,
                   on_success=self._downloaded, on_error=self._error)

    @staticmethod
    def _verify_local(path, info):
        if path.stat().st_size != info.size or self_update.digest(path) != info.sha256:
            raise self_update.UpdateError("所选文件与最新正式版的校验值不一致")
        self_update.validate_archive(path, info.version)
        return path

    def _downloaded(self, path) -> None:
        self._visual_state("ready")
        self.title.setText("更新已准备就绪")
        self.busy = False
        self.package = Path(path)
        self.bar.setValue(100)
        self.status.setText("校验通过，重启即可完成更新。")
        self.action.setText("重启并更新")
        self.action.setEnabled(True)
        self.later.setText("稍后")
        self.later.setEnabled(True)

    def _prepared(self, job) -> None:
        self.busy = False
        self.preparing = False
        self.later.setEnabled(True)
        self.later.setText("稍后")
        if self.cancelled.is_set():
            self._error("已取消安装，原程序未修改", "update")
            return
        self.status.setText("更新已准备好，正在保存并退出…")
        QTimer.singleShot(0, self, lambda: self.owner._install_update(job, self))

    def _error(self, message: str, _kind: str) -> None:
        self._visual_state("error")
        self.title.setText("更新暂未完成")
        self.busy = False
        self.preparing = False
        self.status.setText(message + "。可以重试，或打开发布页。")
        self.later.setEnabled(True)
        self.later.setText("关闭")
        if self.info is None or not update.is_newer(self.info.version):
            self.action.setText("重新检查")
        self.action.setEnabled(self.info is None or not update.is_newer(self.info.version)
                               or bool(getattr(sys, "frozen", False)))

    def _progress(self, done: int, total: int) -> None:
        self._visual_state("downloading")
        self.bar.setValue(int(done * 100 / max(total, 1)))
        self.status.setText(f"正在下载更新  ·  {self.bar.value()}%")
        self.transfer.setText(f"{done / 1048576:.1f} / {total / 1048576:.1f} MiB")

    def _cancel_or_close(self) -> None:
        if self.busy:
            self.cancelled.set()
            self.status.setText("正在取消；准备任务结束后将保留原程序。")
        else:
            self.accept()

    def reject(self) -> None:
        if self.busy:
            self._cancel_or_close()
            return
        super().reject()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.busy:
            self.cancelled.set()
            event.ignore()
            return
        super().closeEvent(event)
