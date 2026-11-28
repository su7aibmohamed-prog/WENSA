"""Publishing to configured Telegram channels with permission checks and error handling."""

from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError
from aiogram.types import ChatMemberAdministrator, ChatMemberOwner, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import ChannelKey
from app.core.logging import get_logger
from app.services import settings_store

log = get_logger(__name__)

CHANNEL_LABELS = {
    ChannelKey.MAIN: "القناة الرئيسية",
    ChannelKey.CONFESSIONS: "قناة الاعترافات",
    ChannelKey.OPPORTUNITIES: "قناة الفرص",
    ChannelKey.ENTERTAINMENT: "قناة الترفيه",
}


class PublishError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class Published:
    chat_id: int
    message_id: int


@dataclass
class ChannelStatus:
    key: ChannelKey
    chat_id: int | str | None
    ok: bool
    detail: str


class Publisher:
    def __init__(self, bot: Bot, session: AsyncSession) -> None:
        self.bot = bot
        self.session = session

    async def publish(
        self, key: ChannelKey, text: str, markup: InlineKeyboardMarkup | None = None, photo: str | None = None
    ) -> Published:
        chat_id = await settings_store.get_channel(self.session, key)
        if chat_id is None:
            raise PublishError(f"{CHANNEL_LABELS[key]} ما متضبطة. اضبطها من ⚙️ القنوات.")
        try:
            if photo:
                msg = await self.bot.send_photo(chat_id, photo, caption=text, reply_markup=markup)
            else:
                msg = await self.bot.send_message(chat_id, text, reply_markup=markup, disable_web_page_preview=True)
        except TelegramForbiddenError as e:
            log.warning("publish.forbidden", channel=key.value, error=str(e))
            raise PublishError(f"البوت ما عنده صلاحية نشر في {CHANNEL_LABELS[key]}.") from e
        except TelegramBadRequest as e:
            log.warning("publish.bad_request", channel=key.value, error=str(e))
            raise PublishError(f"تيليجرام رفض النشر في {CHANNEL_LABELS[key]}: تأكد من رقم القناة.") from e
        except TelegramAPIError as e:
            log.error("publish.api_error", channel=key.value, error=str(e))
            raise PublishError("مشكلة في الاتصال بتيليجرام، جرّب تاني.") from e
        return Published(chat_id=msg.chat.id, message_id=msg.message_id)

    async def delete(self, chat_id: int | str | None, message_id: int | None) -> bool:
        if not chat_id or not message_id:
            return False
        try:
            return await self.bot.delete_message(chat_id, message_id)
        except TelegramAPIError as e:
            log.warning("publish.delete_failed", error=str(e))
            return False

    async def check(self, key: ChannelKey) -> ChannelStatus:
        chat_id = await settings_store.get_channel(self.session, key)
        if chat_id is None:
            return ChannelStatus(key, None, False, "ما متضبطة")
        try:
            me = await self.bot.me()
            member = await self.bot.get_chat_member(chat_id, me.id)
        except TelegramAPIError as e:
            return ChannelStatus(key, chat_id, False, f"ما قدرنا نوصل للقناة ({type(e).__name__})")
        if isinstance(member, ChatMemberOwner):
            return ChannelStatus(key, chat_id, True, "البوت مالك القناة ✅")
        if isinstance(member, ChatMemberAdministrator):
            if member.can_post_messages is False:
                return ChannelStatus(key, chat_id, False, "البوت مشرف لكن ما عنده صلاحية النشر")
            missing = [] if member.can_delete_messages else ["حذف الرسائل"]
            detail = "صلاحيات تمام ✅" if not missing else "ينقصه: " + "، ".join(missing)
            return ChannelStatus(key, chat_id, not missing, detail)
        return ChannelStatus(key, chat_id, False, "البوت ما مشرف في القناة")
