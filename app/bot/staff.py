from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import Permission
from app.services import notify
from app.services.admins import staff_ids_with


async def notify_staff(bot: Bot, session: AsyncSession, text: str, markup: InlineKeyboardMarkup | None = None,
                       permission: Permission = Permission.MODERATE) -> None:
    """Best-effort alert to every staff member holding `permission`."""
    for tg_id in await staff_ids_with(session, permission):
        await notify.send(bot, tg_id, text, markup, retries=0)
