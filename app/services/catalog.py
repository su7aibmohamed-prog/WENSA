"""Admin-curated content: generic CRUD plus section-specific queries."""

from datetime import date
from typing import Any, TypeVar

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Community,
    CultureItem,
    DirectoryEntry,
    Event,
    Interest,
    LoungePost,
    Opportunity,
    Poll,
    PollVote,
    User,
    UserInterest,
    UserProfile,
)
from app.services.audit import log_action
from app.utils.text import escape_like
from app.utils.timeutil import today_local

M = TypeVar("M", Opportunity, LoungePost, CultureItem, DirectoryEntry, Community, Event, Poll)

MODELS: dict[str, type] = {
    "opportunity": Opportunity,
    "lounge": LoungePost,
    "culture": CultureItem,
    "directory": DirectoryEntry,
    "community": Community,
    "event": Event,
    "poll": Poll,
}


async def create(session: AsyncSession, actor_id: int, kind: str, values: dict[str, Any]) -> Any:
    model = MODELS[kind]
    obj = model(**values)
    if hasattr(obj, "created_by"):
        obj.created_by = actor_id
    session.add(obj)
    await session.flush()
    await log_action(session, actor_id, f"{kind}.create", kind, obj.id)
    return obj


async def update_fields(session: AsyncSession, actor_id: int, kind: str, obj_id: int, values: dict[str, Any]) -> Any | None:
    obj = await session.get(MODELS[kind], obj_id)
    if obj is None or not obj.is_active:
        return None
    for k, v in values.items():
        setattr(obj, k, v)
    await session.flush()
    await log_action(session, actor_id, f"{kind}.update", kind, obj_id, {"fields": sorted(values)})
    return obj


async def deactivate(session: AsyncSession, actor_id: int, kind: str, obj_id: int) -> Any | None:
    obj = await session.get(MODELS[kind], obj_id)
    if obj is None or not obj.is_active:
        return None
    obj.is_active = False
    await session.flush()
    await log_action(session, actor_id, f"{kind}.delete", kind, obj_id)
    return obj


async def get_active(session: AsyncSession, kind: str, obj_id: int) -> Any | None:
    obj = await session.get(MODELS[kind], obj_id)
    return obj if obj is not None and obj.is_active else None


async def page(
    session: AsyncSession, kind: str, offset: int, limit: int, *filters: Any, order: Any = None
) -> tuple[list[Any], int]:
    model = MODELS[kind]
    cond = (model.is_active.is_(True), *filters)
    total = await session.scalar(select(func.count()).select_from(model).where(*cond)) or 0
    rows = await session.scalars(
        select(model).where(*cond).order_by(order if order is not None else model.id.desc()).offset(offset).limit(limit)
    )
    return list(rows), int(total)


# ---------- Opportunities ----------

def opportunity_filters(category: str) -> tuple:
    return (
        Opportunity.category == category,
        or_(Opportunity.deadline.is_(None), Opportunity.deadline >= today_local()),
    )


# ---------- Lounge ----------

async def lounge_latest(session: AsyncSession, kind: str) -> LoungePost | None:
    return await session.scalar(
        select(LoungePost)
        .where(LoungePost.kind == kind, LoungePost.is_active.is_(True))
        .order_by(LoungePost.id.desc())
        .limit(1)
    )


async def lounge_random(session: AsyncSession, kind: str, exclude_id: int | None) -> LoungePost | None:
    stmt = select(LoungePost).where(LoungePost.kind == kind, LoungePost.is_active.is_(True))
    if exclude_id:
        stmt = stmt.where(LoungePost.id != exclude_id)
    return await session.scalar(stmt.order_by(func.random()).limit(1))


async def active_poll(session: AsyncSession) -> Poll | None:
    return await session.scalar(select(Poll).where(Poll.is_active.is_(True)).order_by(Poll.id.desc()).limit(1))


async def poll_results(session: AsyncSession, poll: Poll) -> list[int]:
    rows = await session.execute(
        select(PollVote.option, func.count()).where(PollVote.poll_id == poll.id).group_by(PollVote.option)
    )
    counts = [0] * len(poll.options)
    for opt, n in rows:
        if 0 <= opt < len(counts):
            counts[opt] = n
    return counts


