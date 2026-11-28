"""Lightweight content moderation applied before anything reaches the human moderation queue."""

import re

from app.core import texts

_URL_RE = re.compile(
    r"(https?://|www\.|t\.me/|telegram\.me/|\b[\w-]+\.(com|net|org|io|me|sd|info|xyz|link|ly)\b)",
    re.IGNORECASE,
)
_MENTION_RE = re.compile(r"(?<!\w)@[A-Za-z0-9_]{4,}")
_PHONE_RE = re.compile(r"(?:\+|00)?\d[\d\s\-().]{7,}\d")
_TASHKEEL_RE = re.compile(r"[ً-ْـ]")
_AR_NORMALIZE = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"})
_EASTERN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def normalize_ar(value: str) -> str:
    value = _TASHKEEL_RE.sub("", value).translate(_AR_NORMALIZE).casefold()
    return re.sub(r"(.)\1{2,}", r"\1", value)  # collapse elongation like "حلوووو"


def contains_banned(value: str, banned: list[str]) -> bool:
    norm = normalize_ar(value)
    return any(normalize_ar(w) in norm for w in banned if w)


def check_anonymous(value: str, banned: list[str]) -> str | None:
    """Return an Arabic error message if the anonymous content is not acceptable, else None."""
    digits = value.translate(_EASTERN_DIGITS)
    if _URL_RE.search(value) or _MENTION_RE.search(value):
        return texts.FILTER_LINKS
    if _PHONE_RE.search(digits):
        return texts.FILTER_PHONE
    if contains_banned(value, banned):
        return texts.FILTER_BANNED_WORDS
    return None


def check_public(value: str, banned: list[str]) -> str | None:
    """For public ads: links/phones allowed only via the controlled contact flow, so block them too."""
    return check_anonymous(value, banned)
