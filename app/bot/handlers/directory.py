from typing import Any

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import DirCB, Nav
from app.bot.forms import Field, FormContext, FormError, FormSpec, register, start_form
from app.bot.keyboards.common import btn, grid, markup, pager
from app.bot.ui import show
from app.core import texts
from app.core.constants import PAGE_SIZE
from app.core.enums import DirectoryKind
from app.models import DirectoryEntry, User
from app.services import catalog
from app.utils.text import esc, truncate

router = Router(name="directory")
BACK = Nav(to="directory")


def directory_menu() -> InlineKeyboardMarkup:
    kinds = [btn(label, DirCB(action="kind", kind=k.value)) for k, label in texts.DIRECTORY_KINDS.items()]
    rows = grid(kinds, 2) + [[btn(texts.DIRECTORY_SEARCH, DirCB(action="search"))]]
    return markup(rows)


def render_entry(e: DirectoryEntry) -> str:
    loc = " - ".join(p for p in (e.country, e.city) if p)
    lines = [f"📍 <b>{esc(e.name)}</b>", texts.DIRECTORY_KINDS[DirectoryKind(e.kind)], f"🌍 {esc(loc)}", "", esc(e.description)]
    if e.contact:
        lines.append(f"\n📞 {esc(e.contact)}")
    return "\n".join(lines)


async def _search_submit(ctx: FormContext, v: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    if ctx.limiter is not None and not (await ctx.limiter.hit("search", ctx.user.telegram_id)).allowed:
        raise FormError(texts.RATE_LIMITED)
    results = await catalog.directory_search(ctx.session, v["query"])
    if not results:
        return f"🔎 ما لقينا نتايج لـ «{esc(v['query'])}»", markup([[btn("🔎 بحث تاني", DirCB(action="search"))]], back=BACK)
    rows = [[btn(truncate(f"{e.name} · {e.city or e.country}", 45), DirCB(action="view", id=e.id))] for e in results]
    rows.append([btn("🔎 بحث تاني", DirCB(action="search"))])
    return f"🔎 نتايج «{esc(v['query'])}» ({len(results)})", markup(rows, back=BACK)


register(
    FormSpec(
        name="dir_search",
        title="البحث في الدليل",
        fields=[Field("query", "البحث", texts.DIRECTORY_SEARCH_PROMPT, min_len=2, max_len=64)],
        on_submit=_search_submit,
        confirm=False,
        cancel_markup=directory_menu,
    )
)


@router.callback_query(Nav.filter(F.to == "directory"))
async def menu(cb: CallbackQuery) -> None:
    await show(cb, texts.DIRECTORY_MENU, directory_menu())


@router.callback_query(DirCB.filter(F.action == "search"))
async def search(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User) -> None:
    await start_form(cb, state, session, user, "dir_search")


@router.callback_query(DirCB.filter(F.action == "kind"))
async def kind(cb: CallbackQuery, callback_data: DirCB, session: AsyncSession) -> None:
    try:
        k = DirectoryKind(callback_data.kind)
    except ValueError:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    countries = await catalog.directory_countries(session, k.value)
    title = texts.DIRECTORY_KINDS[k]
    if not countries:
        await show(cb, f"<b>{title}</b>\n\n{texts.NOTHING_HERE}", markup(back=BACK))
        return
    buttons = [btn(f"🌍 {c}", DirCB(action="country", kind=k.value, ci=i)) for i, c in enumerate(countries[:40])]
    await show(cb, f"<b>{title}</b>\nاختار البلد 👇", markup(grid(buttons, 2), back=BACK))


@router.callback_query(DirCB.filter(F.action.in_({"country", "list"})))
async def country(cb: CallbackQuery, callback_data: DirCB, session: AsyncSession) -> None:
    try:
        k = DirectoryKind(callback_data.kind)
    except ValueError:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    countries = await catalog.directory_countries(session, k.value)
    if not 0 <= callback_data.ci < len(countries):
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    country_name = countries[callback_data.ci]
    cities = await catalog.directory_cities(session, k.value, country_name)
    back_kind = DirCB(action="kind", kind=k.value)
    # Step 1: choose a city (or "all") when cities exist and none chosen yet.
    if callback_data.action == "country" and cities:
        buttons = [btn(f"🏙 {c}", DirCB(action="list", kind=k.value, ci=callback_data.ci, ti=i)) for i, c in enumerate(cities[:40])]
        rows = grid(buttons, 2) + [[btn("🌍 كل المدن", DirCB(action="list", kind=k.value, ci=callback_data.ci, ti=-1))]]
        await show(cb, f"<b>{esc(country_name)}</b>\nاختار المدينة 👇", markup(rows, back=back_kind))
        return
    filters: list[Any] = [DirectoryEntry.kind == k.value, DirectoryEntry.country == country_name]
    city_name = None
    if 0 <= callback_data.ti < len(cities):
        city_name = cities[callback_data.ti]
        filters.append(DirectoryEntry.city == city_name)
    page = max(callback_data.page, 0)
    items, total = await catalog.page(session, "directory", page * PAGE_SIZE, PAGE_SIZE, *filters, order=DirectoryEntry.name)
    back = DirCB(action="country", kind=k.value, ci=callback_data.ci) if cities else back_kind
    if not items:
        await show(cb, texts.NOTHING_HERE, markup(back=back))
        return
    rows = [[btn(truncate(e.name, 40), DirCB(action="view", id=e.id))] for e in items]
    rows.append(pager(lambda p: DirCB(action="list", kind=k.value, ci=callback_data.ci, ti=callback_data.ti, page=p), page, total, PAGE_SIZE))
    where = esc(" - ".join(p for p in (country_name, city_name) if p))
    await show(cb, f"<b>{texts.DIRECTORY_KINDS[k]}</b> · {where} ({total})", markup(rows, back=back))


@router.callback_query(DirCB.filter(F.action == "view"))
async def view(cb: CallbackQuery, callback_data: DirCB, session: AsyncSession) -> None:
    e = await catalog.get_active(session, "directory", callback_data.id)
    if e is None:
        await show(cb, texts.NOTHING_HERE, markup(back=BACK))
        return
    await show(cb, render_entry(e), markup(back=DirCB(action="kind", kind=e.kind)))
