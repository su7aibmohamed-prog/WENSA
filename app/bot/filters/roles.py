from aiogram.filters import BaseFilter
from aiogram.types import CallbackQuery, Message

from app.core import texts
from app.core.enums import Permission, Role
from app.services.admins import role_has


class HasPermission(BaseFilter):
    """Authorises by numeric Telegram ID (resolved into `role` by UserMiddleware). Never by username."""

    def __init__(self, permission: Permission, notify: bool = True) -> None:
        self.permission = permission
        self.notify = notify

    async def __call__(self, event: Message | CallbackQuery, role: Role | None = None) -> bool:
        if role_has(role, self.permission):
            return True
        if self.notify and role is not None:  # staff without this permission get feedback
            if isinstance(event, CallbackQuery):
                await event.answer(texts.NOT_ALLOWED, show_alert=True)
            else:
                await event.answer(texts.NOT_ALLOWED)
        return False


class IsStaff(BaseFilter):
    async def __call__(self, event: Message | CallbackQuery, role: Role | None = None) -> bool:
        return role is not None
