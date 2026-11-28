"""Moderation queue (confessions + ads) and user reports."""

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.common import back_admin
from app.bot.callbacks import AdmCB
from app.bot.feedback import badges_lines
from app.bot.filters.roles import HasPermission, IsStaff
from app.bot.keyboards.common import btn, pager
from app.bot.ui import show, show_media
from app.core import texts
from app.core.enums import ContentStatus, ModerationItemType, Permission, ReportTarget, Role
from app.models import Advertisement, Confession, User
from app.services import confessions, marketplace, moderation, notify
from app.services import users as user_service
from app.services.admins import can_act_on, role_has
from app.services.audit import log_action
from app.services.moderation import Decision, ModerationError
from app.services.publisher import Publisher, PublishError
from app.utils.text import esc

router = Router(name="admin_moderation")
router.message.filter(IsStaff())
router.callback_query.filter(IsStaff())

MOD = AdmCB(s="mod")
TYPES = {"c": ModerationItemType.CONFESSION, "a": ModerationItemType.ADVERTISEMENT}


@router.callback_query(AdmCB.filter((F.s == "mod") & (F.a == "")), HasPermission(Permission.MODERATE))
async def mod_home(cb: CallbackQuery, session: AsyncSession) -> None:
    conf = await moderation.pending_count(session, ModerationItemType.CONFESSION)
    ads = await moderation.pending_count(session, ModerationItemType.ADVERTISEMENT)
    rows = [
        [btn(f"💬 المشاركات المجهولة ({conf})", AdmCB(s="mod", a="next", x="c"))],
        [btn(f"🛍 الإعلانات ({ads})", AdmCB(s="mod", a="next", x="a"))],
    ]
    await show(cb, "🗂 <b>قائمة المراجعة</b>\n🔒 هوية المرسلين مخفية عن المراجعين.", back_admin(rows))


# Legacy shortcuts used in staff notifications
@router.callback_query(AdmCB.filter((F.s == "mod") & F.a.in_({"conf", "ad"})), HasPermission(Permission.MODERATE))
async def mod_shortcut(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, role: Role | None) -> None:
    await _show_next(cb, session, "c" if callback_data.a == "conf" else "a", 0, role)


async def _show_next(cb: CallbackQuery, session: AsyncSession, t: str, after: int, role: Role | None, note: str = "") -> None:
    item_type = TYPES[t]
    item = await moderation.next_pending(session, item_type, after)
    prefix = f"{note}\n\n" if note else ""
    if item is None:
        await show(cb, f"{prefix}✨ ما في حاجة مستنية المراجعة هنا.", back_admin(back=MOD))
        return
    if item_type is ModerationItemType.CONFESSION:
        conf = await session.get(Confession, item.item_id)
        assert conf is not None
        text, photo = confessions.render_for_moderator(conf), conf.photo_file_id
    else:
        ad = await session.get(Advertisement, item.item_id)
        assert ad is not None
        seller = await session.get(User, ad.user_id)
        text, photo = marketplace.render(ad, seller, public=False), ad.photo_file_id
    i = item.item_id
    rows = [
        [btn("✅ انشر", AdmCB(s="mod", a="ok", id=i, x=t)), btn("❌ ارفض", AdmCB(s="mod", a="rj", id=i, x=t))],
        [btn("🚫 احظر المرسل", AdmCB(s="mod", a="ban", id=i, x=t)), btn("⏭ التالي", AdmCB(s="mod", a="next", id=i, x=t))],
    ]
    if t == "c" and role_has(role, Permission.REVEAL_IDENTITY):
        rows.append([btn("👁 كشف المرسل (يتسجل في السجل)", AdmCB(s="mod", a="reveal", id=i, x=t))])
    body = prefix + text
    if photo and len(body) > 1024:  # caption limit: show the full text first, then the photo with the actions
        await show(cb, body, None)
        body = f"📷 الصورة المرفقة بالعنصر #{i}"
        await show_media(cb, body, back_admin(rows, back=MOD), photo, replace=False)
        return
    await show_media(cb, body, back_admin(rows, back=MOD), photo)


@router.callback_query(AdmCB.filter((F.s == "mod") & (F.a == "next")), HasPermission(Permission.MODERATE))
async def mod_next(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, role: Role | None) -> None:
    if callback_data.x not in TYPES:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    await _show_next(cb, session, callback_data.x, callback_data.id, role)


