from typing import Any

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import AdmCB, MkCB, Nav, RepCB
from app.bot.forms import Field, FormContext, FormError, FormSpec, register, start_form
from app.bot.keyboards.common import btn, grid, markup, pager
from app.bot.staff import notify_staff
from app.bot.ui import show, show_media
from app.core import texts
from app.core.constants import AD_DESC_MAX, AD_TITLE_MAX, PAGE_SIZE
from app.core.enums import AdCategory, ContactMethod, ContentStatus, ReportTarget
from app.models import Advertisement, User
from app.services import marketplace, notify
from app.services.publisher import Publisher
from app.services.ratelimit import RateLimiter
from app.utils.text import esc, truncate

router = Router(name="market")
BACK = Nav(to="market")


def market_menu() -> InlineKeyboardMarkup:
    cats = [btn(label, MkCB(action="cat", cat=k.value)) for k, label in texts.AD_CATEGORIES.items()]
    rows = grid(cats, 2)
    rows.append([btn(texts.AD_POST, MkCB(action="new")), btn(texts.MY_ADS, MkCB(action="mine"))])
    return markup(rows)


def _back() -> InlineKeyboardMarkup:
    return markup(back=BACK)


async def _submit_ad(ctx: FormContext, v: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    if ctx.limiter is not None and not (await ctx.limiter.hit("advertisement", ctx.user.telegram_id)).allowed:
        raise FormError(texts.RATE_LIMITED)
    ad = await marketplace.submit(
        ctx.session, ctx.user, category=v["category"], title=v["title"], description=v["description"],
        price=v.get("price"), city=v.get("city"), contact_method=v["contact"], photo_file_id=v.get("photo"),
    )
    await ctx.session.commit()
    await notify_staff(
        ctx.bot, ctx.session, f"🛍 إعلان جديد #{ad.id} مستني المراجعة.",
        markup([[btn("🗂 افتح المراجعة", AdmCB(s="mod", a="ad"))]], home=False),
    )
    return texts.AD_SUBMITTED, _back()


register(
    FormSpec(
        name="ad",
        title="إعلان جديد 🛍",
        fields=[
            Field("category", "القسم", "اختار قسم الإعلان:", kind="choice",
                  choices=[(k.value, v) for k, v in texts.AD_CATEGORIES.items()]),
            Field("title", "العنوان", f"اكتب عنوان قصير للإعلان (أقصى حاجة {AD_TITLE_MAX} حرف):", min_len=4, max_len=AD_TITLE_MAX),
            Field("description", "التفاصيل", "اكتب تفاصيل الإعلان (الحالة، المواصفات...).\n⚠️ بدون أرقام تلفونات أو روابط — التواصل بيكون بالطريقة البتختارها.",
                  min_len=10, max_len=AD_DESC_MAX),
            Field("photo", "الصورة", texts.AD_PHOTO_PROMPT, kind="photo", required=False),
            Field("price", "السعر", "السعر كم؟ (مثلاً: 150 دولار) أو اضغط تخطي:", required=False, max_len=64),
            Field("city", "المدينة", "في ياتو مدينة؟ (أو تخطي عشان نستخدم مدينتك في الحساب)", required=False, max_len=64),
            Field("contact", "التواصل", "المشترين يتواصلوا معاك كيف؟", kind="choice",
                  choices=[(k.value, v) for k, v in texts.CONTACT_METHODS.items()]),
        ],
        on_submit=_submit_ad,
        cancel_markup=market_menu,
    )
)


async def _submit_contact(ctx: FormContext, v: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    if ctx.limiter is not None and not (await ctx.limiter.hit("contact", ctx.user.telegram_id)).allowed:
        raise FormError(texts.RATE_LIMITED)
    ad = await marketplace.get_active(ctx.session, int(ctx.ctx["ad_id"]))
    if ad is None:
        raise FormError(texts.AD_NOT_AVAILABLE)
    seller = await ctx.session.get(User, ad.user_id)
    if seller is None or seller.is_banned:
        raise FormError(texts.AD_NOT_AVAILABLE)
    buyer = ctx.user
    who = f'<a href="tg://user?id={buyer.telegram_id}">{esc(buyer.display_name)}</a>'
    if buyer.username:
        who += f" (@{esc(buyer.username)})"
    text = texts.CONTACT_TO_SELLER.format(title=esc(ad.title), buyer=who, text=esc(v["text"]))
    result = await notify.send(ctx.bot, seller.telegram_id, text)
    if result != "ok":
        if result == "blocked":
            await notify.mark_blocked(ctx.session, seller.telegram_id)
        return texts.CONTACT_FAILED, _back()
    return texts.CONTACT_SENT, _back()


register(
    FormSpec(
        name="contact",
        title="رسالة للبائع 📩",
        fields=[Field("text", "الرسالة", texts.CONTACT_PROMPT, min_len=2, max_len=500)],
        on_submit=_submit_contact,
        confirm=False,
        cancel_markup=market_menu,
    )
)


@router.callback_query(Nav.filter(F.to == "market"))
async def menu(cb: CallbackQuery) -> None:
    await show(cb, texts.MARKET_MENU, market_menu())


@router.callback_query(MkCB.filter(F.action == "cat"))
async def category(cb: CallbackQuery, callback_data: MkCB, session: AsyncSession) -> None:
    try:
        cat = AdCategory(callback_data.cat)
    except ValueError:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    page = max(callback_data.page, 0)
    items, total = await marketplace.list_active(session, cat.value, page * PAGE_SIZE, PAGE_SIZE)
    title = texts.AD_CATEGORIES[cat]
    if not items:
        await show(cb, f"<b>{title}</b>\n\n{texts.NOTHING_HERE}", _back())
        return
    rows = [[btn(truncate(f"{a.title} · {a.price or ''}".strip(" ·"), 45), MkCB(action="view", cat=cat.value, id=a.id, page=page))] for a in items]
    rows.append(pager(lambda p: MkCB(action="cat", cat=cat.value, page=p), page, total, PAGE_SIZE))
    await show(cb, f"<b>{title}</b> ({total})", markup(rows, back=BACK))


@router.callback_query(MkCB.filter(F.action == "view"))
async def view(cb: CallbackQuery, callback_data: MkCB, session: AsyncSession, user: User) -> None:
    ad = await marketplace.get_active(session, callback_data.id)
    back = MkCB(action="cat", cat=callback_data.cat, page=callback_data.page)
    if ad is None:
        await show(cb, texts.AD_NOT_AVAILABLE, markup(back=back))
        return
    seller = await session.get(User, ad.user_id)
    rows = []
    if ad.contact_method == ContactMethod.RELAY and ad.user_id != user.id:
        rows.append([btn("📩 تواصل مع المعلن", MkCB(action="contact", id=ad.id))])
    if ad.user_id != user.id:
        rows.append([btn(texts.REPORT_BUTTON, RepCB(target=ReportTarget.ADVERTISEMENT, id=ad.id))])
    await show_media(cb, marketplace.render(ad, seller), markup(rows, back=back), ad.photo_file_id)


@router.callback_query(MkCB.filter(F.action == "new"))
async def new_ad(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User,
                 limiter: RateLimiter | None = None) -> None:
    if limiter is not None and not await limiter.peek("advertisement", user.telegram_id):
        await cb.answer(texts.RATE_LIMITED, show_alert=True)
        return
    await start_form(cb, state, session, user, "ad")


@router.callback_query(MkCB.filter(F.action == "mine"))
async def my_ads(cb: CallbackQuery, session: AsyncSession, user: User) -> None:
    ads = await marketplace.list_for_user(session, user)
    if not ads:
        await show(cb, f"<b>{texts.MY_ADS}</b>\n\n{texts.NOTHING_HERE}", _back())
        return
    lines = [f"<b>{texts.MY_ADS}</b>", ""]
    rows = []
    for a in ads:
        lines.append(f"#{a.id} · {esc(truncate(a.title, 40))} · {texts.STATUS_LABELS.get(ContentStatus(a.status), a.status)}")
        if a.status in (ContentStatus.PENDING, ContentStatus.APPROVED):
            rows.append([btn(f"🗑 اسحب #{a.id}", MkCB(action="withdraw", id=a.id))])
    await show(cb, "\n".join(lines), markup(rows, back=BACK))


@router.callback_query(MkCB.filter(F.action == "withdraw"))
async def withdraw(cb: CallbackQuery, callback_data: MkCB, session: AsyncSession, user: User, bot: Bot) -> None:
    ad = await marketplace.withdraw(session, user, callback_data.id)
    if ad is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    await Publisher(bot, session).delete(ad.channel_chat_id, ad.channel_message_id)
    await cb.answer("🗑 اتسحب الإعلان", show_alert=False)
    await my_ads(cb, session, user)


async def open_contact(event: Message | CallbackQuery, session: AsyncSession, user: User, ad_id: int) -> None:
    ad: Advertisement | None = await marketplace.get_active(session, ad_id)
    if ad is None or ad.contact_method != ContactMethod.RELAY:
        await show(event, texts.AD_NOT_AVAILABLE, market_menu())
        return
    if ad.user_id == user.id:
        await show(event, "ده إعلانك إنت 🙂", market_menu())
        return
    kb = markup([[btn(texts.CONTACT_AGREE, MkCB(action="agree", id=ad.id))]], back=BACK)
    await show(event, texts.CONTACT_CONSENT.format(title=esc(ad.title)), kb)


@router.callback_query(MkCB.filter(F.action == "contact"))
async def contact(cb: CallbackQuery, callback_data: MkCB, session: AsyncSession, user: User) -> None:
    await open_contact(cb, session, user, callback_data.id)


@router.callback_query(MkCB.filter(F.action == "agree"))
async def agree(cb: CallbackQuery, callback_data: MkCB, state: FSMContext, session: AsyncSession, user: User,
                limiter: RateLimiter | None = None) -> None:
    ad = await marketplace.get_active(session, callback_data.id)
    if ad is None or ad.user_id == user.id:
        await cb.answer(texts.AD_NOT_AVAILABLE, show_alert=True)
        return
    if limiter is not None and not await limiter.peek("contact", user.telegram_id):
        await cb.answer(texts.RATE_LIMITED, show_alert=True)
        return
    await start_form(cb, state, session, user, "contact", ctx={"ad_id": ad.id})
