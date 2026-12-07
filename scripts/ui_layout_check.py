"""Exercise the native workspace with an isolated database and real Qt events."""
from __future__ import annotations
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="arcquill-workspace-") as stage:
        os.environ["QUILL_HOME"] = stage
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QFontDatabase
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication, QLabel
        from app.config import DEFAULT_CONFIG
        from app.core.db import connect, init_db
        from app.core.dictionary import DictionaryService
        from app.core.models import Collocation, Entry, Synonym
        from app.core.repository import Repository
        from app.providers.mock import MockProvider
        from app.providers.prompts import PROMPT_VERSION
        from app.ui.main_window import MainWindow, PAGE_REVIEW, PAGE_STATS, PAGE_WORDS, MODE_PHRASES
        from app.ui.settings import SettingsDialog
        from app.ui.theme import THEME_IDS
        application = QApplication.instance() or QApplication([])
        for font in ("msyh.ttc", "segoeui.ttf", "georgia.ttf"):
            font_path = Path("C:/Windows/Fonts") / font
            if font_path.exists():
                QFontDatabase.addApplicationFont(str(font_path))
        conn = connect(Path(stage) / "words.db")
        init_db(conn)
        repo = Repository(conn)
        examples = [
            ("nuance", "n.", "细微差别；微妙之处", "A slight difference in meaning or feeling.", "Every language has its own nuances.", "每种语言都有自己的微妙之处。", "subtlety", "微妙之处", "a subtle nuance"),
            ("ephemeral", "adj.", "短暂的；转瞬即逝的", "Lasting for only a short time.", "The beauty of the evening light was ephemeral.", "暮色的美转瞬即逝。", "fleeting", "转瞬即逝的", "ephemeral beauty"),
            ("resilience", "n.", "韧性；恢复力", "The ability to recover after difficulties.", "Her resilience helped her begin again.", "她的韧性帮助她重新出发。", "strength", "力量", "build resilience"),
            ("serendipity", "n.", "意外发现美好事物的幸运；机缘巧合", "Finding pleasant or valuable things by chance.", "Some of the best discoveries are moments of serendipity.", "一些最美好的发现，都源于不期而遇的幸运。", "chance", "偶然；机遇", "a moment of serendipity"),
        ]
        for word, pos, zh, en, example, translation, synonym, gloss, collocation in examples:
            repo.upsert(Entry(lemma=word, pos=pos, definition_zh=zh, definition_en=en,
                              example=example, example_zh=translation,
                              synonyms=[Synonym(synonym, gloss)],
                              collocations=[Collocation(collocation)],
                              notes="记下遇见这个词时的感受。", tags="阅读 表达积累",
                              prompt_version=PROMPT_VERSION, source="mock"))
        capture = os.environ.get("ARCQUILL_UI_CAPTURE")
        if capture:
            Path(capture).mkdir(parents=True, exist_ok=True)
        count = 0
        def check(condition, label):
            nonlocal count
            assert condition, label
            count += 1
            print("PASS", label)
        def snap(widget, name):
            application.processEvents()
            if capture:
                widget.grab().save(str(Path(capture) / name))
        with patch.object(MainWindow, "_setup_tray"), patch.object(MainWindow, "_maybe_show_first_run"), patch.object(MainWindow, "_restore_state"):
            window = MainWindow(repo, DictionaryService(repo, MockProvider()), dict(DEFAULT_CONFIG, provider="mock", tray_enabled=False, check_updates=False))
            window.resize(1400, 950)
            window.show()
            application.processEvents()
            window.list.setCurrentRow(0)
            application.processEvents()
            check(window.page_subtitle.text() == "Keep the words you find", "English subtitle has no period")
            check(any(x.text() == "made by whitede22" for x in window.findChildren(QLabel)), "author credit present")
            snap(window, "01-原生词库-浅色.png")
            window.btn_reading_view.click()
            check(not window.splitter.widget(0).isVisible() and window.content.isVisible(), "reading view expands detail")
            snap(window, "02-原生阅读视图.png")
            window.btn_reading_view.click()
            entry_id = window.detail._entry.id
            window.detail._note_edit.setPlainText("kept across navigation")
            window.btn_page_review.click()
            check(repo.get_by_id(entry_id).notes == "kept across navigation", "pending notes saved before review")
            session = window.review
            before = session.graded
            session.setFocus()
            QTest.keyClick(session, Qt.Key.Key_1)
            check(session.graded == before, "grade shortcuts cannot skip unrevealed cards")
            QTest.keyClick(session, Qt.Key.Key_Space)
            check(session.revealed, "Space reveals answer")
            snap(window, "03-原生复习.png")
            reviewed_id = session.current_entry.id
            QTest.keyClick(session, Qt.Key.Key_3)
            check(session.graded == before + 1 and not session.revealed, "one key grades exactly one card")
            check(repo.get_by_id(reviewed_id).review_count == 1, "keyboard grade persisted")
            window.btn_page_stats.click()
            check(window.review is None and not window.splitter.widget(0).isVisible(), "leaving review releases session and hides list")
            window.btn_page_words.click()
            check(window.splitter.widget(0).isVisible(), "returning restores vocabulary list")
            window.resize(850, 700)
            application.processEvents()
            check(window.btn_list_toggle.isVisible() and not window.splitter.widget(0).isVisible(), "compact layout starts with detail")
            window.btn_list_toggle.click()
            check(window.splitter.widget(0).isVisible() and not window.content.isVisible(), "compact list can be opened")
            window.list.setCurrentRow(1)
            application.processEvents()
            check(window.content.isVisible() and not window.splitter.widget(0).isVisible(), "compact selection returns to detail")
            snap(window, "07-原生窄窗口.png")
            window._focus_filter()
            application.processEvents()
            check(window.filter.isVisible() and window.filter.hasFocus(), "Ctrl+F target is visible in compact layout")
            window._focus_lookup()
            application.processEvents()
            check(window.input.isVisible() and window.input.hasFocus(), "lookup focus restores the workspace")
            for width in (760, 1000, 1400):
                window.resize(width, 800)
                application.processEvents()
                check(window.width() == width and window.content.geometry().right() <= window.splitter.width(), f"layout fits {width}px")
            window.resize(1400, 950)
            for theme in THEME_IDS:
                window._apply_theme(theme)
                application.processEvents()
                check(not window.brand.pixmap().isNull(), f"original wordmark in {theme}")
            snap(window, "06-原生词库-深色.png")
            window._apply_theme("ink")
            dialog = SettingsDialog(window.config, "", window)
            dialog.show()
            application.processEvents()
            check(dialog.category_stack.count() == 6, "six settings categories")
            dialog.category_nav.setCurrentRow(dialog._category_indices["外观"])
            snap(dialog, "04-原生设置-浅色.png")
            dialog.category_nav.setCurrentRow(dialog._category_indices["软件更新"])
            check(dialog.check_updates_now.isVisible(), "manual update reachable in update category")
            dialog.reject()
            window._apply_theme("night")
            dialog = SettingsDialog(dict(window.config, theme="night"), "", window)
            dialog.show()
            dialog.category_nav.setCurrentRow(dialog._category_indices["外观"])
            snap(dialog, "05-原生设置-深色.png")
            dialog.reject()
            window.hide()
            window._teardown_review()
            window.deleteLater()
            application.processEvents()
        conn.close()
        print(f"Workspace: {count} checks passed")


if __name__ == "__main__":
    main()
