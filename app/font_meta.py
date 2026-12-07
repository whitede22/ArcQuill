"""Font preference validation shared by config and UI, without importing Qt."""
import re


def normalize_english_font(value: object) -> str:
    if not isinstance(value, str):
        return ""
    name = value.strip()
    return name if len(name) <= 100 and re.fullmatch(r"[\w .()\-]+", name) else ""
