"""Generic admin CRUD for curated catalog content, with channel publishing."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.common import back_admin
from app.bot.callbacks import AdmCB
from app.bot.filters.roles import HasPermission, IsStaff
from app.bot.forms import Field, FormContext, FormError, FormSpec, register, start_form
from app.bot.handlers.directory import render_entry
from app.bot.handlers.opportunities import render_opportunity
from app.bot.keyboards.channel import open_bot_markup
from app.bot.keyboards.common import btn, pager
from app.bot.ui import show
from app.core import texts
from app.core.constants import PAGE_SIZE
from app.core.enums import ChannelKey, CultureKind, LoungeKind, Permission
from app.models import Interest, Poll, User
from app.repositories.users import all_interests
from app.services import catalog, settings_store
from app.services.audit import log_action
from app.services.publisher import Publisher, PublishError
from app.utils.text import esc, truncate
from app.utils.timeutil import fmt_date, today_local

router = Router(name="admin_content")
router.message.filter(IsStaff())
router.callback_query.filter(IsStaff())


def _future_date(v: Any, _: dict[str, Any]) -> str | None:
    return "التاريخ لازم يكون اليوم أو بعده." if v and date.fromisoformat(v) < today_local() else None


def _opts_check(v: Any, _: dict[str, Any]) -> str | None:
    return None if 2 <= len(v) <= 6 else "لازم من 2 لـ 6 اختيارات (كل اختيار في سطر)."


async def _interest_choices(session: AsyncSession, _u: User, _v: dict[str, Any]) -> list[tuple[str, str]]:
    return [("0", "بدون")] + [(str(i.id), f"{i.emoji} {i.name}") for i in await all_interests(session)]


@dataclass
class CatalogType:
    kind: str
    title: str
    fields: list[Field]
    label: Callable[[Any], str]
    render: Callable[[Any], str]
    channel: ChannelKey | None = None


def _render_simple(title_attr: str, body_attr: str) -> Callable[[Any], str]:
    return lambda o: f"<b>{esc(getattr(o, title_attr))}</b>\n\n{esc(getattr(o, body_attr))}"


def _render_poll(p: Poll) -> str:
    return f"📊 <b>{esc(p.question)}</b>\n\n" + "\n".join(f"• {esc(o)}" for o in p.options)


def _render_lounge(o: Any) -> str:
    return f"{texts.LOUNGE_KINDS[LoungeKind(o.kind)]}\n\n{esc(o.content)}\n\n— {texts.BRAND}"


def _render_event(e: Any) -> str:
    loc = " - ".join(p for p in (e.country, e.city) if p) or "—"
    link = f"\n🔗 {esc(e.link)}" if e.link else ""
    return f"📅 <b>{esc(e.title)}</b>\n🗓 {fmt_date(e.event_date)} · 📍 {esc(loc)}\n\n{esc(e.description)}{link}"


def _render_community(c: Any) -> str:
    link = f"\n🔗 {esc(c.invite_link)}" if c.invite_link else ""
    loc = " - ".join(p for p in (c.country, c.city) if p) or "—"
    return f"👥 <b>{esc(c.name)}</b>\n📍 {esc(loc)}\n\n{esc(c.description)}{link}"


def _render_culture(c: Any) -> str:
    link = f"\n🔗 {esc(c.link)}" if c.link else ""
    return f"{texts.CULTURE_KINDS[CultureKind(c.kind)]}\n<b>{esc(c.title)}</b>\n\n{esc(c.content)}{link}"


REGISTRY: dict[str, CatalogType] = {
    "opportunity": CatalogType(
        "opportunity", "💼 الفرص",
        [
            Field("category", "النوع", "نوع الفرصة:", kind="choice", choices=[(k.value, v) for k, v in texts.OPP_KINDS.items()]),
            Field("title", "العنوان", "عنوان الفرصة:", min_len=4, max_len=160),
            Field("description", "الوصف", "وصف الفرصة والشروط:", min_len=10, max_len=3000),
            Field("location", "المكان", "المكان (مدينة/بلد/عن بُعد):", required=False, max_len=120),
            Field("deadline", "آخر موعد", "آخر موعد للتقديم (YYYY-MM-DD):", kind="date", required=False, check=_future_date),
            Field("link", "رابط التقديم", "رابط التقديم (https://...):", kind="url", required=False),
        ],
        lambda o: o.title, render_opportunity, ChannelKey.OPPORTUNITIES,
    ),
    "lounge": CatalogType(
        "lounge", "☕ الونسة",
        [
            Field("kind", "النوع", "نوع المحتوى:", kind="choice", choices=[(k.value, v) for k, v in texts.LOUNGE_KINDS.items()]),
            Field("content", "المحتوى", "اكتب المحتوى:", min_len=3, max_len=2000),
        ],
        lambda o: f"{texts.LOUNGE_KINDS[LoungeKind(o.kind)]} · {o.content}", _render_lounge, ChannelKey.ENTERTAINMENT,
    ),
    "poll": CatalogType(
        "poll", "📊 التصويت",
        [
            Field("question", "السؤال", "سؤال التصويت:", min_len=5, max_len=300),
            Field("options", "الاختيارات", "الاختيارات، <b>كل اختيار في سطر</b> (2-6):", kind="lines", max_len=60, check=_opts_check),
        ],
        lambda o: o.question, _render_poll, ChannelKey.ENTERTAINMENT,
    ),
    "culture": CatalogType(
        "culture", "🎵 الفن والثقافة",
        [
            Field("kind", "النوع", "النوع:", kind="choice", choices=[(k.value, v) for k, v in texts.CULTURE_KINDS.items()]),
            Field("title", "العنوان", "العنوان (اسم الفنان/القصيدة...):", min_len=2, max_len=160),
            Field("content", "المحتوى", "المحتوى (نبذة، أبيات، معلومة):", min_len=5, max_len=3000),
            Field("link", "الرابط", "رابط من مصدر رسمي/مرخّص (https://) — ما نرفع موسيقى بدون إذن:", kind="url", required=False),
        ],
        lambda o: o.title, _render_culture, ChannelKey.ENTERTAINMENT,
    ),
    "directory": CatalogType(
        "directory", "📍 الدليل",
        [
            Field("kind", "النوع", "النوع:", kind="choice", choices=[(k.value, v) for k, v in texts.DIRECTORY_KINDS.items()]),
            Field("name", "الاسم", "الاسم:", min_len=2, max_len=160),
            Field("description", "الوصف", "الوصف:", min_len=5, max_len=2000),
            Field("country", "البلد", "البلد:", min_len=2, max_len=64),
            Field("city", "المدينة", "المدينة:", required=False, max_len=64),
            Field("contact", "التواصل", "وسيلة التواصل العامة (موقع/صفحة/تلفون عمل):", required=False, max_len=300),
        ],
        lambda o: f"{o.name} · {o.city or o.country}", render_entry, None,
    ),
    "community": CatalogType(
        "community", "👥 المجتمعات",
        [
            Field("name", "الاسم", "اسم المجتمع/المجموعة:", min_len=2, max_len=120),
            Field("description", "الوصف", "الوصف:", min_len=5, max_len=1500),
            Field("interest_id", "الاهتمام", "الاهتمام المرتبط:", kind="choice", choices=_interest_choices),
            Field("country", "البلد", "البلد (أو تخطي):", required=False, max_len=64),
            Field("city", "المدينة", "المدينة (أو تخطي):", required=False, max_len=64),
            Field("invite_link", "رابط الانضمام", "رابط الانضمام (https://t.me/...):", kind="url", required=False),
        ],
        lambda o: o.name, _render_community, None,
    ),
    "event": CatalogType(
        "event", "📅 الفعاليات",
        [
            Field("title", "العنوان", "عنوان الفعالية:", min_len=3, max_len=160),
            Field("description", "الوصف", "الوصف:", min_len=5, max_len=2000),
            Field("event_date", "التاريخ", "التاريخ (YYYY-MM-DD):", kind="date", check=_future_date),
            Field("country", "البلد", "البلد (أو تخطي لو أونلاين):", required=False, max_len=64),
            Field("city", "المدينة", "المدينة (أو تخطي):", required=False, max_len=64),
            Field("link", "الرابط", "رابط التسجيل/التفاصيل:", kind="url", required=False),
        ],
        lambda o: f"{fmt_date(o.event_date)} · {o.title}", _render_event, ChannelKey.MAIN,
    ),
}

DATE_FIELDS = {"deadline", "event_date"}


def _to_model(values: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in values.items():
        if k in DATE_FIELDS:
            out[k] = date.fromisoformat(v) if v else None
        elif k == "interest_id":
            out[k] = int(v) or None if v is not None else None
        else:
            out[k] = v
    return out


def _make_submit(ct: CatalogType) -> Callable[[FormContext, dict[str, Any]], Any]:
    async def submit(ctx: FormContext, values: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
        data = _to_model(values)
        if ctx.ctx.get("id"):
            if any(f.required and data.get(f.key) in (None, "") for f in ct.fields if f.key in data):
                raise FormError("الحقل ده مطلوب.")
            obj = await catalog.update_fields(ctx.session, ctx.user.telegram_id, ct.kind, int(ctx.ctx["id"]), data)
            if obj is None:
                raise FormError(texts.NOTHING_HERE)
            note = "✅ اتعدّل."
            if getattr(obj, "channel_message_id", None) and ct.channel:
                chat = await settings_store.get_channel(ctx.session, ct.channel)
                try:
                    await ctx.bot.edit_message_text(text=ct.render(obj), chat_id=chat, message_id=obj.channel_message_id,
                                                    disable_web_page_preview=True)
                    note += " والمنشور في القناة اتحدّث."
                except TelegramAPIError:
                    note += " (ما قدرنا نحدّث منشور القناة)"
        else:
            if ct.kind == "poll":
                await ctx.session.execute(update(Poll).where(Poll.is_active.is_(True)).values(is_active=False))
            obj = await catalog.create(ctx.session, ctx.user.telegram_id, ct.kind, data)
            note = "✅ اتضاف."
        text, kb = _item_view(ct, obj)
        return f"{note}\n\n{text}", kb

    return submit


for _ct in REGISTRY.values():
    register(
        FormSpec(
            name=f"cat_{_ct.kind}",
            title=_ct.title,
            fields=_ct.fields,
            on_submit=_make_submit(_ct),
            permission=Permission.MANAGE_CONTENT,
            cancel_markup=(lambda k=_ct.kind: back_admin(back=AdmCB(s="cat", x=k))),
        )
    )


def _item_view(ct: CatalogType, obj: Any) -> tuple[str, InlineKeyboardMarkup]:
    rows = [[btn(f"✏️ {f.label}", AdmCB(s="cat", a="edf", id=obj.id, x=f"{ct.kind}.{f.key}"))] for f in ct.fields]
    rows = [sum(rows[i : i + 2], []) for i in range(0, len(rows), 2)]
    if ct.channel:
        rows.append([btn("📢 انشر في القناة", AdmCB(s="cat", a="pub", id=obj.id, x=ct.kind))])
    rows.append([btn("🗑 احذف", AdmCB(s="cat", a="del", id=obj.id, x=ct.kind))])
    return f"🆔 #{obj.id}\n\n{ct.render(obj)}", back_admin(rows, back=AdmCB(s="cat", x=ct.kind))


def _ct(cb_x: str) -> CatalogType | None:
    return REGISTRY.get(cb_x.split(".")[0])


@router.callback_query(AdmCB.filter((F.s == "cat") & (F.a == "")), HasPermission(Permission.MANAGE_CONTENT))
async def list_items(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession) -> None:
    ct = _ct(callback_data.x)
    if ct is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    page = max(callback_data.p, 0)
    items, total = await catalog.page(session, ct.kind, page * PAGE_SIZE, PAGE_SIZE)
    rows = [[btn(f"#{o.id} {truncate(ct.label(o), 40)}", AdmCB(s="cat", a="view", id=o.id, x=ct.kind))] for o in items]
    rows.append(pager(lambda p: AdmCB(s="cat", x=ct.kind, p=p), page, total, PAGE_SIZE))
    rows.append([btn("➕ أضف جديد", AdmCB(s="cat", a="add", x=ct.kind))])
    body = f"العدد: {total}" if total else texts.NOTHING_HERE
    await show(cb, f"<b>{ct.title}</b>\n{body}", back_admin(rows))


@router.callback_query(AdmCB.filter((F.s == "cat") & (F.a == "add")), HasPermission(Permission.MANAGE_CONTENT))
async def add_item(cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, session: AsyncSession, user: User) -> None:
    ct = _ct(callback_data.x)
    if ct is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    await start_form(cb, state, session, user, f"cat_{ct.kind}")


@router.callback_query(AdmCB.filter((F.s == "cat") & (F.a == "view")), HasPermission(Permission.MANAGE_CONTENT))
async def view_item(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession) -> None:
    ct = _ct(callback_data.x)
    obj = await catalog.get_active(session, ct.kind, callback_data.id) if ct else None
    if ct is None or obj is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    text, kb = _item_view(ct, obj)
    await show(cb, text, kb)


@router.callback_query(AdmCB.filter((F.s == "cat") & (F.a == "edf")), HasPermission(Permission.MANAGE_CONTENT))
async def edit_field(cb: CallbackQuery, callback_data: AdmCB, state: FSMContext, session: AsyncSession, user: User) -> None:
    kind, _, key = callback_data.x.partition(".")
    ct = REGISTRY.get(kind)
    if ct is None or key not in {f.key for f in ct.fields} or await catalog.get_active(session, kind, callback_data.id) is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    await start_form(cb, state, session, user, f"cat_{kind}", ctx={"id": callback_data.id}, only=[key])


@router.callback_query(AdmCB.filter((F.s == "cat") & (F.a == "del")), HasPermission(Permission.MANAGE_CONTENT))
async def delete_confirm(cb: CallbackQuery, callback_data: AdmCB) -> None:
    ct = _ct(callback_data.x)
    if ct is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    rows = [[btn("🗑 أيوة احذف", AdmCB(s="cat", a="del2", id=callback_data.id, x=ct.kind))]]
    await show(cb, f"متأكد من حذف #{callback_data.id}؟", back_admin(rows, back=AdmCB(s="cat", a="view", id=callback_data.id, x=ct.kind)))


@router.callback_query(AdmCB.filter((F.s == "cat") & (F.a == "del2")), HasPermission(Permission.MANAGE_CONTENT))
async def delete_item(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, user: User, bot: Bot) -> None:
    ct = _ct(callback_data.x)
    obj = await catalog.deactivate(session, user.telegram_id, ct.kind, callback_data.id) if ct else None
    if ct is None or obj is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    if getattr(obj, "channel_message_id", None) and ct.channel:
        chat = await settings_store.get_channel(session, ct.channel)
        await Publisher(bot, session).delete(chat, obj.channel_message_id)
    await show(cb, f"🗑 اتحذف #{obj.id}", back_admin([[btn(ct.title, AdmCB(s="cat", x=ct.kind))]]))


@router.callback_query(AdmCB.filter((F.s == "cat") & (F.a == "pub")), HasPermission(Permission.MANAGE_CONTENT))
async def publish_item(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, user: User, bot: Bot) -> None:
    ct = _ct(callback_data.x)
    obj = await catalog.get_active(session, ct.kind, callback_data.id) if ct else None
    if ct is None or obj is None or ct.channel is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    me = await bot.me()
    kb = None
    if ct.kind == "poll":
        kb = open_bot_markup(me.username or "", "start", "🗳 صوّت في البوت")
    elif ct.kind == "opportunity":
        kb = open_bot_markup(me.username or "", "start", "💼 فرص أكتر في وَنَسَة")
    try:
        published = await Publisher(bot, session).publish(ct.channel, ct.render(obj), kb)
    except PublishError as e:
        await cb.answer(f"⚠️ {e.message}", show_alert=True)
        return
    if hasattr(obj, "channel_message_id"):
        obj.channel_message_id = published.message_id
    await log_action(session, user.telegram_id, f"{ct.kind}.publish", ct.kind, obj.id)
    await cb.answer("📢 اتنشر في القناة ✅", show_alert=True)


__all__ = ["router", "REGISTRY", "Interest"]
