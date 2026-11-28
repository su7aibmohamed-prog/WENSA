"""Points ledger, daily participation, streaks and leaderboards."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import LEADERBOARD_SIZE, POINTS, STREAK_BONUS_EVERY, STREAK_BONUS_POINTS
from app.core.enums import PointsReason
from app.models import Achievement, PointsTransaction, User
from app.services.audit import log_action
from app.utils.timeutil import today_local


async def award(
    session: AsyncSession,
    user: User,
    amount: int,
    reason: PointsReason,
    ref_key: str,
    note: str | None = None,
) -> bool:
    """Idempotently add a ledger entry and update the cached total.

    Returns False when an entry with the same (user, reason, ref_key) already exists,
    which is what makes repeated rewards impossible.
    """
    if amount == 0:
        return False
    try:
        async with session.begin_nested():
            session.add(
                PointsTransaction(
                    user_id=user.id, amount=amount, reason=reason.value, ref_key=ref_key[:64], note=note
                )
            )
            await session.flush()
    except IntegrityError:
        return False
    await session.execute(update(User).where(User.id == user.id).values(points=User.points + amount))
    await session.refresh(user, attribute_names=["points"])
    return True


async def admin_adjust(session: AsyncSession, actor_id: int, user: User, amount: int, note: str) -> int:
    """Manual adjustment; never lets the balance go negative. Returns the applied amount."""
    await session.refresh(user, attribute_names=["points"], with_for_update=True)
    applied = max(amount, -user.points)
    if applied == 0:
        return 0
    key = f"adj:{actor_id}:{datetime.now().timestamp()}"
    await award(session, user, applied, PointsReason.ADMIN_ADJUSTMENT, key, note[:255])
    await log_action(
        session, actor_id, "points.adjust", "user", user.telegram_id, {"amount": applied, "note": note[:255]}
    )
    return applied


@dataclass
class ParticipationResult:
    first_today: bool = False
    daily_points: int = 0
    streak: int = 0
    streak_bonus: int = 0
    referrer_rewarded: User | None = None
    new_badges: list[Achievement] = field(default_factory=list)


async def record_participation(session: AsyncSession, user: User) -> ParticipationResult:
    """Call when the user performs a real participation action (answer, vote).

    Opening the bot or browsing menus never calls this, so nobody earns points for idling.
    """
    from app.services import achievements, referrals  # local import to avoid cycles

    result = ParticipationResult()
    await session.refresh(
        user, attribute_names=["last_participation_date", "streak_current", "streak_best"], with_for_update=True
    )
    today = today_local()
    result.streak = user.streak_current
    if user.last_participation_date == today:
        return result

    if user.last_participation_date == today - timedelta(days=1):
        user.streak_current += 1
    else:
        user.streak_current = 1
    user.streak_best = max(user.streak_best, user.streak_current)
    user.last_participation_date = today
    await session.flush()
    result.first_today = True
    result.streak = user.streak_current

    daily = POINTS[PointsReason.DAILY_PARTICIPATION]
    if await award(session, user, daily, PointsReason.DAILY_PARTICIPATION, today.isoformat()):
        result.daily_points = daily
    if user.streak_current % STREAK_BONUS_EVERY == 0:
        if await award(session, user, STREAK_BONUS_POINTS, PointsReason.STREAK_BONUS, today.isoformat()):
            result.streak_bonus = STREAK_BONUS_POINTS

    result.referrer_rewarded = await referrals.try_reward(session, user)
    result.new_badges = await achievements.check(session, user)
    return result


@dataclass
class BoardRow:
    user_id: int
    name: str
    points: int


async def leaderboard(session: AsyncSession, since: datetime | None, limit: int = LEADERBOARD_SIZE) -> list[BoardRow]:
    if since is None:
        rows = await session.execute(
            select(User.id, User.display_name, User.points)
            .where(User.is_banned.is_(False), User.points > 0)
            .order_by(User.points.desc(), User.id)
            .limit(limit)
        )
        return [BoardRow(r[0], r[1], r[2]) for r in rows]
    total = func.sum(PointsTransaction.amount).label("total")
    rows = await session.execute(
        select(User.id, User.display_name, total)
        .join(PointsTransaction, PointsTransaction.user_id == User.id)
        .where(PointsTransaction.created_at >= since, User.is_banned.is_(False))
        .group_by(User.id, User.display_name)
        .having(func.sum(PointsTransaction.amount) > 0)
        .order_by(total.desc(), User.id)
        .limit(limit)
    )
    return [BoardRow(r[0], r[1], int(r[2])) for r in rows]


async def rank_since(session: AsyncSession, user: User, since: datetime) -> tuple[int | None, int]:
    mine = await session.scalar(
        select(func.coalesce(func.sum(PointsTransaction.amount), 0)).where(
            PointsTransaction.user_id == user.id, PointsTransaction.created_at >= since
        )
    )
    mine = int(mine or 0)
    if mine <= 0:
        return None, 0
    sub = (
        select(PointsTransaction.user_id)
        .join(User, User.id == PointsTransaction.user_id)
        .where(PointsTransaction.created_at >= since, User.is_banned.is_(False))
        .group_by(PointsTransaction.user_id)
        .having(func.sum(PointsTransaction.amount) > mine)
        .subquery()
    )
    better = await session.scalar(select(func.count()).select_from(sub))
    return int(better or 0) + 1, mine


async def history(session: AsyncSession, user: User, limit: int = 10) -> list[PointsTransaction]:
    rows = await session.scalars(
        select(PointsTransaction)
        .where(PointsTransaction.user_id == user.id)
        .order_by(PointsTransaction.id.desc())
        .limit(limit)
    )
    return list(rows)


async def ledger_total(session: AsyncSession, user: User) -> int:
    return int(
        await session.scalar(
            select(func.coalesce(func.sum(PointsTransaction.amount), 0)).where(PointsTransaction.user_id == user.id)
        )
        or 0
    )
