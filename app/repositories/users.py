"""Data-access helpers for users. Queries are parameterised through the ORM (no raw SQL)."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Interest, User, UserInterest, UserProfile


async def get_by_telegram_id(session: AsyncSession, telegram_id: int, lock: bool = False) -> User | None:
    stmt = select(User).where(User.telegram_id == telegram_id)
    if lock:
        stmt = stmt.with_for_update()
    return await session.scalar(stmt)


async def get_by_username(session: AsyncSession, username: str) -> User | None:
    return await session.scalar(
        select(User).where(func.lower(User.username) == username.lstrip("@").lower())
    )


async def get_by_referral_code(session: AsyncSession, code: str) -> User | None:
    return await session.scalar(select(User).where(User.referral_code == code))


async def code_exists(session: AsyncSession, code: str) -> bool:
    return (await session.scalar(select(User.id).where(User.referral_code == code))) is not None


async def get_profile(session: AsyncSession, user_id: int) -> UserProfile:
    profile = await session.get(UserProfile, user_id)
    if profile is None:
        profile = UserProfile(user_id=user_id)
        session.add(profile)
        await session.flush()
    return profile


async def interests_of(session: AsyncSession, user_id: int) -> list[Interest]:
    rows = await session.scalars(
        select(Interest)
        .join(UserInterest, UserInterest.interest_id == Interest.id)
        .where(UserInterest.user_id == user_id)
        .order_by(Interest.id)
    )
    return list(rows)


async def all_interests(session: AsyncSession) -> list[Interest]:
    return list(await session.scalars(select(Interest).order_by(Interest.id)))
