import hashlib
import html
import re
import secrets
import string

_WS_RE = re.compile(r"\s+")


def esc(value: object) -> str:
    """Escape any user-provided value for Telegram HTML parse mode."""
    return html.escape(str(value), quote=False) if value is not None else ""


def truncate(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def normalize(value: str) -> str:
    return _WS_RE.sub(" ", value).strip()


def content_hash(value: str) -> str:
    return hashlib.sha256(normalize(value).casefold().encode()).hexdigest()


def gen_code(length: int = 8) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def display_name(first: str | None, last: str | None) -> str:
    name = " ".join(p for p in (first, last) if p)
    return truncate(normalize(name) or "زول ونسة", 128)