async def _deliver(bot: Bot, session: AsyncSession, decision: Decision) -> None:
    """Commit first, then notify the content owner (never reveals the moderator)."""
    await session.commit()
    lines = [decision.notify_text] + badges_lines(decision.badges)
    result = await notify.send(bot, decision.owner.telegram_id, "\n".join(lines))
    if result == "blocked":
        await notify.mark_blocked(session, decision.owner.telegram_id)


@router.callback_query(AdmCB.filter((F.s == "mod") & (F.a == "ok")), HasPermission(Permission.MODERATE))
async def mod_approve(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, bot: Bot, user: User,
                      role: Role | None) -> None:
    t = callback_data.x
    publisher = Publisher(bot, session)
    try:
        if t == "c":
            decision = await moderation.approve_confession(session, publisher, user.telegram_id, callback_data.id)
        elif t == "a":
            me = await bot.me()
            decision = await moderation.approve_ad(session, publisher, user.telegram_id, callback_data.id, me.username or "")
        else:
            raise ModerationError(texts.EXPIRED_BUTTON)
    except PublishError as e:
        await session.rollback()
        await cb.answer(f"⚠️ {e.message}", show_alert=True)
        return
    except ModerationError as e:
        await session.rollback()
        await cb.answer(e.message, show_alert=True)
        await _show_next(cb, session, t if t in TYPES else "c", callback_data.id, role)
        return
    await _deliver(bot, session, decision)
    await _show_next(cb, session, t, callback_data.id, role, note=f"✅ اتنشر #{callback_data.id}")


@router.callback_query(AdmCB.filter((F.s == "mod") & (F.a == "rj")), HasPermission(Permission.MODERATE))
async def mod_reject_reasons(cb: CallbackQuery, callback_data: AdmCB) -> None:
    rows = [[btn(label, AdmCB(s="mod", a="rjr", id=callback_data.id, x=f"{callback_data.x}.{key}"))]
            for key, label in texts.REJECT_REASONS.items()]
    await show(cb, f"❌ سبب رفض #{callback_data.id}؟", back_admin(rows, back=AdmCB(s="mod", a="next", x=callback_data.x)))


@router.callback_query(AdmCB.filter((F.s == "mod") & (F.a == "rjr")), HasPermission(Permission.MODERATE))
async def mod_reject(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, bot: Bot, user: User,
                     role: Role | None) -> None:
    t, _, reason = callback_data.x.partition(".")
    if t not in TYPES or reason not in texts.REJECT_REASONS:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    try:
        if t == "c":
            decision = await moderation.reject_confession(session, user.telegram_id, callback_data.id, reason)
        else:
            decision = await moderation.reject_ad(session, user.telegram_id, callback_data.id, reason)
    except ModerationError as e:
        await cb.answer(e.message, show_alert=True)
        await _show_next(cb, session, t, callback_data.id, role)
        return
    await _deliver(bot, session, decision)
    await _show_next(cb, session, t, callback_data.id, role, note=f"❌ اترفض #{callback_data.id}")


@router.callback_query(AdmCB.filter((F.s == "mod") & (F.a == "ban")), HasPermission(Permission.MODERATE))
async def mod_ban_confirm(cb: CallbackQuery, callback_data: AdmCB) -> None:
    rows = [[btn("🚫 أيوة، احظره وارفض المحتوى", AdmCB(s="mod", a="ban2", id=callback_data.id, x=callback_data.x))]]
    await show(cb, "متأكد؟ المرسل حيتحظر من البوت (بدون ما تظهر هويته ليك).",
               back_admin(rows, back=AdmCB(s="mod", a="next", x=callback_data.x)))


@router.callback_query(AdmCB.filter((F.s == "mod") & (F.a == "ban2")), HasPermission(Permission.MODERATE))
async def mod_ban(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, user: User, role: Role | None) -> None:
    t = callback_data.x
    if t not in TYPES:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    owner = await moderation.owner_of(session, TYPES[t], callback_data.id)
    if owner is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    if not await can_act_on(session, user.telegram_id, owner.telegram_id):
        await cb.answer("⛔ المرسل عنده صلاحية إدارية، ما بتقدر تحظره.", show_alert=True)
        return
    try:
        if t == "c":
            await moderation.reject_confession(session, user.telegram_id, callback_data.id, "inappropriate")
        else:
            await moderation.reject_ad(session, user.telegram_id, callback_data.id, "inappropriate")
    except ModerationError:
        pass  # already decided; still allow the ban
    await user_service.ban(session, user.telegram_id, owner, f"moderation:{TYPES[t].value}:{callback_data.id}")
    await session.commit()
    await _show_next(cb, session, t, callback_data.id, role, note="🚫 المرسل اتحظر والمحتوى اترفض.")


