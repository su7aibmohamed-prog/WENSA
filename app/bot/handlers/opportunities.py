from aiogram import F, Router
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import Nav, OppCB
from app.bot.keyboards.common import btn, grid, markup, pager, url_btn
from app.bot.ui import show
from app.core import texts
from app.core.constants import PAGE_SIZE
from app.core.enums import OpportunityCategory
from app.models import Opportunity
from app.services import catalog
from app.utils.text import esc, truncate
from app.utils.timeutil import fmt_date

router = Router(name="opportunities")


def render_opportunity(o: Opportunity) -> str:
    cat = texts.OPP_KINDS.get(OpportunityCategory(o.category), o.category)
    lines = [f"💼 <b>{esc(o.title)}</b>", cat, "", esc(o.description), ""]
    lines.append(f"📍 المكان: {esc(o.location) if o.location else '—'}")
    lines.append(f"⏰ آخر موعد: {fmt_date(o.deadline) if o.deadline else 'مفتوح'}")
    if o.link:
        lines.append(f"🔗 التقديم: {esc(o.link)}")
    return "\n".join(lines)


@router.callback_query(Nav.filter(F.to == "opps"))
async def menu(cb: CallbackQuery) -> None:
    buttons = [btn(label, OppCB(action="cat", cat=k.value)) for k, label in texts.OPP_KINDS.items()]
    await show(cb, texts.OPPS_MENU, markup(grid(buttons, 2)))


@router.callback_query(OppCB.filter(F.action == "cat"))
async def category(cb: CallbackQuery, callback_data: OppCB, session: AsyncSession) -> None:
    try:
        cat = OpportunityCategory(callback_data.cat)
    except ValueError:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    page = max(callback_data.page, 0)
    items, total = await catalog.page(
        session, "opportunity", page * PAGE_SIZE, PAGE_SIZE, *catalog.opportunity_filters(cat.value)
    )
    title = texts.OPP_KINDS[cat]
    if not items:
        await show(cb, f"<b>{title}</b>\n\n{texts.NOTHING_HERE}", markup(back=Nav(to="opps")))
        return
    rows = [[btn(truncate(o.title, 40), OppCB(action="view", cat=cat.value, id=o.id, page=page))] for o in items]
    rows.append(pager(lambda p: OppCB(action="cat", cat=cat.value, page=p), page, total, PAGE_SIZE))
    await show(cb, f"<b>{title}</b> ({total})\nاختار فرصة عشان تشوف التفاصيل 👇", markup(rows, back=Nav(to="opps")))


@router.callback_query(OppCB.filter(F.action == "view"))
async def view(cb: CallbackQuery, callback_data: OppCB, session: AsyncSession) -> None:
    o = await catalog.get_active(session, "opportunity", callback_data.id)
    back = OppCB(action="cat", cat=callback_data.cat, page=callback_data.page)
    if o is None:
        await show(cb, texts.NOTHING_HERE, markup(back=back))
        return
    rows = [[url_btn("📝 قدّم هسي", o.link)]] if o.link else []
    await show(cb, render_opportunity(o), markup(rows, back=back))
