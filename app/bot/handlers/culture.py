from aiogram import F, Router
from aiogram.types import CallbackQuery
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import CuCB, Nav
from app.bot.keyboards.common import btn, grid, markup, pager, url_btn
from app.bot.ui import show
from app.core import texts
from app.core.constants import PAGE_SIZE
from app.core.enums import CultureKind
from app.models import CultureItem
from app.services import catalog
from app.utils.text import esc, truncate

router = Router(name="culture")


@router.callback_query(Nav.filter(F.to == "culture"))
async def menu(cb: CallbackQuery) -> None:
    buttons = [btn(label, CuCB(action="kind", kind=k.value)) for k, label in texts.CULTURE_KINDS.items()]
    await show(cb, texts.CULTURE_MENU, markup(grid(buttons, 2)))


@router.callback_query(CuCB.filter(F.action == "kind"))
async def kind_list(cb: CallbackQuery, callback_data: CuCB, session: AsyncSession) -> None:
    try:
        kind = CultureKind(callback_data.kind)
    except ValueError:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    page = max(callback_data.page, 0)
    items, total = await catalog.page(session, "culture", page * PAGE_SIZE, PAGE_SIZE, CultureItem.kind == kind.value)
    title = texts.CULTURE_KINDS[kind]
    if not items:
        await show(cb, f"<b>{title}</b>\n\n{texts.NOTHING_HERE}", markup(back=Nav(to="culture")))
        return
    rows = [[btn(truncate(i.title, 40), CuCB(action="view", kind=kind.value, id=i.id, page=page))] for i in items]
    rows.append(pager(lambda p: CuCB(action="kind", kind=kind.value, page=p), page, total, PAGE_SIZE))
    await show(cb, f"<b>{title}</b>", markup(rows, back=Nav(to="culture")))


@router.callback_query(CuCB.filter(F.action == "view"))
async def view(cb: CallbackQuery, callback_data: CuCB, session: AsyncSession) -> None:
    item = await catalog.get_active(session, "culture", callback_data.id)
    back = CuCB(action="kind", kind=callback_data.kind, page=callback_data.page)
    if item is None:
        await show(cb, texts.NOTHING_HERE, markup(back=back))
        return
    rows = [[url_btn("🔗 المصدر الرسمي", item.link)]] if item.link else []
    await show(cb, f"<b>{esc(item.title)}</b>\n\n{esc(item.content)}", markup(rows, back=back))
