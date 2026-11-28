from aiogram.types import User as TgUser
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from app.services import users as user_service


async def make_user(session: AsyncSession, tg_id: int, name: str = "U", username: str | None = None,
                    country: str | None = "مصر") -> User:
    user, _ = await user_service.get_or_create(session, TgUser(id=tg_id, is_bot=False, first_name=name, username=username))
    if country:
        await user_service.set_country(session, user, country)
    await session.flush()
    return user


async def get_user(factory, tg_id: int) -> User:
    async with factory() as s:
        u = await s.scalar(select(User).where(User.telegram_id == tg_id))
        assert u is not None
        return u
