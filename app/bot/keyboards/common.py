"""Keyboard building helpers that enforce consistent navigation (back + home) everywhere."""

from collections.abc import Callable, Sequence

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.bot.callbacks import Nav
from app.core import texts

Row = list[InlineKeyboardButton]


def btn(text: str, cb: CallbackData | str) -> InlineKeyboardButton:
    data = cb.pack() if isinstance(cb, CallbackData) else cb
    return InlineKeyboardButton(text=text, callback_data=data)


def url_btn(text: str, url: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, url=url)


def grid(buttons: Sequence[InlineKeyboardButton], cols: int = 2) -> list[Row]:
    return [list(buttons[i : i + cols]) for i in range(0, len(buttons), cols)]


def nav_row(back: CallbackData | str | None = None, home: bool = True) -> Row:
    row: Row = []
    if back is not None:
        row.append(btn(texts.BACK, back))
    if home:
        row.append(btn(texts.HOME, Nav(to="home")))
    return row


def markup(rows: Sequence[Row] = (), back: CallbackData | str | None = None, home: bool = True) -> InlineKeyboardMarkup:
    all_rows = [list(r) for r in rows if r]
    nav = nav_row(back, home)
    if nav:
        all_rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=all_rows)


def pager(make: Callable[[int], CallbackData], page: int, total: int, size: int) -> Row:
    row: Row = []
    if page > 0:
        row.append(btn(texts.PREV, make(page - 1)))
    if (page + 1) * size < total:
        row.append(btn(texts.NEXT, make(page + 1)))
    return row


def home_only() -> InlineKeyboardMarkup:
    return markup()
