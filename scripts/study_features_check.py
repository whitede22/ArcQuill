"""Regression checks for bundled wordbooks, English typography, and welcome layout."""
from __future__ import annotations
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class WordbooksCheck(unittest.TestCase):
    def test_three_books_and_counts(self):
        from app.core.wordbooks import wordbooks
        index = wordbooks()
        self.assertTrue(index.available)
        self.assertEqual([index.count(k) for k in ("cet4", "cet6", "kaoyan")], [3849, 5407, 4801])

    def test_exact_case_and_multiple_books(self):
        from app.core.wordbooks import wordbooks
        self.assertEqual(wordbooks().membership(" ABANDON ").books, ("cet4", "cet6", "kaoyan"))

    def test_dictionary_inflection_is_identified(self):
        from app.core.wordbooks import wordbooks
        match = wordbooks().membership("abilities")
        self.assertEqual(match.headword, "ability")
        self.assertTrue(match.inflected)
        self.assertEqual(match.books, ("cet4", "kaoyan"))

    def test_no_inferred_exam_membership(self):
        from app.core.wordbooks import wordbooks
        self.assertEqual(wordbooks().membership("serendipity").books, ())
        self.assertEqual(wordbooks().membership("made-up-probe-word").books, ())

    def test_lists_are_independent_and_filterable(self):
        from app.core.wordbooks import wordbooks
        self.assertEqual(wordbooks().entries("cet6", "ABANDON"), ["abandon"])
        self.assertNotIn("ability", wordbooks().entries("cet6"))
        self.assertEqual(wordbooks().entries("unknown"), [])

    def test_missing_or_invalid_index_is_nonfatal(self):
        from app.core.wordbooks import Wordbooks
        with tempfile.TemporaryDirectory(prefix="arcquill-study-") as stage:
            p = Path(stage) / "index.json"
            self.assertFalse(Wordbooks(p).available)
            p.write_text('{"schema_version":1,"words":null}', encoding="utf-8")
            self.assertFalse(Wordbooks(p).available)

    def test_index_agrees_with_bundled_dictionary(self):
        import sqlite3
        from app.core.wordbooks import wordbooks
        c = sqlite3.connect(f"file:{ROOT.as_posix()}/assets/offline_dict.db?mode=ro", uri=True)
        try:
            for book, tag in (("cet4", "cet4"), ("cet6", "cet6"), ("kaoyan", "ky")):
                expected = {w.casefold() for w, tags in c.execute("SELECT word,tag FROM dict WHERE tag != ''") if tag in tags.split()}
                self.assertEqual(set(wordbooks().entries(book)), expected)
        finally:
            c.close()

    def test_font_config_is_persistent_and_sanitized(self):
        from app import config
        from app.font_meta import normalize_english_font
        self.assertEqual(normalize_english_font('Arial"; color: red;'), "")
        self.assertEqual(normalize_english_font(" Georgia "), "Georgia")
        self.assertEqual(normalize_english_font(None), "")
        with tempfile.TemporaryDirectory(prefix="arcquill-study-") as stage:
            with patch.object(config, "CONFIG_PATH", Path(stage) / "config.json"):
                config.save_config(dict(config.DEFAULT_CONFIG, english_font="Times New Roman"))
                self.assertEqual(config.load_config()["english_font"], "Times New Roman")
                config.save_config(dict(config.DEFAULT_CONFIG, english_font='"} bad'))
                self.assertEqual(config.load_config()["english_font"], "")


class StudyUiCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QFontDatabase
        cls.app = QApplication.instance() or QApplication([])
        for name in ("msyh.ttc", "segoeui.ttf", "georgia.ttf", "arial.ttf", "times.ttf"):
            font = Path("C:/Windows/Fonts") / name
            if font.exists():
                QFontDatabase.addApplicationFont(str(font))

    def setUp(self):
        from app.ui.typography import set_english_font, stylesheet
        set_english_font("")
        self.app.setStyleSheet(stylesheet("ink"))

    def tearDown(self):
        from app.ui.typography import set_english_font
        set_english_font("")
        for widget in self.app.topLevelWidgets():
            widget.hide()
            widget.deleteLater()
        self.app.processEvents()

    def test_lookup_badges_are_separate_from_personal_tags(self):
        from app.core.models import Entry
        from app.ui.widgets import EntryDetail
        detail = EntryDetail()
        detail.show_entry(Entry(lemma="abandon", tags="个人标签"))
        self.assertEqual([x.text() for x in detail._exam_badges], ["四级 CET-4", "六级 CET-6", "考研"])
        self.assertEqual(detail._tag_edit.text(), "个人标签")
        detail.show_entry(Entry(lemma="serendipity"))
        self.assertEqual(detail._exam_badges, [])
        detail.show_entry(None)
        self.assertIsNone(detail._exam_membership)

    def test_fast_wordbook_search_selects_current_result(self):
        from app.ui.wordbook_dialog import WordbookDialog
        dialog = WordbookDialog("ink")
        dialog.search.setText("abandon")
        dialog._pick()
        self.assertEqual(dialog.selected_word, "abandon")
        self.assertEqual(dialog.result(), 1)

    def test_empty_book_search_cannot_lookup(self):
        from app.ui.wordbook_dialog import WordbookDialog
        dialog = WordbookDialog("ink")
        dialog.search.setText("nonexistent-probe-word")
        dialog._reload()
        dialog._pick()
        self.assertFalse(dialog.lookup.isEnabled())
        self.assertEqual(dialog.selected_word, "")

    def test_font_preview_and_cancel_restore(self):
        from app.config import DEFAULT_CONFIG
        from app.ui.settings import SettingsDialog
        from app.ui.typography import english_font, set_english_font, stylesheet
        set_english_font("Georgia")
        dialog = SettingsDialog(dict(DEFAULT_CONFIG, provider="mock", english_font="Georgia"), "")
        index = dialog.english_font_picker.findData("Arial")
        self.assertGreaterEqual(index, 0)
        dialog.english_font_picker.setCurrentIndex(index)
        self.assertEqual(english_font(), "Arial")
        self.assertIn('font-family: "Arial"', stylesheet("ink"))
        self.assertNotIn('font-family: "Georgia"', stylesheet("ink"))
        dialog.reject()
        self.assertEqual(english_font(), "Georgia")

    def test_font_save_and_self_styled_dialog(self):
        from app.config import DEFAULT_CONFIG
        from app.ui.settings import SettingsDialog
        from app.ui.onboarding import OnboardingDialog
        from app.ui.typography import english_font
        dialog = SettingsDialog(dict(DEFAULT_CONFIG, provider="mock"), "")
        dialog.english_font_picker.setCurrentIndex(dialog.english_font_picker.findData("Arial"))
        with patch("app.ui.settings.save_api_key"):
            dialog._on_save()
        self.assertEqual(dialog.result_config()["english_font"], "Arial")
        self.assertEqual(english_font(), "Arial")
        welcome = OnboardingDialog("ink")
        self.assertIn('font-family: "Arial"', welcome.styleSheet())

    def test_welcome_controls_fit_six_themes(self):
        from PySide6.QtWidgets import QPushButton
        from app.ui.onboarding import OnboardingDialog
        from app.ui.theme import THEME_IDS
        for theme in THEME_IDS:
            dialog = OnboardingDialog(theme)
            dialog.resize(760, 560)
            dialog.show()
            self.app.processEvents()
            self.assertEqual(dialog.width(), 760)
            self.assertLessEqual(dialog.height(), 560)
            for button in dialog.findChildren(QPushButton):
                if button.isVisible():
                    point = button.mapTo(dialog, button.rect().bottomRight())
                    self.assertLess(point.x(), dialog.width())
                    self.assertLess(point.y(), dialog.height())
            dialog.hide()
            dialog.deleteLater()


def main():
    with tempfile.TemporaryDirectory(prefix="arcquill-study-") as stage:
        os.environ["QUILL_HOME"] = stage
        unittest.main()


if __name__ == "__main__":
    main()
