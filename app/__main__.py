"""Entrypoint: `python -m app`."""

import asyncio
import os
import signal

from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.fsm.storage.redis import DefaultKeyBuilder, RedisStorage
from aiogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault, User
from redis.asyncio import Redis

from app.bot.factory import create_bot, create_dispatcher
from app.core.config import get_settings
from app.core.logging import get_logger, setup_logging
from app.database.session import create_engine, create_session_factory
from app.services import admins as admin_service
from app.services.ratelimit import RateLimiter
from app.services.scheduler import build_scheduler
from app.services.seed import seed_reference_data

log = get_logger("wensa")

USER_COMMANDS = [
    BotCommand(command="start", description="القائمة الرئيسية"),
    BotCommand(command="profile", description="حسابي"),
    BotCommand(command="points", description="نقاطي"),
    BotCommand(command="help", description="مساعدة"),
    BotCommand(command="cancel", description="إلغاء العملية الحالية"),
]


async def _set_commands(bot: Bot, staff_ids: list[int]) -> None:
    await bot.set_my_commands(USER_COMMANDS, scope=BotCommandScopeDefault())
    staff_cmds = USER_COMMANDS + [BotCommand(command="admin", description="لوحة الإدارة")]
    for tg_id in staff_ids:
        try:
            await bot.set_my_commands(staff_cmds, scope=BotCommandScopeChat(chat_id=tg_id))
        except Exception:  # noqa: BLE001 - staff may not have started the bot yet
            log.info("commands.staff_scope_skipped")


async def _connect(bot: Bot, attempts: int = int(os.getenv("WENSA_CONNECT_ATTEMPTS", "5"))) -> User | None:
    """Validate the token and reach Telegram, retrying transient network errors with backoff."""
    for attempt in range(1, attempts + 1):
        try:
            return await bot.get_me()
        except TelegramUnauthorizedError:
            log.error("startup.invalid_token", hint="check BOT_TOKEN from @BotFather")
            return None
        except TelegramNetworkError as e:
            delay = min(2**attempt, 30)
            log.warning("startup.telegram_unreachable", attempt=attempt, retry_in=delay, error=type(e).__name__)
            if attempt < attempts:
                await asyncio.sleep(delay)
    log.error("startup.telegram_unreachable_giving_up")
    return None


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_json)

    engine = create_engine(settings.database_url)
    factory = create_session_factory(engine)
    redis = Redis.from_url(settings.redis_url)
    await redis.ping()

    async with factory() as session:
        await seed_reference_data(session)
        await admin_service.sync_env_admins(session)
        staff = [a.telegram_id for a in await admin_service.list_admins(session)]
        await session.commit()

    storage = RedisStorage(redis, key_builder=DefaultKeyBuilder(prefix="wensa_fsm")) if settings.use_redis_storage else None
    bot_session = None
    if settings.telegram_api_url:
        from aiogram.client.session.aiohttp import AiohttpSession
        from aiogram.client.telegram import TelegramAPIServer

        bot_session = AiohttpSession(api=TelegramAPIServer.from_base(settings.telegram_api_url))
    bot = create_bot(settings.bot_token.get_secret_value(), session=bot_session)
    # Redis lock isolation keeps per-user update ordering safe even across several processes.
    isolation = storage.create_isolation() if storage is not None else None
    dp = create_dispatcher(factory, RateLimiter(redis), storage, isolation)

    me = await _connect(bot)
    if me is None:
        await bot.session.close()
        await redis.aclose()
        await engine.dispose()
        raise SystemExit(1)
    log.info("startup.ok", bot=me.username, admins=len(staff))
    await _set_commands(bot, staff)

    scheduler = build_scheduler(bot, factory)
    scheduler.start()

    loop = asyncio.get_running_loop()
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # pragma: no cover - Windows
            pass

    polling = asyncio.create_task(
        dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types(), handle_signals=False)
    )
    await asyncio.wait([polling, asyncio.create_task(stop.wait())], return_when=asyncio.FIRST_COMPLETED)
    log.info("shutdown.begin")
    if not polling.done():
        await dp.stop_polling()
    scheduler.shutdown(wait=False)
    await bot.session.close()
    await redis.aclose()
    await engine.dispose()
    log.info("shutdown.done")


if __name__ == "__main__":
    asyncio.run(main())
