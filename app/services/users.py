from dataclasses import dataclass

from aiogram.types import User as TgUser
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import ReferralStatus
from app.models import (
    Achievement,
    Confession,
    QuizAnswer,
    Referral,
    User,
    UserAchievement,
    UserInterest,
    UserProfile,
)
from app.repositories import users as repo
from app.services.audit import log_action
from app.utils.text import display_name, gen_code
from app.utils.timeutil import now_utc


async def _unique_code(session: AsyncSession) -> str:
    for _ in range(10):
        code = gen_code(8)
        if not await repo.code_exists(session, code):
            return code
    raise RuntimeError("could not generate referral code")


async def get_or_create(session: AsyncSession, tg_user: TgUser) -> tuple[User, bool]:
    """Upsert the Telegram user. Returns (user, created)."""
    user = await repo.get_by_telegram_id(session, tg_user.id)
    name = display_name(tg_user.first_name, tg_user.last_name)
    if user is not None:
        changed = user.username != tg_user.username or user.display_name != name
        if changed:
            user.username, user.display_name = tg_user.username, name
        user.last_seen_at = now_utc()
        user.message_count += 1
        if user.blocked_bot:
            user.blocked_bot = False
        return user, False

    user = User(
        telegram_id=tg_user.id,
        username=tg_user.username,
        display_name=name,
        language_code=tg_user.language_code,
        referral_code=await _unique_code(session),
        last_seen_at=now_utc(),
        message_count=1,
    )
    try:
        async with session.begin_nested():
            session.add(user)
            await session.flush()
            session.add(UserProfile(user_id=user.id))
            await session.flush()
    except IntegrityError:
        # Concurrent first updates from the same user: reuse the row created by the other request.
        existing = await repo.get_by_telegram_id(session, tg_user.id)
        assert existing is not None
        return existing, False
    return user, True


async def set_country(session: AsyncSession, user: User, country: str) -> None:
    profile = await repo.get_profile(session, user.id)
    profile.country = country
    await session.flush()


async def set_city(session: AsyncSession, user: User, city: str | None) -> None:
    profile = await repo.get_profile(session, user.id)
    profile.city = city
    await session.flush()


async def toggle_city_visibility(session: AsyncSession, user: User) -> bool:
    profile = await repo.get_profile(session, user.id)
    profile.show_in_city_stats = not profile.show_in_city_stats
    await session.flush()
    return profile.show_in_city_stats


async def toggle_interest(session: AsyncSession, user: User, interest_id: int) -> bool:
    exists = await session.get(UserInterest, (user.id, interest_id))
    if exists:
        await session.delete(exists)
        await session.flush()
        return False
    session.add(UserInterest(user_id=user.id, interest_id=interest_id))
    await session.flush()
    return True


async def clear_interests(session: AsyncSession, user: User) -> None:
    await session.execute(delete(UserInterest).where(UserInterest.user_id == user.id))


@dataclass
class UserStats:
    referrals: int
    pending_referrals: int
    badges: list[Achievement]
    approved_contributions: int
    correct_answers: int
    total_answers: int


async def stats(session: AsyncSession, user: User) -> UserStats:
    ref_ok = await session.scalar(
        select(func.count()).where(
            Referral.referrer_id == user.id, Referral.status == ReferralStatus.REWARDED
        )
    )
    ref_pending = await session.scalar(
        select(func.count()).where(
            Referral.referrer_id == user.id, Referral.status == ReferralStatus.PENDING
        )
    )
    badges = list(
        await session.scalars(
            select(Achievement)
            .join(UserAchievement, UserAchievement.achievement_id == Achievement.id)
            .where(UserAchievement.user_id == user.id)
            .order_by(UserAchievement.awarded_at)
        )
    )
    contributions = await session.scalar(
        select(func.count()).where(Confession.user_id == user.id, Confession.status == "approved")
    )
    correct = await session.scalar(
        select(func.count()).where(QuizAnswer.user_id == user.id, QuizAnswer.is_correct.is_(True))
    )
    total = await session.scalar(select(func.count()).where(QuizAnswer.user_id == user.id))
    return UserStats(ref_ok or 0, ref_pending or 0, badges, contributions or 0, correct or 0, total or 0)


async def find_user(session: AsyncSession, query: str) -> User | None:
    query = query.strip()
    if query.lstrip("-").isdigit():
        return await repo.get_by_telegram_id(session, int(query))
    if query.startswith("@") or query.replace("_", "").isalnum():
        return await repo.get_by_username(session, query)
    return None


async def ban(session: AsyncSession, actor_id: int, user: User, reason: str) -> None:
    user.is_banned, user.ban_reason, user.banned_at = True, reason[:255], now_utc()
    await session.flush()
    await log_action(session, actor_id, "user.ban", "user", user.telegram_id, {"reason": reason[:255]})


async def unban(session: AsyncSession, actor_id: int, user: User) -> None:
    user.is_banned, user.ban_reason, user.banned_at = False, None, None
    await session.flush()
    await log_action(session, actor_id, "user.unban", "user", user.telegram_id)
