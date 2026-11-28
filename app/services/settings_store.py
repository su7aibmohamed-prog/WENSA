"""Runtime-configurable settings stored in the bot_settings table (override env defaults)."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.enums import ChannelKey
from app.models import BotSetting

DEFAULT_BANNED_WORDS = ["شرموط", "عرص", "منيوك", "قحبة", "كسمك", "fuck", "shit", "bitch"]


async def get_value(session: AsyncSession, key: str) -> str | None:
    row = await session.get(BotSetting, key)
    return row.value if row else None


async def set_value(session: AsyncSession, key: str, value: str) -> None:
    row = await session.get(BotSetting, key)
    if row:
        row.value = value
    else:
        session.add(BotSetting(key=key, value=value))
    await session.flush()


async def delete_value(session: AsyncSession, key: str) -> None:
    row = await session.get(BotSetting, key)
    if row:
        await session.delete(row)
        await session.flush()


def _env_channel(key: ChannelKey) -> str | None:
    s = get_settings()
    return {
        ChannelKey.MAIN: s.main_channel_id,
        ChannelKey.CONFESSIONS: s.confessions_channel_id,
        ChannelKey.OPPORTUNITIES: s.opportunities_channel_id,
        ChannelKey.ENTERTAINMENT: s.entertainment_channel_id,
    }[key]


def parse_chat_id(raw: str | None) -> int | str | None:
    if not raw:
        return None
    raw = raw.strip()
    if raw.lstrip("-").isdigit():
        return int(raw)
    if raw.startswith("@") and len(raw) > 1:
        return raw
    return None


async def get_channel(session: AsyncSession, key: ChannelKey) -> int | str | None:
    override = await get_value(session, f"channel:{key.value}")
    return parse_chat_id(override or _env_channel(key))


async def channel_source(session: AsyncSession, key: ChannelKey) -> str:
    if await get_value(session, f"channel:{key.value}"):
        return "admin"
    return "env" if _env_channel(key) else "none"


async def get_banned_words(session: AsyncSession) -> list[str]:
    raw = await get_value(session, "banned_words")
    if raw is None:
        return list(DEFAULT_BANNED_WORDS)
    return [w.strip() for w in raw.splitlines() if w.strip()]


async def all_values(session: AsyncSession) -> dict[str, str]:
    rows = await session.scalars(select(BotSetting))
    return {r.key: r.value for r in rows}
