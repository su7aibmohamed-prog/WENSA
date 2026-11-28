"""User management: search, ban/unban, points adjustments."""

from typing import Any

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.common import back_admin
from app.bot.callbacks import AdmCB
from app.bot.filters.roles import HasPermission, IsStaff
from app.bot.forms import Field, FormContext, FormError, FormSpec, register, start_form
from app.bot.keyboards.common import Row, btn
from app.bot.ui import show
from app.core import texts
from app.core.enums import Permission, Role
from app.models import User
from app.repositories import users as repo
from app.services import points
from app.services import users as user_service
from app.services.admins import can_act_on, get_role, role_has
from app.utils.text import esc
from app.utils.timeutil import fmt_date

router = Router(name="admin_users")
router.message.filter(IsStaff())
router.callback_query.filter(IsStaff())


async def user_card(session: AsyncSession, target: User, viewer_role: Role | None) -> tuple[str, InlineKeyboardMarkup]:
    profile = await repo.get_profile(session, target.id)
    stats = await user_service.stats(session, target)
    target_role = await get_role(session, target.telegram_id)
    text = (
        f"👤 <b>{esc(target.display_name)}</b>\n"
        f"ID: <code>{target.telegram_id}</code> · {('@' + esc(target.username)) if target.username else 'بدون يوزر'}\n"
        f"الصلاحية: {texts.ROLE_LABELS.get(target_role, 'مستخدم') if target_role else 'مستخدم'}\n"
        f"📍 {esc(profile.country or '—')} / {esc(profile.city or '—')}\n"
        f"📅 انضم: {fmt_date(target.created_at)} · آخر ظهور: {fmt_date(target.last_seen_at)}\n"
        f"⭐ {target.points} نقطة · 🔥 {target.streak_current} · 🤝 {stats.referrals} دعوة\n"
        f"✍️ مشاركات منشورة: {stats.approved_contributions} · ❓ إجابات: {stats.correct_answers}/{stats.total_answers}\n"
        f"الحالة: {'🚫 محظور — ' + esc(target.ban_reason or '') if target.is_banned else '✅ نشط'}"
        f"{' · 📵 قافل البوت' if target.blocked_bot else ''}"
    )
    rows: list[Row] = []
    tid = target.telegram_id
    if target.is_banned:
        rows.append([btn("✅ فك الحظر", AdmCB(s="users", a="unban", id=tid))])
    else:
        rows.append([btn("🚫 حظر", AdmCB(s="users", a="ban", id=tid))])
    if role_has(viewer_role, Permission.MANAGE_POINTS):
        rows.append([
            btn("➕10", AdmCB(s="users", a="pts", id=tid, x="10")),
            btn("➖10", AdmCB(s="users", a="pts", id=tid, x="-10")),
            btn("✏️ تعديل النقاط", AdmCB(s="users", a="ptsform", id=tid)),
        ])
    rows.append([btn("🔎 بحث تاني", AdmCB(s="users", a="search"))])
    return text, back_admin(rows)


async def _search_submit(ctx: FormContext, v: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    target = await user_service.find_user(ctx.session, v["query"])
    if target is None:
        raise FormError("ما لقينا مستخدم بالرقم أو اليوزر ده.")
    role = await get_role(ctx.session, ctx.user.telegram_id)
    return await user_card(ctx.session, target, role)


register(
    FormSpec(
        name="admin_user_search",
        title="بحث عن مستخدم",
        fields=[Field("query", "البحث", "رسل رقم تيليجرام (ID) أو @username:", min_len=2, max_len=64)],
        on_submit=_search_submit,
        confirm=False,
        permission=Permission.MANAGE_USERS,
        cancel_markup=back_admin,
    )
)


async def _points_submit(ctx: FormContext, v: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    target = await repo.get_by_telegram_id(ctx.session, int(ctx.ctx["tid"]))
    if target is None:
        raise FormError("المستخدم ما موجود.")
    applied = await points.admin_adjust(ctx.session, ctx.user.telegram_id, target, int(v["amount"]), v["note"])
    role = await get_role(ctx.session, ctx.user.telegram_id)
    text, kb = await user_card(ctx.session, target, role)
    return f"✅ اتعدلت النقاط: {applied:+d}\n\n{text}", kb


register(
    FormSpec(
        name="admin_points",
        title="تعديل النقاط",
        fields=[
            Field("amount", "المقدار", "اكتب المقدار (موجب للإضافة، سالب للخصم) مثلاً 25 أو -15:", kind="int",
                  min_value=-10000, max_value=10000, check=lambda v, _: "المقدار ما بيكون صفر." if v == 0 else None),
            Field("note", "السبب", "اكتب سبب التعديل (بيتسجل في السجل):", min_len=3, max_len=200),
        ],
        on_submit=_points_submit,
        permission=Permission.MANAGE_POINTS,
        cancel_markup=back_admin,
    )
)


@router.callback_query(AdmCB.filter((F.s == "users") & F.a.in_({"", "search"})), HasPermission(Permission.MANAGE_USERS))
async def search(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User) -> None:
    await start_form(cb, state, session, user, "admin_user_search")


async def _target(cb: CallbackQuery, session: AsyncSession, actor: User, tid: int) -> User | None:
    target = await repo.get_by_telegram_id(session, tid)
    if target is None:
        await cb.answer("المستخدم ما موجود.", show_alert=True)
        return None
    if not await can_act_on(session, actor.telegram_id, target.telegram_id):
        await cb.answer("⛔ ما بتقدر تعدّل على زول صلاحيته زيك أو أعلى منك.", show_alert=True)
        return None
    return target


@router.callback_query(AdmCB.filter((F.s == "users") & F.a.in_({"ban", "unban"})), HasPermission(Permission.MANAGE_USERS))
async def ban_toggle(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, user: User, role: Role | None) -> None:
    target = await _target(cb, session, user, callback_data.id)
    if target is None:
        return
    if callback_data.a == "ban":
        await user_service.ban(session, user.telegram_id, target, "admin")
    else:
        await user_service.unban(session, user.telegram_id, target)
    text, kb = await user_card(session, target, role)
    await show(cb, text, kb, toast="✅ تم")


@router.callback_query(AdmCB.filter((F.s == "users") & (F.a == "pts")), HasPermission(Permission.MANAGE_POINTS))
async def quick_points(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, user: User, role: Role | None) -> None:
    target = await _target(cb, session, user, callback_data.id)
    if target is None or callback_data.x not in {"10", "-10"}:
        return
    applied = await points.admin_adjust(session, user.telegram_id, target, int(callback_data.x), "quick adjust")
    text, kb = await user_card(session, target, role)
    await show(cb, text, kb, toast=f"{applied:+d}")


@router.callback_query(AdmCB.filter((F.s == "users") & (F.a == "ptsform")), HasPermission(Permission.MANAGE_POINTS))
async def points_form(cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, session: AsyncSession, user: User) -> None:
    target = await _target(cb, session, user, callback_data.id)
    if target is None:
        return
    await start_form(cb, state, session, user, "admin_points", ctx={"tid": target.telegram_id})
