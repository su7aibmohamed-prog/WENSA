"""Admin home, stats, audit logs, admins management, channels, banned words, broadcast."""

import asyncio
from typing import Any

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.admin.common import ADMIN_HOME, admin_menu, back_admin
from app.bot.callbacks import AdmCB
from app.bot.filters.roles import HasPermission, IsStaff
from app.bot.forms import Field, FormContext, FormError, FormSpec, register, start_form
from app.bot.keyboards.common import btn, pager
from app.bot.ui import show
from app.core import texts
from app.core.enums import ChannelKey, Permission, Role
from app.models import User
from app.services import admins as admin_service
from app.services import audit, broadcast, notify, settings_store, stats
from app.services.audit import log_action
from app.services.publisher import CHANNEL_LABELS, Publisher
from app.utils.text import esc, truncate

router = Router(name="admin_panel")
router.message.filter(IsStaff())
router.callback_query.filter(IsStaff())

_background: set[asyncio.Task[Any]] = set()
CHANNEL_KEYS = {k.value for k in ChannelKey}


def _role_label(role: Role | None) -> str:
    return texts.ROLE_LABELS.get(role, "") if role else ""


@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext, role: Role | None) -> None:
    await state.clear()
    await message.answer(f"🛠 <b>لوحة الإدارة</b>\nصلاحيتك: {_role_label(role)}", reply_markup=admin_menu(role))


@router.callback_query(AdmCB.filter(F.s == "home"))
async def home(cb: CallbackQuery, state: FSMContext, role: Role | None) -> None:
    await state.clear()
    await show(cb, f"🛠 <b>لوحة الإدارة</b>\nصلاحيتك: {_role_label(role)}", admin_menu(role))


# ---------------- Stats ----------------

@router.callback_query(AdmCB.filter(F.s == "stats"), HasPermission(Permission.VIEW_STATS))
async def show_stats(cb: CallbackQuery, session: AsyncSession) -> None:
    s = await stats.overview(session)
    text = (
        "📊 <b>إحصائيات وَنَسَة</b>\n\n"
        f"👥 المستخدمين: <b>{s['users']}</b> (جديد اليوم: {s['new_today']})\n"
        f"🟢 نشطين آخر 7 أيام: {s['active_7d']}\n"
        f"🚫 محظورين: {s['banned']} · 📵 قافلين البوت: {s['blocked_bot']}\n\n"
        f"💬 مشاركات منشورة: {s['confessions']}\n"
        f"🛍 إعلانات منشورة: {s['ads']}\n"
        f"🗂 في انتظار المراجعة: <b>{s['pending']}</b>\n"
        f"🚩 بلاغات مفتوحة: <b>{s['reports']}</b>\n"
        f"❓ إجابات اليوم: {s['answers_today']}\n"
        f"🤝 دعوات ناجحة: {s['referrals']}"
    )
    await show(cb, text, back_admin([[btn("🔄 تحديث", AdmCB(s="stats"))]]))


# ---------------- Audit logs ----------------

@router.callback_query(AdmCB.filter(F.s == "logs"), HasPermission(Permission.VIEW_LOGS))
async def logs(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession) -> None:
    page = max(callback_data.p, 0)
    rows, total = await audit.recent(session, page * 10, 10)
    if not rows:
        await show(cb, f"📜 <b>سجل الإدارة</b>\n\n{texts.NOTHING_HERE}", back_admin())
        return
    lines = ["📜 <b>سجل الإدارة</b>", ""]
    for r in rows:
        target = f" {r.target_type}#{r.target_id}" if r.target_type else ""
        lines.append(f"<code>{r.created_at:%m-%d %H:%M}</code> · {r.actor_telegram_id or 'system'} · {esc(r.action)}{esc(target)}")
    nav = pager(lambda p: AdmCB(s="logs", p=p), page, total, 10)
    await show(cb, "\n".join(lines), back_admin([nav]))


# ---------------- Admins ----------------

