"""Rate-limited broadcast to all reachable users."""

import asyncio
from dataclasses import dataclass

from aiogram import Bot
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.constants import BROADCAST_RATE_PER_SEC
from app.core.logging import get_logger
from app.models import User
from app.services import notify
from app.services.audit import log_action

log = get_logger(__name__)


@dataclass
class BroadcastReport:
    total: int = 0
    sent: int = 0
    blocked: int = 0
    failed: int = 0


async def run(bot: Bot, session_factory: async_sessionmaker[AsyncSession], actor_id: int, text: str) -> BroadcastReport:
    report = BroadcastReport()
    last_id = 0
    delay = 1 / BROADCAST_RATE_PER_SEC
    while True:
        async with session_factory() as session:
            rows = list(
                await session.execute(
                    select(User.id, User.telegram_id)
                    .where(User.id > last_id, User.is_banned.is_(False), User.blocked_bot.is_(False))
                    .order_by(User.id)
                    .limit(500)
                )
            )
        if not rows:
            break
        blocked_ids: list[int] = []
        for uid, tg_id in rows:
            last_id = uid
            report.total += 1
            result = await notify.send(bot, tg_id, text)
            if result == "ok":
                report.sent += 1
            elif result == "blocked":
                report.blocked += 1
                blocked_ids.append(tg_id)
            else:
                report.failed += 1
            await asyncio.sleep(delay)
        if blocked_ids:
            async with session_factory() as session:
                for tg_id in blocked_ids:
                    await notify.mark_blocked(session, tg_id)
                await session.commit()
    async with session_factory() as session:
        await log_action(session, actor_id, "broadcast.done", details=report.__dict__)
        await session.commit()
    log.info("broadcast.done", **report.__dict__)
    return report