async def user_vote(session: AsyncSession, poll: Poll, user: User) -> int | None:
    return await session.scalar(select(PollVote.option).where(PollVote.poll_id == poll.id, PollVote.user_id == user.id))


async def vote(session: AsyncSession, user: User, poll_id: int, option: int) -> str:
    poll = await session.get(Poll, poll_id)
    if poll is None or not poll.is_active:
        return "closed"
    if not 0 <= option < len(poll.options):
        return "closed"
    try:
        async with session.begin_nested():
            session.add(PollVote(poll_id=poll.id, user_id=user.id, option=option))
            await session.flush()
    except IntegrityError:
        return "already"
    return "ok"


# ---------- Directory ----------

async def directory_countries(session: AsyncSession, kind: str) -> list[str]:
    rows = await session.scalars(
        select(DirectoryEntry.country)
        .where(DirectoryEntry.kind == kind, DirectoryEntry.is_active.is_(True))
        .group_by(DirectoryEntry.country)
        .order_by(DirectoryEntry.country)
    )
    return list(rows)


async def directory_cities(session: AsyncSession, kind: str, country: str) -> list[str]:
    rows = await session.scalars(
        select(DirectoryEntry.city)
        .where(
            DirectoryEntry.kind == kind,
            DirectoryEntry.country == country,
            DirectoryEntry.is_active.is_(True),
            DirectoryEntry.city.is_not(None),
        )
        .group_by(DirectoryEntry.city)
        .order_by(DirectoryEntry.city)
    )
    return list(rows)


async def directory_search(session: AsyncSession, query: str, limit: int = 10) -> list[DirectoryEntry]:
    q = f"%{escape_like(query.strip()[:64])}%"
    rows = await session.scalars(
        select(DirectoryEntry)
        .where(
            DirectoryEntry.is_active.is_(True),
            or_(
                DirectoryEntry.name.ilike(q, escape="\\"),
                DirectoryEntry.description.ilike(q, escape="\\"),
                DirectoryEntry.city.ilike(q, escape="\\"),
                DirectoryEntry.country.ilike(q, escape="\\"),
            ),
        )
        .order_by(DirectoryEntry.name)
        .limit(limit)
    )
    return list(rows)


# ---------- Community ----------

async def suggested_communities(session: AsyncSession, user: User, limit: int = 10) -> list[Community]:
    interest_ids = select(UserInterest.interest_id).where(UserInterest.user_id == user.id)
    profile = await session.get(UserProfile, user.id)
    conds = [Community.interest_id.in_(interest_ids)]
    if profile and profile.city:
        conds.append(func.lower(Community.city) == profile.city.lower())
    rows = await session.scalars(
        select(Community).where(Community.is_active.is_(True), or_(*conds)).order_by(Community.id.desc()).limit(limit)
    )
    return list(rows)


async def city_stats(session: AsyncSession, user: User) -> tuple[str | None, int, list[tuple[Interest, int]]]:
    """Aggregate-only discovery: how many opted-in members share your city, and their top interests.

    Never returns identities.
    """
    profile = await session.get(UserProfile, user.id)
    if not profile or not profile.city:
        return None, 0, []
    same_city = (
        select(UserProfile.user_id)
        .join(User, User.id == UserProfile.user_id)
        .where(
            func.lower(UserProfile.city) == profile.city.lower(),
            UserProfile.show_in_city_stats.is_(True),
            User.is_banned.is_(False),
        )
    )
    count = await session.scalar(select(func.count()).select_from(same_city.subquery())) or 0
    rows = await session.execute(
        select(Interest, func.count(UserInterest.user_id))
        .join(UserInterest, UserInterest.interest_id == Interest.id)
        .where(UserInterest.user_id.in_(same_city))
        .group_by(Interest.id)
        .order_by(func.count(UserInterest.user_id).desc())
        .limit(5)
    )
    return profile.city, int(count), [(r[0], int(r[1])) for r in rows]


async def upcoming_events(session: AsyncSession, offset: int, limit: int, country: str | None = None) -> tuple[list[Event], int]:
    filters: list[Any] = [Event.event_date >= today_local()]
    if country:
        filters.append(or_(Event.country.is_(None), Event.country == country))
    return await page(session, "event", offset, limit, *filters, order=Event.event_date)


def parse_date(value: str) -> date:
    return date.fromisoformat(value.strip())
