"""Seed reference data (interests, achievements) and optionally demo content.

Usage:
    python -m scripts.seed          # reference data only (also done automatically at bot startup)
    python -m scripts.seed --demo   # + Sudanese starter content (lounge, culture, quizzes, samples marked «تجريبي»)
"""

import asyncio
import sys

from app.core.config import get_settings
from app.database.session import create_engine, create_session_factory
from app.services.demo_content import seed_demo
from app.services.seed import seed_reference_data


async def main(demo: bool) -> None:
    engine = create_engine(get_settings().database_url)
    factory = create_session_factory(engine)
    async with factory() as session:
        await seed_reference_data(session)
        if demo:
            await seed_demo(session)
        await session.commit()
    await engine.dispose()
    print("seed: done" + (" (with demo content)" if demo else ""))


if __name__ == "__main__":
    asyncio.run(main("--demo" in sys.argv))
