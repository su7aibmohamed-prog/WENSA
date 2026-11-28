"""Clicks EVERY inline button reachable from /start (as a normal user) and from /admin (as super admin).

For each button we assert: the update was handled (not UNHANDLED), no exception reached the error
handler, and the user received a response (message/edit or callback answer).
"""

from collections import deque

from app.core import texts
from app.core.enums import ConfessionKind, ReportTarget
from app.services import confessions, marketplace, moderation
from app.services import users as user_service
from app.services.demo_content import seed_demo
from app.services.publisher import Publisher
from tests.conftest import SUPER_ADMIN, UNHANDLED

# Buttons whose effect is irreversible for the crawling account and are verified in dedicated tests.
SKIP_PREFIXES = ("ad:users:ban", "ad:mod:ban2", "ad:admins:rm")


async def _prepare_content(factory, bot, make_client):
    async with factory() as s:
        await seed_demo(s, SUPER_ADMIN)
        from aiogram.types import User as TgUser

        poster, _ = await user_service.get_or_create(s, TgUser(id=7001, is_bot=False, first_name="Poster", username="poster"))
        await user_service.set_country(s, poster, "مصر")
        c1 = await confessions.submit(s, poster, ConfessionKind.STORY, "دي قصة جميلة عن الغربة والحنين للبلد")
        await confessions.submit(s, poster, ConfessionKind.CONFESSION, "اعتراف تجريبي محتاج مراجعة من الإدارة",
                                 photo_file_id="PHOTO_CONF")
        ad = await marketplace.submit(s, poster, category="electronics", title="لابتوب مستعمل", description="لابتوب بحالة ممتازة شغال تمام",
                                      price="300$", city="القاهرة", contact_method="relay", photo_file_id="PHOTO_AD")
        await marketplace.submit(s, poster, category="services", title="خدمة ترجمة", description="ترجمة مستندات عربي إنجليزي",
                                 price=None, city=None, contact_method="username", photo_file_id="PHOTO_AD_PENDING")
        pub = Publisher(bot, s)
        await moderation.approve_confession(s, pub, SUPER_ADMIN, c1.id)
        await moderation.approve_ad(s, pub, SUPER_ADMIN, ad.id, "wensa_bot")
        reporter, _ = await user_service.get_or_create(s, TgUser(id=7002, is_bot=False, first_name="Rep"))
        await moderation.create_report(s, reporter, ReportTarget.CONFESSION, c1.id)
        await s.commit()


async def _crawl(client, start_command: str, errors, max_clicks: int = 400) -> set[str]:
    await client.send(start_command)
    root_text, root_markup = client.last_text, client.last_markup
    queue = deque((d, root_text, root_markup) for _, d, _ in client.buttons() if d)
    seen: set[str] = set()
    failures: list[str] = []
    clicks = 0
    while queue and clicks < max_clicks:
        data, ctx_text, ctx_markup = queue.popleft()
        if data in seen or data.startswith(SKIP_PREFIXES):
            continue
        seen.add(data)
        # Reset any FSM state so every button is exercised from a clean navigation context.
        await client.dp.storage.set_state(key=_key(client), state=None)
        client.last_text, client.last_markup = ctx_text, ctx_markup
        result = await client.click(data)
        clicks += 1
        responded = any(type(c).__name__ in ("SendMessage", "EditMessageText", "AnswerCallbackQuery") for c in client.new_calls)
        if texts.THROTTLED in client.alerts() or texts.GENERIC_ERROR in client.alerts():
            failures.append(f"{data} -> {client.alerts()}")
        if result is UNHANDLED or not responded:
            failures.append(f"{data} (handled={result is not UNHANDLED}, responded={responded})")
        if errors:
            failures.append(f"{data} raised {errors[-1]!r}")
            errors.clear()
        for _, d, _ in client.buttons():
            if d and d not in seen:
                queue.append((d, client.last_text, client.last_markup))
    assert not failures, "Broken buttons:\n" + "\n".join(failures)
    print(f"\nCRAWL {start_command}: {len(seen)} buttons", sorted({d.split(":")[0] + ":" + d.split(":")[1] for d in seen}))
    return seen


def _key(client):
    from aiogram.fsm.storage.base import StorageKey

    return StorageKey(bot_id=client.bot.id, chat_id=client.user.id, user_id=client.user.id)


async def test_every_user_button_works(factory, bot, make_client, errors):
    await _prepare_content(factory, bot, make_client)
    user = make_client(5100, "Crawler", "crawler")
    seen = await _crawl(user, "/start", errors)
    # sanity: the crawl really covered every main section
    for section in ("confess", "lounge", "challenges", "opps", "market", "culture", "community", "directory", "profile", "points", "share"):
        assert f"nav:{section}" in seen
    assert len(seen) > 80, len(seen)


async def test_every_admin_button_works(factory, bot, make_client, errors):
    await _prepare_content(factory, bot, make_client)
    admin = make_client(SUPER_ADMIN, "Boss", "boss")
    seen = await _crawl(admin, "/admin", errors)
    for section in ("stats", "mod", "rep", "users", "quiz", "comp", "cat", "bc", "logs", "words", "chan", "admins"):
        assert any(d.startswith(f"ad:{section}") for d in seen), section
    assert len(seen) > 60, len(seen)
