"""Apply one English-font preference to the app and all self-styled dialogs."""
from PySide6.QtWidgets import QApplication
from ..font_meta import normalize_english_font
from .theme import THEME_DEFAULT, stylesheet as theme_stylesheet

_PROPERTY = "arcquillEnglishFont"


def english_font() -> str:
    app = QApplication.instance()
    return normalize_english_font(app.property(_PROPERTY)) if app else ""


def set_english_font(value: object) -> str:
    family = normalize_english_font(value)
    app = QApplication.instance()
    if app:
        app.setProperty(_PROPERTY, family)
    return family


def stylesheet(theme_id: object = THEME_DEFAULT) -> str:
    return theme_stylesheet(theme_id, english_font())
