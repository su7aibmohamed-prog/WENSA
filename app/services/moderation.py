"""Moderation queue workflow and user reports. All state changes are row-locked and idempotent."""

from dataclasses import dataclass, field

from aiogram.types import InlineKeyboardButton
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.channel import deep_link, report_markup
from app.core import texts
from app.core.constants import POINTS, REPORTS_TO_FLAG
from app.core.enums import (
    ChannelKey,
    ContactMethod,
    ContentStatus,
    ModerationItemType,
    PointsReason,
    ReportStatus,
    ReportTarget,
)
from app.models import Achievement, Advertisement, Confession, ModerationQueue, Report, User
from app.services import achievements, confessions, marketplace, points
from app.services.audit import log_action
from app.services.publisher import Publisher
from app.utils.timeutil import fmt_date, now_utc


class ModerationError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


ALREADY = "العنصر ده اتراجع قبل كده ✅"


@dataclass
class Decision:
    owner: User
    notify_text: str
    points: int = 0
    badges: list[Achievement] = field(default_factory=list)


async def pending_count(session: AsyncSession, item_type: ModerationItemType | None = None) -> int:
    stmt = select(func.count()).select_from(ModerationQueue).where(ModerationQueue.status == "pending")
    if item_type:
        stmt = stmt.where(ModerationQueue.item_type == item_type)
    return int(await session.scalar(stmt) or 0)


async def next_pending(session: AsyncSession, item_type: ModerationItemType, after_id: int = 0) -> ModerationQueue | None:
    stmt = (
        select(ModerationQueue)
        .where(
            ModerationQueue.status == "pending",
            ModerationQueue.item_type == item_type,
            ModerationQueue.item_id > after_id,
        )
        .order_by(ModerationQueue.item_id)
        .limit(1)
    )
    item = await session.scalar(stmt)
    if item is None and after_id:
        return await next_pending(session, item_type, 0)
    return item


async def _close_queue(session: AsyncSession, item_type: ModerationItemType, item_id: int, status: str,
                       reviewer: int, note: str | None) -> None:
    await session.execute(
        update(ModerationQueue)
        .where(ModerationQueue.item_type == item_type, ModerationQueue.item_id == item_id)
        .values(status=status, reviewer_telegram_id=reviewer, reviewed_at=now_utc(), decision_note=note)
    )


async def _reward(session: AsyncSession, owner: User, key: str) -> tuple[int, list[Achievement]]:
    amount = POINTS[PointsReason.CONTRIBUTION_APPROVED]
    paid = await points.award(session, owner, amount, PointsReason.CONTRIBUTION_APPROVED, key)
    badges = await achievements.check(session, owner)
    return (amount if paid else 0), badges


# ---------------- Confessions ----------------

async def approve_confession(session: AsyncSession, publisher: Publisher, reviewer: int, conf_id: int) -> Decision:
    conf = await session.get(Confession, conf_id, with_for_update=True)
    if conf is None:
        raise ModerationError("ما لقينا المشاركة.")
    if conf.status != ContentStatus.PENDING:
        raise ModerationError(ALREADY)
    published = await publisher.publish(
        ChannelKey.CONFESSIONS, confessions.render_public(conf), report_markup(ReportTarget.CONFESSION, conf.id),
        photo=conf.photo_file_id,
    )
    conf.status = ContentStatus.APPROVED
    conf.channel_chat_id, conf.channel_message_id = published.chat_id, published.message_id
    conf.published_at = now_utc()
    await session.flush()
    await _close_queue(session, ModerationItemType.CONFESSION, conf.id, "approved", reviewer, None)
    owner = await session.get(User, conf.user_id)
    assert owner is not None
    pts, badges = await _reward(session, owner, f"conf:{conf.id}")
    await log_action(session, reviewer, "confession.approve", "confession", conf.id)
    return Decision(owner, texts.CONFESS_APPROVED_USER.format(id=conf.id, points=pts), pts, badges)


async def reject_confession(session: AsyncSession, reviewer: int, conf_id: int, reason_key: str) -> Decision:
    conf = await session.get(Confession, conf_id, with_for_update=True)
    if conf is None:
        raise ModerationError("ما لقينا المشاركة.")
    if conf.status != ContentStatus.PENDING:
        raise ModerationError(ALREADY)
    reason = texts.REJECT_REASONS.get(reason_key, texts.REJECT_REASONS["other"])
    conf.status = ContentStatus.REJECTED
    await session.flush()
    await _close_queue(session, ModerationItemType.CONFESSION, conf.id, "rejected", reviewer, reason_key)
    await log_action(session, reviewer, "confession.reject", "confession", conf.id, {"reason": reason_key})
    owner = await session.get(User, conf.user_id)
    assert owner is not None
    return Decision(owner, texts.CONFESS_REJECTED_USER.format(reason=reason))


async def owner_of(session: AsyncSession, item_type: str, item_id: int) -> User | None:
    model = Confession if item_type == ModerationItemType.CONFESSION else Advertisement
    item = await session.get(model, item_id)
    return await session.get(User, item.user_id) if item else None


# ---------------- Advertisements ----------------