async def _add_admin_submit(ctx: FormContext, v: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    try:
        await admin_service.add_admin(ctx.session, ctx.user.telegram_id, int(v["telegram_id"]), Role(v["role"]))
    except admin_service.AdminError as e:
        raise FormError(str(e)) from e
    return f"✅ اتضاف {v['telegram_id']} كـ {texts.ROLE_LABELS[Role(v['role'])]}", back_admin(back=AdmCB(s="admins"))


register(
    FormSpec(
        name="admin_add",
        title="إضافة مشرف",
        fields=[
            Field("telegram_id", "رقم تيليجرام", "رسل <b>الرقم التعريفي</b> (Telegram numeric ID) للمشرف الجديد.\n"
                  "⚠️ ما بنعتمد على اليوزر نيم للصلاحيات.", kind="int", min_value=1, max_value=10**13),
            Field("role", "الصلاحية", "اختار الصلاحية:", kind="choice",
                  choices=[(Role.ADMIN.value, texts.ROLE_LABELS[Role.ADMIN]), (Role.MODERATOR.value, texts.ROLE_LABELS[Role.MODERATOR])]),
        ],
        on_submit=_add_admin_submit,
        permission=Permission.MANAGE_ADMINS,
        cancel_markup=lambda: back_admin(back=AdmCB(s="admins")),
    )
)


@router.callback_query(AdmCB.filter(F.s == "admins"), HasPermission(Permission.MANAGE_ADMINS))
async def admins(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, state: FSMContext, user: User) -> None:
    if callback_data.a == "add":
        await start_form(cb, state, session, user, "admin_add")
        return
    if callback_data.a == "rm" and callback_data.id:
        try:
            await admin_service.remove_admin(session, user.telegram_id, callback_data.id)
            await cb.answer("✅ اتشال", show_alert=False)
        except admin_service.AdminError as e:
            await cb.answer(str(e), show_alert=True)
    items = await admin_service.list_admins(session)
    lines = ["👑 <b>المشرفين</b>", ""]
    rows = []
    env_ids = set(admin_service.get_settings().admin_ids)
    for a in items:
        lines.append(f"{texts.ROLE_LABELS[Role(a.role)]} · <code>{a.telegram_id}</code>")
        if a.telegram_id not in env_ids and a.telegram_id != user.telegram_id:
            rows.append([btn(f"🗑 شيل {a.telegram_id}", AdmCB(s="admins", a="rm", id=a.telegram_id))])
    rows.append([btn("➕ أضف مشرف", AdmCB(s="admins", a="add"))])
    await show(cb, "\n".join(lines), back_admin(rows))


# ---------------- Channels ----------------

async def _channel_submit(ctx: FormContext, v: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    key = ChannelKey(ctx.ctx["key"])
    if settings_store.parse_chat_id(v["chat"]) is None:
        raise FormError("الصيغة غلط. استخدم رقم القناة (-100...) أو @username")
    await settings_store.set_value(ctx.session, f"channel:{key.value}", v["chat"].strip())
    await log_action(ctx.session, ctx.user.telegram_id, "channel.set", "channel", key.value, {"chat": v["chat"].strip()})
    status = await Publisher(ctx.bot, ctx.session).check(key)
    icon = "✅" if status.ok else "⚠️"
    return f"✅ اتحفظت {CHANNEL_LABELS[key]}\n{icon} {status.detail}", back_admin(back=AdmCB(s="chan"))


register(
    FormSpec(
        name="channel_set",
        title="ضبط القناة",
        fields=[Field("chat", "القناة", "رسل رقم القناة (مثلاً <code>-1001234567890</code>) أو @username للقناة العامة.\n"
                      "لازم تضيف البوت مشرف في القناة بصلاحية النشر والحذف.", max_len=64)],
        on_submit=_channel_submit,
        permission=Permission.CONFIGURE_CHANNELS,
        cancel_markup=lambda: back_admin(back=AdmCB(s="chan")),
    )
)


@router.callback_query(AdmCB.filter(F.s == "chan"), HasPermission(Permission.CONFIGURE_CHANNELS))
async def channels(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, state: FSMContext,
                   user: User, bot: Bot) -> None:
    if callback_data.a == "set" and callback_data.x in CHANNEL_KEYS:
        await start_form(cb, state, session, user, "channel_set", ctx={"key": callback_data.x})
        return
    if callback_data.a == "reset" and callback_data.x in CHANNEL_KEYS:
        await settings_store.delete_value(session, f"channel:{callback_data.x}")
        await log_action(session, user.telegram_id, "channel.reset", "channel", callback_data.x)
    check = callback_data.a == "check"
    publisher = Publisher(bot, session)
    lines = ["⚙️ <b>القنوات</b>", ""]
    rows = []
    for key in ChannelKey:
        chat = await settings_store.get_channel(session, key)
        source = await settings_store.channel_source(session, key)
        src = {"admin": "من اللوحة", "env": "من .env", "none": "—"}[source]
        line = f"<b>{CHANNEL_LABELS[key]}</b>: <code>{esc(chat) if chat else 'ما متضبطة'}</code> ({src})"
        if check:
            st = await publisher.check(key)
            line += f"\n   {'✅' if st.ok else '⚠️'} {st.detail}"
        lines.append(line)
        row = [btn(f"✏️ {CHANNEL_LABELS[key]}", AdmCB(s="chan", a="set", x=key.value))]
        if source == "admin":
            row.append(btn("♻️ الافتراضي", AdmCB(s="chan", a="reset", x=key.value)))
        rows.append(row)
    rows.append([btn("🔎 فحص صلاحيات البوت", AdmCB(s="chan", a="check"))])
    await show(cb, "\n".join(lines), back_admin(rows))


# ---------------- Banned words ----------------

async def _words_submit(ctx: FormContext, v: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    words = sorted({w.strip() for w in v["words"] if w.strip()})
    await settings_store.set_value(ctx.session, "banned_words", "\n".join(words))
    await log_action(ctx.session, ctx.user.telegram_id, "settings.banned_words", details={"count": len(words)})
    return f"✅ اتحفظت {len(words)} كلمة.", back_admin(back=AdmCB(s="words"))


register(
    FormSpec(
        name="words_set",
        title="الكلمات الممنوعة",
        fields=[Field("words", "الكلمات", "رسل القائمة الجديدة كاملة، <b>كل كلمة في سطر</b>:", kind="lines", max_len=40)],
        on_submit=_words_submit,
        permission=Permission.CONFIGURE_CHANNELS,
        preview=lambda v, _l: f"{len(v['words'])} كلمة",
        cancel_markup=lambda: back_admin(back=AdmCB(s="words")),
    )
)


@router.callback_query(AdmCB.filter(F.s == "words"), HasPermission(Permission.CONFIGURE_CHANNELS))
async def words(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, state: FSMContext, user: User) -> None:
    if callback_data.a == "edit":
        await start_form(cb, state, session, user, "words_set")
        return
    current = await settings_store.get_banned_words(session)
    shown = "، ".join(f"<tg-spoiler>{esc(w)}</tg-spoiler>" for w in current) or "—"
    text = f"🚫 <b>الكلمات الممنوعة</b> ({len(current)})\n\n{shown}\n\nالفلتر بيتجاهل التشكيل والحروف المكررة."
    await show(cb, text, back_admin([[btn("✏️ عدّل القائمة", AdmCB(s="words", a="edit"))]]))


# ---------------- Broadcast ----------------

async def _run_broadcast(bot: Bot, factory: async_sessionmaker[AsyncSession], actor: int, text: str) -> None:
    report = await broadcast.run(bot, factory, actor, text)
    await notify.send(
        bot, actor,
        f"📢 <b>الإذاعة خلصت</b>\nالكل: {report.total}\n✅ وصلت: {report.sent}\n📵 قافلين البوت: {report.blocked}\n⚠️ فشلت: {report.failed}",
    )


async def _broadcast_submit(ctx: FormContext, v: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    from app.bot.runtime import get_session_factory

    factory = get_session_factory()
    text = f"📢 <b>من إدارة وَنَسَة</b>\n\n{esc(v['text'])}"
    await log_action(ctx.session, ctx.user.telegram_id, "broadcast.start", details={"length": len(v["text"])})
    await ctx.session.commit()
    task = asyncio.create_task(_run_broadcast(ctx.bot, factory, ctx.user.telegram_id, text))
    _background.add(task)
    task.add_done_callback(_background.discard)
    return "🚀 الإذاعة بدأت. بنرسل ليك تقرير لما تخلص.", back_admin()


register(
    FormSpec(
        name="broadcast",
        title="إذاعة لكل المستخدمين",
        fields=[Field("text", "الرسالة", "اكتب الإعلان الداير ترسله لكل المستخدمين:", min_len=5, max_len=3500)],
        on_submit=_broadcast_submit,
        permission=Permission.BROADCAST,
        preview=lambda v, _l: f"📢 <b>من إدارة وَنَسَة</b>\n\n{esc(truncate(v['text'], 3500))}",
        cancel_markup=back_admin,
    )
)


@router.callback_query(AdmCB.filter(F.s == "bc"), HasPermission(Permission.BROADCAST))
async def broadcast_start(cb: CallbackQuery, session: AsyncSession, state: FSMContext, user: User) -> None:
    await start_form(cb, state, session, user, "broadcast")


__all__ = ["router", "ADMIN_HOME"]
