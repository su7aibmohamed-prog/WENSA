"""Role-based access control. Authorization is by numeric Telegram ID only."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.enums import ROLE_PERMISSIONS, ROLE_RANK, Permission, Role
from app.models import Admin
from app.services.audit import log_action


class AdminError(Exception):
    pass


async def get_role(session: AsyncSession, telegram_id: int) -> Role | None:
    if telegram_id in get_settings().admin_ids:
        return Role.SUPER_ADMIN
    admin = await session.scalar(
        select(Admin).where(Admin.telegram_id == telegram_id, Admin.is_active.is_(True))
    )
    return Role(admin.role) if admin else None


def role_has(role: Role | None, permission: Permission) -> bool:
    return role is not None and permission in ROLE_PERMISSIONS[role]


async def has_permission(session: AsyncSession, telegram_id: int, permission: Permission) -> bool:
    return role_has(await get_role(session, telegram_id), permission)


async def sync_env_admins(session: AsyncSession) -> None:
    """Ensure every ADMIN_IDS entry exists in the admins table as super admin."""
    for tg_id in get_settings().admin_ids:
        admin = await session.scalar(select(Admin).where(Admin.telegram_id == tg_id))
        if admin is None:
            session.add(Admin(telegram_id=tg_id, role=Role.SUPER_ADMIN, is_active=True))
        else:
            admin.role, admin.is_active = Role.SUPER_ADMIN, True
    await session.flush()


async def list_admins(session: AsyncSession) -> list[Admin]:
    rows = await session.scalars(select(Admin).where(Admin.is_active.is_(True)).order_by(Admin.id))
    return list(rows)


async def add_admin(session: AsyncSession, actor_id: int, telegram_id: int, role: Role) -> Admin:
    if telegram_id in get_settings().admin_ids:
        raise AdminError("ده مدير عام من الإعدادات وما بتتعدل صلاحياته من هنا.")
    admin = await session.scalar(select(Admin).where(Admin.telegram_id == telegram_id))
    if admin:
        admin.role, admin.is_active = role, True
    else:
        admin = Admin(telegram_id=telegram_id, role=role, added_by=actor_id)
        session.add(admin)
    await session.flush()
    await log_action(session, actor_id, "admin.add", "admin", telegram_id, {"role": role.value})
    return admin


async def remove_admin(session: AsyncSession, actor_id: int, telegram_id: int) -> None:
    if telegram_id in get_settings().admin_ids:
        raise AdminError("ما بتقدر تشيل مدير عام معرّف في ADMIN_IDS.")
    if telegram_id == actor_id:
        raise AdminError("ما بتقدر تشيل نفسك.")
    admin = await session.scalar(select(Admin).where(Admin.telegram_id == telegram_id))
    if not admin or not admin.is_active:
        raise AdminError("الزول ده ما مشرف.")
    admin.is_active = False
    await session.flush()
    await log_action(session, actor_id, "admin.remove", "admin", telegram_id)


async def can_act_on(session: AsyncSession, actor_id: int, target_telegram_id: int) -> bool:
    """An admin may only act on users with a strictly lower role."""
    actor = await get_role(session, actor_id)
    target = await get_role(session, target_telegram_id)
    if actor is None:
        return False
    if target is None:
        return True
    return ROLE_RANK[actor] > ROLE_RANK[target]


async def staff_ids_with(session: AsyncSession, permission: Permission) -> list[int]:
    ids = set(get_settings().admin_ids)
    for a in await list_admins(session):
        if permission in ROLE_PERMISSIONS[Role(a.role)]:
            ids.add(a.telegram_id)
    return sorted(ids)