async def approve_ad(session: AsyncSession, publisher: Publisher, reviewer: int, ad_id: int, bot_username: str) -> Decision:
    ad = await session.get(Advertisement, ad_id, with_for_update=True)
    if ad is None:
        raise ModerationError("ما لقينا الإعلان.")
    if ad.status != ContentStatus.PENDING:
        raise ModerationError(ALREADY)
    seller = await session.get(User, ad.user_id)
    assert seller is not None
    if ad.contact_method == ContactMethod.USERNAME and not seller.username:
        ad.contact_method = ContactMethod.RELAY  # privacy-safe fallback
    ad.expires_at = marketplace.expiry()  # type: ignore[assignment]
    extra = None
    if ad.contact_method == ContactMethod.RELAY:
        extra = [InlineKeyboardButton(text="📩 تواصل مع المعلن", url=deep_link(bot_username, f"ad_{ad.id}"))]
    published = await publisher.publish(
        ChannelKey.MAIN, marketplace.render(ad, seller), report_markup(ReportTarget.ADVERTISEMENT, ad.id, extra),
        photo=ad.photo_file_id,
    )
    ad.status = ContentStatus.APPROVED
    ad.channel_chat_id, ad.channel_message_id = published.chat_id, published.message_id
    ad.published_at = now_utc()
    await session.flush()
    await _close_queue(session, ModerationItemType.ADVERTISEMENT, ad.id, "approved", reviewer, None)
    pts, badges = await _reward(session, seller, f"ad:{ad.id}")
    await log_action(session, reviewer, "ad.approve", "advertisement", ad.id)
    text = texts.AD_APPROVED_USER.format(title=ad.title, expires=fmt_date(ad.expires_at))
    return Decision(seller, text, pts, badges)


async def reject_ad(session: AsyncSession, reviewer: int, ad_id: int, reason_key: str) -> Decision:
    ad = await session.get(Advertisement, ad_id, with_for_update=True)
    if ad is None:
        raise ModerationError("ما لقينا الإعلان.")
    if ad.status != ContentStatus.PENDING:
        raise ModerationError(ALREADY)
    reason = texts.REJECT_REASONS.get(reason_key, texts.REJECT_REASONS["other"])
    ad.status = ContentStatus.REJECTED
    await session.flush()
    await _close_queue(session, ModerationItemType.ADVERTISEMENT, ad.id, "rejected", reviewer, reason_key)
    await log_action(session, reviewer, "ad.reject", "advertisement", ad.id, {"reason": reason_key})
    seller = await session.get(User, ad.user_id)
    assert seller is not None
    return Decision(seller, texts.AD_REJECTED_USER.format(title=ad.title, reason=reason))


# ---------------- Reports ----------------

@dataclass
class ReportOutcome:
    created: bool
    flagged: bool = False
    message: str = texts.REPORT_THANKS


async def create_report(session: AsyncSession, reporter: User, target: str, target_id: int) -> ReportOutcome:
    try:
        target_enum = ReportTarget(target)
    except ValueError:
        return ReportOutcome(False, message=texts.EXPIRED_BUTTON)
    model = Confession if target_enum is ReportTarget.CONFESSION else Advertisement
    item = await session.get(model, target_id)
    if item is None or item.status != ContentStatus.APPROVED:
        return ReportOutcome(False, message=texts.EXPIRED_BUTTON)
    existing = await session.scalar(
        select(Report.id).where(
            Report.reporter_id == reporter.id, Report.target_type == target_enum, Report.target_id == target_id
        )
    )
    if existing:
        return ReportOutcome(False, message=texts.REPORT_DUP)
    session.add(Report(reporter_id=reporter.id, target_type=target_enum, target_id=target_id))
    await session.flush()
    open_count = await session.scalar(
        select(func.count()).where(
            Report.target_type == target_enum, Report.target_id == target_id, Report.status == ReportStatus.OPEN
        )
    )
    return ReportOutcome(True, flagged=(open_count or 0) == REPORTS_TO_FLAG)


@dataclass
class ReportGroup:
    target_type: str
    target_id: int
    count: int


async def open_report_groups(session: AsyncSession, offset: int = 0, limit: int = 5) -> tuple[list[ReportGroup], int]:
    base = (
        select(Report.target_type, Report.target_id, func.count(Report.id).label("n"))
        .where(Report.status == ReportStatus.OPEN)
        .group_by(Report.target_type, Report.target_id)
    )
    total = await session.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = await session.execute(base.order_by(func.count(Report.id).desc(), Report.target_id).offset(offset).limit(limit))
    return [ReportGroup(r[0], r[1], r[2]) for r in rows], total


async def resolve_reports(
    session: AsyncSession, publisher: Publisher, reviewer: int, target: str, target_id: int, remove: bool
) -> str:
    target_enum = ReportTarget(target)
    model = Confession if target_enum is ReportTarget.CONFESSION else Advertisement
    item = await session.get(model, target_id, with_for_update=True)
    if item is None:
        raise ModerationError("ما لقينا المحتوى.")
    status = ReportStatus.RESOLVED if remove else ReportStatus.DISMISSED
    await session.execute(
        update(Report)
        .where(Report.target_type == target_enum, Report.target_id == target_id, Report.status == ReportStatus.OPEN)
        .values(status=status, resolved_by_telegram_id=reviewer, resolved_at=now_utc())
    )
    if remove and item.status == ContentStatus.APPROVED:
        await publisher.delete(item.channel_chat_id, item.channel_message_id)
        item.status = ContentStatus.REMOVED
    await session.flush()
    await log_action(session, reviewer, f"report.{'remove' if remove else 'dismiss'}", target, target_id)
    return "🗑 المحتوى اتشال من القناة." if remove else "✅ البلاغات اترفضت والمحتوى باقي."
