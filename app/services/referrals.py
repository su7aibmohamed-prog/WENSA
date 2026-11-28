"""Referral tracking with anti-abuse rules.

Rules:
* Only brand-new users (first update ever) can be attributed to a referrer.
* Self-referral and bot accounts are rejected; each user can be referred at most once (DB unique).
* The referrer is rewarded only after the referred user selects a country AND performs a real
  participation action — merely opening the bot never pays out.
* Rewards are idempotent (ledger key ref:<referred_id>) and capped per referrer per day.
* Banned referrers / referred users never earn.
"""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import POINTS, REFERRAL_DAILY_CAP
from app.core.enums import PointsReason, ReferralStatus
from app.models import Referral, User
from app.repositories import users as repo
from app.services import points
from app.utils.timeutil import local_day_start_utc, now_utc, today_local

REF_PREFIX = "ref_"


async def register(session: AsyncSession, new_user: User, code: str, is_bot: bool = False) -> Referral | None:
    referrer = await repo.get_by_referral_code(session, code)
    if referrer is None or referrer.id == new_user.id or is_bot or referrer.is_banned:
        return None
    existing = await session.scalar(select(Referral).where(Referral.referred_id == new_user.id))
    if existing:
        return None
    ref = Referral(referrer_id=referrer.id, referred_id=new_user.id, status=ReferralStatus.PENDING)
    session.add(ref)
    new_user.referred_by_id = referrer.id
    await session.flush()
    return ref


async def try_reward(session: AsyncSession, referred: User) -> User | None:
    """Reward the referrer if all activation conditions hold. Returns the referrer when paid."""
    ref = await session.scalar(
        select(Referral)
        .where(Referral.referred_id == referred.id, Referral.status == ReferralStatus.PENDING)
        .with_for_update()
    )
    if ref is None or referred.is_banned:
        return None
    profile = await repo.get_profile(session, referred.id)
    if not profile.country or referred.last_participation_date is None:
        return None
    referrer = await session.get(User, ref.referrer_id)
    if referrer is None or referrer.is_banned:
        ref.status, ref.reject_reason = ReferralStatus.REJECTED, "referrer_banned"
        await session.flush()
        return None
    today_count = await session.scalar(
        select(func.count()).where(
            Referral.referrer_id == referrer.id,
            Referral.status == ReferralStatus.REWARDED,
            Referral.rewarded_at >= local_day_start_utc(today_local()),
        )
    )
    if (today_count or 0) >= REFERRAL_DAILY_CAP:
        return None  # stays pending; may be paid on a later day
    paid = await points.award(
        session, referrer, POINTS[PointsReason.REFERRAL], PointsReason.REFERRAL, f"ref:{referred.id}"
    )
    ref.status, ref.rewarded_at = ReferralStatus.REWARDED, now_utc()
    await session.flush()
    if not paid:
        return None
    from app.services import achievements

    await achievements.check(session, referrer)
    return referrer
