"""Original ArcQuill wordmark, selected by theme and scaled in logical pixels."""
from pathlib import Path
import sys
from PySide6.QtGui import QPixmap
from .theme import palette


def brand_pixmap(theme_id: str, height: int = 35) -> QPixmap | None:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    name = "arcquill_wordmark_dark.png" if palette(theme_id).get("dark") else "arcquill_wordmark_light.png"
    pixmap = QPixmap(str(base / "assets" / name))
    if pixmap.isNull() or pixmap.height() <= 0:
        return None
    pixmap.setDevicePixelRatio(pixmap.height() / height)
    return pixmap
