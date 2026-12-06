"""Manual and startup update flow; downloads never block the Qt event loop."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import threading

from PySide6.QtCore import Signal, QTimer
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton,
    QTextBrowser, QVBoxLayout,
)

from ..core import self_update, update
from ..version import APP_VERSION
from .workers import submit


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
        self.setWindowTitle("ArcQuill 更新")
        self.resize(570, 460)
        self.heading = QLabel(f"当前版本 v{APP_VERSION}")
        self.notes = QTextBrowser()
        self.notes.setOpenExternalLinks(True)
        self.status = QLabel("正在检查更新…")
        self.status.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.action = QPushButton("下载更新")
        self.action.setEnabled(False)
        self.local = QPushButton("选择更新包")
        self.local.setEnabled(False)
        self.page = QPushButton("打开发布页")
        self.skip = QPushButton("跳过此版本")
        self.skip.setEnabled(False)
        self.later = QPushButton("稍后")
        layout = QVBoxLayout(self)
        for widget in (self.heading, self.notes, self.status, self.bar):
            layout.addWidget(widget)
        row = QHBoxLayout()
        for button in (self.page, self.local, self.skip, self.later, self.action):
            row.addWidget(button)
        layout.addLayout(row)
        self.action.clicked.connect(self._action)
        self.local.clicked.connect(self._choose)
        self.page.clicked.connect(self._page)
        self.skip.clicked.connect(self._skip)
        self.later.clicked.connect(self._cancel_or_close)
        self.progress.connect(self._progress)
        if info is None:
            self.busy = True
            submit(update.check, strict=True, include_current=True,
                   on_success=self._checked, on_error=self._error)
        else:
            self._checked(info)

    def _retry_check(self) -> None:
        self._set_busy("正在重新检查更新…")
        submit(update.check, strict=True, include_current=True,
               on_success=self._checked, on_error=self._error)

    def _checked(self, info) -> None:
        self.busy = False
        self.info = info
        self.action.setText("下载更新")
        self.later.setText("稍后")
        self.later.setEnabled(True)
        if info is None:
            self.status.setText("没有可用的正式版本。")
            return
        self.heading.setText(f"当前 v{APP_VERSION} → 最新 v{info.version}")
        self.notes.setMarkdown(info.notes)
        newer = update.is_newer(info.version)
        self.status.setText(f"发现新版本，下载大小 {info.size / 1048576:.1f} MiB。" if newer
                            else "当前已是最新版本。")
        frozen = bool(getattr(sys, "frozen", False))
        self.action.setEnabled(newer and frozen and bool(info.sha256))
        self.skip.setEnabled(newer)
        self.local.setEnabled(newer and frozen and bool(info.sha256))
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
        if not self.info:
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
        self.busy = False
        self.package = Path(path)
        self.bar.setValue(100)
        self.status.setText("更新包校验通过。点击重启并更新，当前版本会保留作为备份。")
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
        self.busy = False
        self.preparing = False
        self.status.setText(message + "。可以重试，或打开发布页。")
        self.later.setEnabled(True)
        self.later.setText("关闭")
        if self.info is None:
            self.action.setText("重新检查")
        self.action.setEnabled(self.info is None or bool(getattr(sys, "frozen", False)))

    def _progress(self, done: int, total: int) -> None:
        self.bar.setValue(int(done * 100 / max(total, 1)))
        self.status.setText(f"已下载 {done / 1048576:.1f} / {total / 1048576:.1f} MiB")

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
