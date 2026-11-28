from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog


async def log_action(
    session: AsyncSession,
    actor_telegram_id: int | None,
    action: str,
    target_type: str | None = None,
    target_id: object | None = None,
    details: dict[str, Any] | None = None,
) -> AuditLog:
    entry = AuditLog(
        actor_telegram_id=actor_telegram_id,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        details=details,
    )
    session.add(entry)
    await session.flush()
    return entry


async def recent(session: AsyncSession, offset: int = 0, limit: int = 10) -> tuple[list[AuditLog], int]:
    total = await session.scalar(select(func.count(AuditLog.id))) or 0
    rows = await session.scalars(
        select(AuditLog).order_by(AuditLog.id.desc()).offset(offset).limit(limit)
    )
    return list(rows), total
