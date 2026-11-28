"""Rendering helpers: edit-in-place navigation with safe fallbacks."""

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from app.core.logging import get_logger

log = get_logger(__name__)

Event = Message | CallbackQuery


async def show(event: Event, text: str, markup: InlineKeyboardMarkup | None = None, toast: str | None = None,
               alert: bool = False) -> None:
    """Edit the originating message for callbacks (mobile-friendly, no chat clutter); send otherwise."""
    if isinstance(event, CallbackQuery):
        try:
            await event.answer(toast, show_alert=alert)
        except TelegramBadRequest:
            pass  # callback too old; still update the message
        msg = event.message
        if isinstance(msg, Message) and msg.chat.type == "private":
            try:
                await msg.edit_text(text, reply_markup=markup, disable_web_page_preview=True)
                return
            except TelegramBadRequest as e:
                if "not modified" in str(e):
                    return
                log.debug("ui.edit_fallback", error=str(e))
            await msg.answer(text, reply_markup=markup, disable_web_page_preview=True)
            return
        if event.from_user:
            await event.bot.send_message(event.from_user.id, text, reply_markup=markup)  # type: ignore[union-attr]
        return
    await event.answer(text, reply_markup=markup, disable_web_page_preview=True)


async def toast(event: Event, text: str, alert: bool = True) -> None:
    if isinstance(event, CallbackQuery):
        try:
            await event.answer(text, show_alert=alert)
        except TelegramBadRequest:
            pass
    else:
        await event.answer(text)
