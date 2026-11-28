from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import ContentStatus, ReferralStatus
from app.models import Achievement, Advertisement, Confession, QuizAnswer, Referral, User, UserAchievement


@dataclass(frozen=True)
class AchievementDef:
    code: str
    name: str
    description: str
    emoji: str
    metric: str
    threshold: int


DEFINITIONS: list[AchievementDef] = [
    AchievementDef("first_post", "أول مشاركة", "أول مشاركة ليك اتنشرت", "✍️", "contributions", 1),
    AchievementDef("contributor", "صوت المجتمع", "5 مشاركات منشورة", "📣", "contributions", 5),
    AchievementDef("quiz_10", "دماغ نضيف", "10 إجابات صاح", "🧠", "correct", 10),
    AchievementDef("quiz_50", "علّامة", "50 إجابة صاح", "🎓", "correct", 50),
    AchievementDef("streak_7", "مداوم", "7 أيام متتالية", "🔥", "streak", 7),
    AchievementDef("streak_30", "ونّاس أصلي", "30 يوم متتالي", "🌟", "streak", 30),
    AchievementDef("referral_5", "سفير ونسة", "5 دعوات ناجحة", "🤝", "referrals", 5),
    AchievementDef("points_100", "بداية قوية", "100 نقطة", "⭐", "points", 100),
    AchievementDef("points_1000", "نجم ونسة", "1000 نقطة", "🏆", "points", 1000),
]


async def seed(session: AsyncSession) -> None:
    existing = set(await session.scalars(select(Achievement.code)))
    for d in DEFINITIONS:
        if d.code not in existing:
            session.add(Achievement(code=d.code, name=d.name, description=d.description, emoji=d.emoji))
    await session.flush()


async def _metrics(session: AsyncSession, user: User) -> dict[str, int]:
    contributions = (
        await session.scalar(
            select(func.count()).where(Confession.user_id == user.id, Confession.status == ContentStatus.APPROVED)
        )
        or 0
    ) + (
        await session.scalar(
            select(func.count()).where(
                Advertisement.user_id == user.id,
                Advertisement.status.in_([ContentStatus.APPROVED, ContentStatus.EXPIRED]),
            )
        )
        or 0
    )
    correct = await session.scalar(
        select(func.count()).where(QuizAnswer.user_id == user.id, QuizAnswer.is_correct.is_(True))
    )
    refs = await session.scalar(
        select(func.count()).where(Referral.referrer_id == user.id, Referral.status == ReferralStatus.REWARDED)
    )
    return {
        "contributions": contributions,
        "correct": correct or 0,
        "streak": user.streak_best,
        "referrals": refs or 0,
        "points": user.points,
    }


async def check(session: AsyncSession, user: User) -> list[Achievement]:
    """Award any newly earned badges; returns the newly awarded ones."""
    owned = set(
        await session.scalars(
            select(Achievement.code)
            .join(UserAchievement, UserAchievement.achievement_id == Achievement.id)
            .where(UserAchievement.user_id == user.id)
        )
    )
    candidates = [d for d in DEFINITIONS if d.code not in owned]
    if not candidates:
        return []
    metrics = await _metrics(session, user)
    earned_codes = [d.code for d in candidates if metrics[d.metric] >= d.threshold]
    if not earned_codes:
        return []
    rows = list(await session.scalars(select(Achievement).where(Achievement.code.in_(earned_codes))))
    new: list[Achievement] = []
    for ach in rows:
        try:
            async with session.begin_nested():
                session.add(UserAchievement(user_id=user.id, achievement_id=ach.id))
                await session.flush()
            new.append(ach)
        except IntegrityError:
            continue
    return new
