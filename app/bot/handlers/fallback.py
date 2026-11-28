"""Catch-alls registered last: unknown input and stale buttons always get a response."""

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, ErrorEvent, Message

from app.bot.keyboards.main import main_menu
from app.core import texts
from app.core.logging import get_logger

router = Router(name="fallback")
log = get_logger(__name__)


@router.callback_query()
async def stale_callback(cb: CallbackQuery) -> None:
    try:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
    except TelegramBadRequest:
        pass


@router.message(F.chat.type == "private")
async def unknown(message: Message) -> None:
    await message.answer(texts.UNKNOWN_INPUT, reply_markup=main_menu())


errors_router = Router(name="errors")


@errors_router.error()
async def on_error(event: ErrorEvent) -> bool:
    log.exception("update.error", update_id=event.update.update_id, error=type(event.exception).__name__,
                  exc_info=event.exception)
    sink = errors_router.__dict__.get("sink")
    if isinstance(sink, list):
        sink.append(event.exception)
    upd = event.update
    try:
        if upd.callback_query:
            await upd.callback_query.answer(texts.GENERIC_ERROR, show_alert=True)
        elif upd.message and upd.message.chat.type == "private":
            await upd.message.answer(texts.GENERIC_ERROR, reply_markup=main_menu())
    except Exception:  # noqa: BLE001, S110 - never let the error handler raise
        log.debug("error_handler.reply_failed")
    return True
