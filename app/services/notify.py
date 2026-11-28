"""Safe direct messaging to users with Telegram error handling."""

import asyncio

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardMarkup
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.logging import get_logger
from app.models import User

log = get_logger(__name__)


async def send(bot: Bot, chat_id: int, text: str, markup: InlineKeyboardMarkup | None = None, retries: int = 2) -> str:
    """Returns 'ok', 'blocked' or 'failed'. Never raises."""
    for _ in range(retries + 1):
        try:
            await bot.send_message(chat_id, text, reply_markup=markup, disable_web_page_preview=True)
            return "ok"
        except TelegramRetryAfter as e:
            await asyncio.sleep(min(e.retry_after, 30))
        except TelegramForbiddenError:
            return "blocked"
        except TelegramAPIError as e:
            log.warning("notify.failed", error=type(e).__name__)
            return "failed"
    return "failed"


async def mark_blocked(session: AsyncSession, telegram_id: int) -> None:
    await session.execute(update(User).where(User.telegram_id == telegram_id).values(blocked_bot=True))


async def send_and_track(
    bot: Bot, session_factory: async_sessionmaker[AsyncSession], chat_id: int, text: str,
    markup: InlineKeyboardMarkup | None = None,
) -> str:
    result = await send(bot, chat_id, text, markup)
    if result == "blocked":
        async with session_factory() as s:
            await mark_blocked(s, chat_id)
            await s.commit()
    return result
