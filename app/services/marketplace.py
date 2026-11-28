from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import texts
from app.core.config import get_settings
from app.core.constants import AD_DESC_MAX, AD_PHOTO_DESC_MAX, AD_TITLE_MAX
from app.core.enums import AdCategory, ContactMethod, ContentStatus, ModerationItemType
from app.models import Advertisement, ModerationQueue, User
from app.services import content_filter, settings_store
from app.services.confessions import SubmissionError
from app.utils.text import esc
from app.utils.timeutil import fmt_date, now_utc


async def submit(
    session: AsyncSession,
    user: User,
    *,
    category: str,
    title: str,
    description: str,
    price: str | None,
    city: str | None,
    contact_method: str,
    photo_file_id: str | None = None,
) -> Advertisement:
    if user.is_banned:
        raise SubmissionError(texts.BANNED)
    category = AdCategory(category).value
    contact = ContactMethod(contact_method)
    if contact is ContactMethod.USERNAME and not user.username:
        raise SubmissionError(texts.AD_NEED_USERNAME)
    title, description = title.strip()[:AD_TITLE_MAX], description.strip()[:AD_DESC_MAX]
    banned = await settings_store.get_banned_words(session)
    for value in (title, description):
        err = content_filter.check_public(value, banned)
        if err:
            raise SubmissionError(err)
    if price and content_filter.contains_banned(price, banned):
        raise SubmissionError(texts.FILTER_BANNED_WORDS)
    from app.repositories.users import get_profile

    profile = await get_profile(session, user.id)
    ad = Advertisement(
        user_id=user.id,
        category=category,
        title=title,
        description=description,
        price=(price or "").strip()[:64] or None,
        country=profile.country,
        city=(city or profile.city or "").strip()[:64] or None,
        contact_method=contact.value,
        photo_file_id=photo_file_id,
        status=ContentStatus.PENDING,
    )
    session.add(ad)
    await session.flush()
    session.add(
        ModerationQueue(item_type=ModerationItemType.ADVERTISEMENT, item_id=ad.id, submitted_by=user.id)
    )
    await session.flush()
    return ad


def render(ad: Advertisement, seller: User | None, public: bool = True) -> str:
    cat = texts.AD_CATEGORIES[AdCategory(ad.category)]
    location = " - ".join(p for p in (ad.country, ad.city) if p) or "—"
    lines = [
        f"🛍 <b>{esc(ad.title)}</b>",
        f"{cat} · 📍 {esc(location)}",
    ]
    if ad.price:
        lines.append(f"💰 السعر: {esc(ad.price)}")
    desc = ad.description
    if ad.photo_file_id and len(desc) > AD_PHOTO_DESC_MAX:  # keep photo captions under Telegram's 1024 limit
        desc = desc[: AD_PHOTO_DESC_MAX - 1].rstrip() + "…"
    lines += ["", esc(desc), ""]
    if ad.contact_method == ContactMethod.USERNAME and seller and seller.username:
        lines.append(f"📞 التواصل: @{esc(seller.username)}")
    else:
        lines.append("📞 التواصل: عبر البوت 🔒")
    if ad.expires_at:
        lines.append(f"⌛ صالح لحدي: {fmt_date(ad.expires_at)}")
    if not public:
        lines.insert(0, f"🗂 <b>مراجعة إعلان #{ad.id}</b>" + (f" · {texts.PHOTO_ATTACHED}" if ad.photo_file_id else "") + "\n")
    lines.append(f"\n#{ad.id} — {texts.BRAND}")
    return "\n".join(lines)


def expiry() -> object:
    return now_utc() + timedelta(days=get_settings().ad_ttl_days)


def _active_cond() -> tuple:
    return (Advertisement.status == ContentStatus.APPROVED, Advertisement.expires_at > now_utc())


async def list_active(session: AsyncSession, category: str, offset: int, limit: int) -> tuple[list[Advertisement], int]:
    cond = (*_active_cond(), Advertisement.category == category)
    total = await session.scalar(select(func.count()).where(*cond)) or 0
    rows = await session.scalars(
        select(Advertisement).where(*cond).order_by(Advertisement.published_at.desc()).offset(offset).limit(limit)
    )
    return list(rows), total


async def get_active(session: AsyncSession, ad_id: int) -> Advertisement | None:
    return await session.scalar(select(Advertisement).where(Advertisement.id == ad_id, *_active_cond()))


async def list_for_user(session: AsyncSession, user: User) -> list[Advertisement]:
    rows = await session.scalars(
        select(Advertisement).where(Advertisement.user_id == user.id).order_by(Advertisement.id.desc()).limit(10)
    )
    return list(rows)


async def withdraw(session: AsyncSession, user: User, ad_id: int) -> Advertisement | None:
    ad = await session.get(Advertisement, ad_id, with_for_update=True)
    if ad is None or ad.user_id != user.id or ad.status not in (ContentStatus.PENDING, ContentStatus.APPROVED):
        return None
    ad.status = ContentStatus.REMOVED
    await session.execute(
        update(ModerationQueue)
        .where(ModerationQueue.item_type == ModerationItemType.ADVERTISEMENT, ModerationQueue.item_id == ad.id,
               ModerationQueue.status == "pending")
        .values(status="withdrawn")
    )
    await session.flush()
    return ad


async def expire_due(session: AsyncSession) -> list[Advertisement]:
    rows = list(
        await session.scalars(
            select(Advertisement).where(
                Advertisement.status == ContentStatus.APPROVED, Advertisement.expires_at <= now_utc()
            )
        )
    )
    for ad in rows:
        ad.status = ContentStatus.EXPIRED
    await session.flush()
    return rows
