"""Keyboards attached to channel posts (used by services when publishing)."""

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.core import texts


def report_markup(target: str, target_id: int, extra: list[InlineKeyboardButton] | None = None) -> InlineKeyboardMarkup:
    rows = []
    if extra:
        rows.append(extra)
    rows.append([InlineKeyboardButton(text=texts.REPORT_BUTTON, callback_data=f"rep:{target}:{target_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def deep_link(bot_username: str, payload: str) -> str:
    return f"https://t.me/{bot_username}?start={payload}"


def open_bot_markup(bot_username: str, payload: str, label: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=label, url=deep_link(bot_username, payload))]]
    )
