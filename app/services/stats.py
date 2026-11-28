from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import ContentStatus, ReferralStatus, ReportStatus
from app.models import Advertisement, Confession, ModerationQueue, QuizAnswer, Referral, Report, User
from app.utils.timeutil import local_day_start_utc, now_utc, today_local


async def overview(session: AsyncSession) -> dict[str, int]:
    day = local_day_start_utc(today_local())
    week = now_utc() - timedelta(days=7)

    async def count(stmt) -> int:  # type: ignore[no-untyped-def]
        return int(await session.scalar(stmt) or 0)

    return {
        "users": await count(select(func.count(User.id))),
        "new_today": await count(select(func.count(User.id)).where(User.created_at >= day)),
        "active_7d": await count(select(func.count(User.id)).where(User.last_seen_at >= week)),
        "banned": await count(select(func.count(User.id)).where(User.is_banned.is_(True))),
        "blocked_bot": await count(select(func.count(User.id)).where(User.blocked_bot.is_(True))),
        "confessions": await count(select(func.count(Confession.id)).where(Confession.status == ContentStatus.APPROVED)),
        "ads": await count(select(func.count(Advertisement.id)).where(Advertisement.status == ContentStatus.APPROVED)),
        "pending": await count(select(func.count(ModerationQueue.id)).where(ModerationQueue.status == "pending")),
        "reports": await count(select(func.count(Report.id)).where(Report.status == ReportStatus.OPEN)),
        "answers_today": await count(select(func.count(QuizAnswer.id)).where(QuizAnswer.created_at >= day)),
        "referrals": await count(select(func.count(Referral.id)).where(Referral.status == ReferralStatus.REWARDED)),
    }
