"""Idempotent seeding of reference data required for the bot to function."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Interest
from app.services import achievements

INTERESTS = [
    ("football", "كورة", "⚽"), ("music", "موسيقى وطرب", "🎵"), ("tech", "تقنية وبرمجة", "💻"),
    ("reading", "قراية وأدب", "📚"), ("design", "فن وتصميم", "🎨"), ("business", "ريادة أعمال", "💼"),
    ("study", "دراسة ومنح", "🎓"), ("food", "أكل سوداني", "🍲"), ("travel", "سفر", "✈️"),
    ("gaming", "ألعاب", "🎮"), ("photo", "تصوير", "📸"), ("faith", "دين وروحانيات", "🕌"),
    ("volunteer", "تطوع", "🤝"), ("fitness", "رياضة ولياقة", "💪"),
]


async def seed_reference_data(session: AsyncSession) -> None:
    existing = set(await session.scalars(select(Interest.slug)))
    for slug, name, emoji in INTERESTS:
        if slug not in existing:
            session.add(Interest(slug=slug, name=name, emoji=emoji))
    await session.flush()
    await achievements.seed(session)
