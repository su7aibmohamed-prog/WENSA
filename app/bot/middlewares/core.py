"""Outer update middlewares: throttling -> DB session/transaction -> user registration & ban check."""

from collections.abc import Awaitable, Callable
from typing import Any

import structlog
from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramAPIError
from aiogram.types import TelegramObject, Update
from aiogram.types import User as TgUser
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import texts
from app.core.constants import RATE_LIMITS
from app.services import admins as admin_service
from app.services import users as user_service
from app.services.ratelimit import RateLimiter

Handler = Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]]


async def _reply(event: Update, text: str) -> None:
    try:
        if event.callback_query:
            await event.callback_query.answer(text, show_alert=True)
        elif event.message and event.message.chat.type == "private":
            await event.message.answer(text)
    except TelegramAPIError:
        pass


class ThrottlingMiddleware(BaseMiddleware):
    def __init__(self, limiter: RateLimiter) -> None:
        self.limiter = limiter

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        tg_user: TgUser | None = data.get("event_from_user")
        if tg_user is None or not isinstance(event, Update):
            return await handler(event, data)
        result = await self.limiter.hit("global", tg_user.id)
        if not result.allowed:
            limit, _ = RATE_LIMITS["global"]
            # Callbacks must always be answered; messages get one notice per window (no reply-flooding).
            if event.callback_query or result.count == limit + 1:
                await _reply(event, texts.THROTTLED)
            return None
        return await handler(event, data)


class DbSessionMiddleware(BaseMiddleware):
    """One session per update; commit on success, rollback on error (transaction per update)."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        async with self.session_factory() as session:
            data["session"] = session
            data["session_factory"] = self.session_factory
            try:
                result = await handler(event, data)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise


class UserMiddleware(BaseMiddleware):
    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        tg_user: TgUser | None = data.get("event_from_user")
        session: AsyncSession = data["session"]
        if tg_user is None or tg_user.is_bot:
            return await handler(event, data)
        user, created = await user_service.get_or_create(session, tg_user)
        role = await admin_service.get_role(session, tg_user.id)
        data.update(user=user, user_created=created, role=role)
        structlog.contextvars.bind_contextvars(uid=user.id)
        try:
            if user.is_banned and role is None:
                await session.commit()
                if isinstance(event, Update):
                    await _reply(event, texts.BANNED)
                return None
            return await handler(event, data)
        finally:
            structlog.contextvars.unbind_contextvars("uid")
