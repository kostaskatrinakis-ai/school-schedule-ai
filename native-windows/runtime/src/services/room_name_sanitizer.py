from __future__ import annotations

import re
import unicodedata
from typing import Optional


def _normalize_text(text: str) -> str:
    raw = (text or "").strip().lower()
    decomposed = unicodedata.normalize("NFD", raw)
    no_diacritics = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", no_diacritics)


_TRAILING_FILLERS = {
    "στο",
    "στη",
    "στην",
    "στον",
    "στους",
    "στις",
    "με",
    "για",
    "μονο",
    "μόνο",
    "αποκλειστικα",
    "αποκλειστικά",
}
_TRAILING_FILLERS_NORMALIZED = {_normalize_text(token) for token in _TRAILING_FILLERS}


def sanitize_room_name(value: Optional[str]) -> Optional[str]:
    cleaned = re.sub(r"\s+", " ", str(value or "")).strip(" ,.;:")
    if not cleaned:
        return None
    tokens = cleaned.split()
    while tokens and _normalize_text(tokens[-1]) in _TRAILING_FILLERS_NORMALIZED:
        tokens.pop()
    cleaned = " ".join(tokens).strip(" ,.;:")
    return cleaned or None
