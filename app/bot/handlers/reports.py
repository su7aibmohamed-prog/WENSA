"""Report buttons (work both in the bot and on channel posts)."""

from aiogram import Bot, Router
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import AdmCB, RepCB
from app.bot.keyboards.common import btn, markup
from app.bot.staff import notify_staff
from app.core import texts
from app.models import User
from app.services import moderation
from app.services.ratelimit import RateLimiter

router = Router(name="reports")


@router.callback_query(RepCB.filter())
async def report(cb: CallbackQuery, callback_data: RepCB, session: AsyncSession, user: User, bot: Bot,
                 limiter: RateLimiter | None = None) -> None:
    if limiter is not None and not (await limiter.hit("report", user.telegram_id)).allowed:
        await cb.answer(texts.RATE_LIMITED, show_alert=True)
        return
    outcome = await moderation.create_report(session, user, callback_data.target, callback_data.id)
    await cb.answer(outcome.message, show_alert=True)
    if outcome.flagged:
        await session.commit()
        await notify_staff(
            bot, session, f"🚩 المحتوى #{callback_data.id} ({callback_data.target}) وصل حد البلاغات.",
            markup([[btn("🚩 افتح البلاغات", AdmCB(s="rep"))]], home=False),
        )
