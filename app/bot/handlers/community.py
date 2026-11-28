from aiogram import F, Router
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import CmCB, Nav, PrCB
from app.bot.keyboards.common import btn, markup, pager, url_btn
from app.bot.ui import show
from app.core import texts
from app.core.constants import PAGE_SIZE
from app.models import Community, Event, Interest, User
from app.repositories import users as user_repo
from app.services import catalog
from app.utils.text import esc, truncate
from app.utils.timeutil import fmt_date

router = Router(name="community")
BACK = Nav(to="community")


def community_menu():  # type: ignore[no-untyped-def]
    rows = [
        [btn(texts.COMMUNITY_SUGGESTED, CmCB(action="suggested")), btn(texts.COMMUNITY_ALL, CmCB(action="all"))],
        [btn(texts.COMMUNITY_CITY, CmCB(action="city")), btn(texts.COMMUNITY_EVENTS, CmCB(action="events"))],
        [btn(texts.COMMUNITY_INTERESTS, PrCB(action="interests"))],
    ]
    return markup(rows)


@router.callback_query(Nav.filter(F.to == "community"))
async def menu(cb: CallbackQuery) -> None:
    await show(cb, texts.COMMUNITY_MENU, community_menu())


def _list_rows(items: list[Community], back_action: str, page: int) -> list:
    return [[btn(truncate(c.name, 40), CmCB(action=f"v{back_action}", id=c.id, page=page))] for c in items]


@router.callback_query(CmCB.filter(F.action == "suggested"))
async def suggested(cb: CallbackQuery, session: AsyncSession, user: User) -> None:
    items = await catalog.suggested_communities(session, user)
    if not items:
        hint = "\n\n💡 اختار اهتماماتك ومدينتك من «👤 حسابي» عشان نقترح ليك مجتمعات."
        await show(cb, f"<b>{texts.COMMUNITY_SUGGESTED}</b>\n\n{texts.NOTHING_HERE}{hint}",
                   markup([[btn(texts.COMMUNITY_INTERESTS, PrCB(action="interests"))]], back=BACK))
        return
    await show(cb, f"<b>{texts.COMMUNITY_SUGGESTED}</b>", markup(_list_rows(items, "s", 0), back=BACK))


@router.callback_query(CmCB.filter(F.action == "all"))
async def all_communities(cb: CallbackQuery, callback_data: CmCB, session: AsyncSession) -> None:
    page = max(callback_data.page, 0)
    items, total = await catalog.page(session, "community", page * PAGE_SIZE, PAGE_SIZE)
    if not items:
        await show(cb, f"<b>{texts.COMMUNITY_ALL}</b>\n\n{texts.NOTHING_HERE}", markup(back=BACK))
        return
    rows = _list_rows(items, "a", page)
    rows.append(pager(lambda p: CmCB(action="all", page=p), page, total, PAGE_SIZE))
    await show(cb, f"<b>{texts.COMMUNITY_ALL}</b> ({total})", markup(rows, back=BACK))


@router.callback_query(CmCB.filter(F.action.in_({"vs", "va"})))
async def view(cb: CallbackQuery, callback_data: CmCB, session: AsyncSession) -> None:
    c = await catalog.get_active(session, "community", callback_data.id)
    back = CmCB(action="suggested") if callback_data.action == "vs" else CmCB(action="all", page=callback_data.page)
    if c is None:
        await show(cb, texts.NOTHING_HERE, markup(back=back))
        return
    interest = await session.get(Interest, c.interest_id) if c.interest_id else None
    lines = [f"👥 <b>{esc(c.name)}</b>", "", esc(c.description), ""]
    if interest:
        lines.append(f"🎯 {interest.emoji} {esc(interest.name)}")
    loc = " - ".join(p for p in (c.country, c.city) if p)
    if loc:
        lines.append(f"📍 {esc(loc)}")
    rows = [[url_btn("➕ انضم للمجموعة", c.invite_link)]] if c.invite_link else []
    await show(cb, "\n".join(lines), markup(rows, back=back))


@router.callback_query(CmCB.filter(F.action == "city"))
async def city(cb: CallbackQuery, session: AsyncSession, user: User) -> None:
    city_name, count, top = await catalog.city_stats(session, user)
    profile = await user_repo.get_profile(session, user.id)
    if city_name is None:
        text = f"<b>{texts.COMMUNITY_CITY}</b>\n\nحدد مدينتك من «👤 حسابي» الأول 🏙"
        await show(cb, text, markup([[btn("🏙 حدد مدينتي", PrCB(action="city"))]], back=BACK))
        return
    lines = [f"<b>{texts.COMMUNITY_CITY}</b> — {esc(city_name)}", ""]
    lines.append(f"👥 أعضاء ونسة الظاهرين في مدينتك: <b>{count}</b>")
    if top:
        lines.append("\n🎯 أكتر اهتمامات عندهم:")
        lines += [f"{i.emoji} {esc(i.name)} ({n})" for i, n in top]
    lines.append("\n🔒 بنعرض أرقام إجمالية بس — ما في أي بيانات شخصية.")
    vis = "✅ ظاهر" if profile.show_in_city_stats else "🙈 مخفي"
    lines.append(f"وضعك: {vis}")
    rows = [[btn("🔁 غيّر ظهوري", PrCB(action="visibility"))]]
    await show(cb, "\n".join(lines), markup(rows, back=BACK))


@router.callback_query(CmCB.filter(F.action == "events"))
async def events(cb: CallbackQuery, callback_data: CmCB, session: AsyncSession, user: User) -> None:
    page = max(callback_data.page, 0)
    profile = await user_repo.get_profile(session, user.id)
    items, total = await catalog.upcoming_events(session, page * PAGE_SIZE, PAGE_SIZE, profile.country)
    if not items:
        await show(cb, f"<b>{texts.COMMUNITY_EVENTS}</b>\n\n{texts.NOTHING_HERE}", markup(back=BACK))
        return
    rows = [[btn(f"📅 {fmt_date(e.event_date)} · {truncate(e.title, 30)}", CmCB(action="event", id=e.id, page=page))] for e in items]
    rows.append(pager(lambda p: CmCB(action="events", page=p), page, total, PAGE_SIZE))
    await show(cb, f"<b>{texts.COMMUNITY_EVENTS}</b>", markup(rows, back=BACK))


@router.callback_query(CmCB.filter(F.action == "event"))
async def event_view(cb: CallbackQuery, callback_data: CmCB, session: AsyncSession) -> None:
    e: Event | None = await catalog.get_active(session, "event", callback_data.id)
    back = CmCB(action="events", page=callback_data.page)
    if e is None:
        await show(cb, texts.NOTHING_HERE, markup(back=back))
        return
    loc = " - ".join(p for p in (e.country, e.city) if p) or "أونلاين / غير محدد"
    text = f"📅 <b>{esc(e.title)}</b>\n🗓 {fmt_date(e.event_date)} · 📍 {esc(loc)}\n\n{esc(e.description)}"
    rows = [[url_btn("🔗 التفاصيل والتسجيل", e.link)]] if e.link else []
    await show(cb, text, markup(rows, back=back))
