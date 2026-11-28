"""Background jobs: daily question publishing, ad expiry, competition lifecycle."""

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.enums import ChannelKey
from app.core.logging import get_logger
from app.models import Competition, User
from app.services import marketplace, notify, quizzes
from app.services.publisher import Publisher, PublishError
from app.utils.text import esc

log = get_logger(__name__)


async def announce_competition_end(bot: Bot, session: AsyncSession, comp: Competition, winner: User | None) -> None:
    winner_txt = esc(winner.display_name) if winner else "ما في فائز المرة دي"
    text = f"🏁 <b>انتهت مسابقة «{esc(comp.title)}»</b>\n\n🏆 الفائز: <b>{winner_txt}</b>\nمبروك! 🎉"
    try:
        await Publisher(bot, session).publish(ChannelKey.ENTERTAINMENT, text)
    except PublishError as e:
        log.warning("competition.announce_failed", reason=e.message)
    if winner:
        await notify.send(bot, winner.telegram_id, f"🏆 مبروك! فزت بمسابقة «{esc(comp.title)}» وكسبت نقاط إضافية ⭐")


async def job_publish_qotd(bot: Bot, factory: async_sessionmaker[AsyncSession]) -> None:
    from app.admin.quizzes import publish_qotd

    async with factory() as session:
        q = await quizzes.todays_unpublished_qotd(session)
        if q is None:
            return
        try:
            await publish_qotd(bot, session, q)
            await session.commit()
            log.info("qotd.published", question_id=q.id)
        except PublishError as e:
            log.warning("qotd.publish_failed", reason=e.message)


async def job_expire_ads(bot: Bot, factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as session:
        expired = await marketplace.expire_due(session)
        await session.commit()
        if expired:
            log.info("ads.expired", count=len(expired))


async def job_competitions(bot: Bot, factory: async_sessionmaker[AsyncSession]) -> None:
    async with factory() as session:
        ended = await quizzes.refresh_competition_statuses(session)
        await session.commit()
        for comp, winner in ended:
            await announce_competition_end(bot, session, comp, winner)


def build_scheduler(bot: Bot, factory: async_sessionmaker[AsyncSession]) -> AsyncIOScheduler:
    settings = get_settings()
    scheduler = AsyncIOScheduler(timezone=settings.tz)
    scheduler.add_job(job_publish_qotd, "cron", hour=settings.daily_post_hour, minute=0, args=[bot, factory],
                      id="qotd", replace_existing=True, misfire_grace_time=3600)
    # Also retry every 30 minutes after the posting hour (e.g. after a restart or a channel fix).
    scheduler.add_job(job_publish_qotd, "cron", hour=f"{settings.daily_post_hour}-23", minute="*/30",
                      args=[bot, factory], id="qotd_retry", replace_existing=True)
    scheduler.add_job(job_expire_ads, "interval", minutes=30, args=[bot, factory], id="ads", replace_existing=True)
    scheduler.add_job(job_competitions, "interval", minutes=5, args=[bot, factory], id="comps", replace_existing=True)
    return scheduler
