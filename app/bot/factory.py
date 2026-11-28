"""Dispatcher assembly. Router order matters: commands first, forms, sections, admin, fallbacks last."""

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.base import BaseEventIsolation, BaseStorage
from aiogram.fsm.storage.memory import MemoryStorage, SimpleEventIsolation
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.admin import content as admin_content
from app.admin import moderation as admin_moderation
from app.admin import panel as admin_panel
from app.admin import quizzes as admin_quizzes
from app.admin import users as admin_users
from app.bot import forms
from app.bot.handlers import (
    challenges,
    community,
    confessions,
    culture,
    directory,
    fallback,
    lounge,
    market,
    opportunities,
    points,
    profile,
    reports,
    start,
)
from app.bot.middlewares.core import DbSessionMiddleware, ThrottlingMiddleware, UserMiddleware
from app.bot.runtime import set_session_factory
from app.services.ratelimit import RateLimiter


def create_bot(token: str, session=None) -> Bot:  # type: ignore[no-untyped-def]
    return Bot(token=token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))


def create_dispatcher(
    session_factory: async_sessionmaker[AsyncSession],
    limiter: RateLimiter,
    storage: BaseStorage | None = None,
    events_isolation: BaseEventIsolation | None = None,
) -> Dispatcher:
    set_session_factory(session_factory)
    # Event isolation serialises updates per user/chat: without it, two quick taps run concurrently
    # and can race on FSM state (e.g. one handler clearing data the other just wrote).
    dp = Dispatcher(storage=storage or MemoryStorage(), events_isolation=events_isolation or SimpleEventIsolation())
    dp["limiter"] = limiter

    # Private chats only: the bot ignores group/supergroup chatter (channel-post report buttons still work).
    dp.message.filter(F.chat.type == "private")

    dp.update.outer_middleware(ThrottlingMiddleware(limiter))
    dp.update.outer_middleware(DbSessionMiddleware(session_factory))
    dp.update.outer_middleware(UserMiddleware())

    dp.include_router(fallback.errors_router)
    dp.include_router(start.router)
    dp.include_router(forms.router)
    for module in (confessions, lounge, challenges, opportunities, market, culture, community, directory, profile, points, reports):
        dp.include_router(module.router)
    for admin_module in (admin_panel, admin_moderation, admin_users, admin_content, admin_quizzes):
        dp.include_router(admin_module.router)
    dp.include_router(fallback.router)
    return dp
