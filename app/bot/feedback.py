"""Shared feedback formatting + post-commit notifications for gamification events."""

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import texts
from app.core.constants import POINTS
from app.core.enums import PointsReason
from app.models import Achievement, User
from app.services import notify
from app.services.points import ParticipationResult


def badges_lines(badges: list[Achievement]) -> list[str]:
    seen: set[int] = set()
    out = []
    for b in badges:
        if b.id not in seen:
            seen.add(b.id)
            out.append(texts.ACHIEVEMENT_UNLOCKED.format(emoji=b.emoji, name=b.name))
    return out


def participation_lines(p: ParticipationResult | None) -> list[str]:
    if p is None or not p.first_today:
        return []
    lines = []
    if p.daily_points:
        lines.append(f"☀️ مشاركة اليوم: +{p.daily_points} | 🔥 سلسلتك: {p.streak} يوم")
    if p.streak_bonus:
        lines.append(f"🎁 مكافأة السلسلة: +{p.streak_bonus}")
    return lines


async def after_commit_notifications(bot: Bot, session: AsyncSession, p: ParticipationResult | None) -> None:
    """Commit first so notifications never describe rolled-back state, then notify the referrer."""
    if p is None or p.referrer_rewarded is None:
        return
    await session.commit()
    referrer: User = p.referrer_rewarded
    await notify.send(bot, referrer.telegram_id, texts.REFERRAL_REWARDED.format(points=POINTS[PointsReason.REFERRAL]))