@router.callback_query(AdmCB.filter((F.s == "mod") & (F.a == "reveal")), HasPermission(Permission.REVEAL_IDENTITY))
async def mod_reveal(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, user: User) -> None:
    owner = await moderation.owner_of(session, ModerationItemType.CONFESSION, callback_data.id)
    if owner is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    await log_action(session, user.telegram_id, "confession.reveal_identity", "confession", callback_data.id)
    await session.commit()
    await cb.answer(f"المرسل: {owner.telegram_id}\n(العملية اتسجلت في السجل)", show_alert=True)


# ---------------- Reports ----------------

@router.callback_query(AdmCB.filter((F.s == "rep") & (F.a == "")), HasPermission(Permission.MODERATE))
async def reports(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession) -> None:
    page = max(callback_data.p, 0)
    groups, total = await moderation.open_report_groups(session, page * 5, 5)
    if not groups:
        await show(cb, f"🚩 <b>البلاغات</b>\n\n{texts.NOTHING_HERE}", back_admin())
        return
    rows = []
    for g in groups:
        icon = "💬" if g.target_type == ReportTarget.CONFESSION else "🛍"
        rows.append([btn(f"{icon} #{g.target_id} · {g.count} بلاغ", AdmCB(s="rep", a="view", id=g.target_id, x=g.target_type))])
    rows.append(pager(lambda p: AdmCB(s="rep", p=p), page, total, 5))
    await show(cb, f"🚩 <b>البلاغات المفتوحة</b> ({total})", back_admin(rows))


@router.callback_query(AdmCB.filter((F.s == "rep") & (F.a == "view")), HasPermission(Permission.MODERATE))
async def report_view(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession) -> None:
    if callback_data.x == ReportTarget.CONFESSION:
        item = await session.get(Confession, callback_data.id)
        text = confessions.render_for_moderator(item) if item else None
        photo = item.photo_file_id if item else None
    elif callback_data.x == ReportTarget.ADVERTISEMENT:
        ad = await session.get(Advertisement, callback_data.id)
        text = marketplace.render(ad, await session.get(User, ad.user_id), public=False) if ad else None
        item = ad  # type: ignore[assignment]
        photo = ad.photo_file_id if ad else None
    else:
        text, item, photo = None, None, None
    if text is None or item is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    status = texts.STATUS_LABELS.get(ContentStatus(item.status), item.status)
    rows = [
        [btn("🗑 شيل المحتوى", AdmCB(s="rep", a="rm", id=callback_data.id, x=callback_data.x)),
         btn("✅ رفض البلاغات", AdmCB(s="rep", a="ok", id=callback_data.id, x=callback_data.x))],
    ]
    body = f"🚩 بلاغ على المحتوى · {status}\n\n{text}"
    if photo and len(body) > 1024:
        await show(cb, body, None)
        body = f"📷 الصورة المرفقة بالمحتوى #{callback_data.id}"
        await show_media(cb, body, back_admin(rows, back=AdmCB(s="rep")), photo, replace=False)
        return
    await show_media(cb, body, back_admin(rows, back=AdmCB(s="rep")), photo)


@router.callback_query(AdmCB.filter((F.s == "rep") & F.a.in_({"rm", "ok"})), HasPermission(Permission.MODERATE))
async def report_resolve(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, bot: Bot, user: User) -> None:
    if callback_data.x not in {t.value for t in ReportTarget}:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    try:
        msg = await moderation.resolve_reports(
            session, Publisher(bot, session), user.telegram_id, callback_data.x, callback_data.id, callback_data.a == "rm"
        )
    except ModerationError as e:
        await cb.answer(e.message, show_alert=True)
        return
    await session.commit()
    await show(cb, f"{msg}\n\nرجوع للبلاغات 👇", back_admin([[btn("🚩 البلاغات", AdmCB(s="rep"))]]))


__all__ = ["router", "esc"]
