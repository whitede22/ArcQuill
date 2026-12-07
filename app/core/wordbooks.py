"""Bundled exam membership, independent of provider output and personal tags."""
from __future__ import annotations
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import sys
import unicodedata

BOOK_IDS = ("cet4", "cet6", "kaoyan")
BOOK_LABELS = {"cet4": "四级", "cet6": "六级", "kaoyan": "考研"}


def normalize(word: str) -> str:
    return unicodedata.normalize("NFKC", word).strip().casefold().replace("’", "'")


@dataclass(frozen=True)
class Membership:
    books: tuple[str, ...]
    headword: str
    inflected: bool = False


class Wordbooks:
    def __init__(self, path: Path) -> None:
        self.available = False
        self.words: dict[str, tuple[str, ...]] = {}
        self.forms: dict[str, str] = {}
        self.source = "ECDICT 1.0.28 · MIT"
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if raw.get("schema_version") != 1:
                return
            for word, books in raw["words"].items():
                if isinstance(word, str) and isinstance(books, list):
                    ids = tuple(key for key in BOOK_IDS if key in books)
                    if ids:
                        self.words[normalize(word)] = ids
            self.forms = {normalize(k): normalize(v) for k, v in raw.get("forms", {}).items()
                          if isinstance(k, str) and isinstance(v, str) and normalize(v) in self.words}
            self.available = bool(self.words)
        except (OSError, ValueError, TypeError, AttributeError, KeyError):
            self.words.clear()
            self.forms.clear()

    def membership(self, word: str) -> Membership:
        key = normalize(word)
        if key in self.words:
            return Membership(self.words[key], key)
        headword = self.forms.get(key, "")
        return Membership(self.words.get(headword, ()), headword or key, bool(headword))

    def entries(self, book: str, query: str = "") -> list[str]:
        needle = normalize(query)
        return sorted(word for word, books in self.words.items() if book in books and needle in word)

    def count(self, book: str) -> int:
        return sum(book in books for books in self.words.values())


@lru_cache(maxsize=1)
def wordbooks() -> Wordbooks:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
    return Wordbooks(base / "assets" / "exam_wordbooks.json")
