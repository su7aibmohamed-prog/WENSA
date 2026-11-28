from sqlalchemy import func, select

from app.bot.callbacks import AdmCB, FormCB
from app.core import texts
from app.core.constants import RATE_LIMITS
from app.core.enums import Role
from app.models import Admin, AuditLog
from app.services import admins as admin_service
from app.services import content_filter
from app.services.ratelimit import RateLimiter
from tests.conftest import SUPER_ADMIN
from tests.helpers import get_user


async def _grant(factory, tg_id: int, role: Role) -> None:
    async with factory() as s:
        await admin_service.add_admin(s, SUPER_ADMIN, tg_id, role)
        await s.commit()


async def test_regular_user_has_no_admin_access(make_client, tg, errors):
    # Same username as the super admin — usernames must never grant access.
    u = make_client(3001, "Impostor", "boss")
    await u.send("/admin")
    assert "لوحة الإدارة" not in u.last_text and texts.UNKNOWN_INPUT in u.last_text
    for forged in (AdmCB(s="stats"), AdmCB(s="users"), AdmCB(s="bc"), AdmCB(s="mod", a="ok", id=1, x="c"),
                   AdmCB(s="admins", a="add"), AdmCB(s="chan", a="set", x="main")):
        await u.click(forged.pack())
        assert texts.EXPIRED_BUTTON in u.alerts()
        assert "إحصائيات" not in u.last_text
    assert not errors


async def test_moderator_permissions_are_limited(make_client, factory):
    await _grant(factory, 3002, Role.MODERATOR)
    m = make_client(3002)
    await m.send("/admin")
    labels = [b[0] for b in m.buttons()]
    assert any("المراجعة" in label for label in labels) and any("الإحصائيات" in label for label in labels)
    assert not any(x in " ".join(labels) for x in ("إذاعة", "المشرفين", "القنوات", "المستخدمين"))
    for forbidden in (AdmCB(s="bc"), AdmCB(s="users"), AdmCB(s="admins"), AdmCB(s="chan"), AdmCB(s="cat", x="opportunity")):
        await m.click(forbidden.pack())
        assert texts.NOT_ALLOWED in m.alerts(), forbidden


async def test_admin_cannot_manage_admins_or_ban_peers(make_client, factory):
    await _grant(factory, 3003, Role.ADMIN)
    await _grant(factory, 3004, Role.ADMIN)
    a = make_client(3003)
    await a.send("/admin")
    await a.click(AdmCB(s="admins", a="add").pack())
    assert texts.NOT_ALLOWED in a.alerts()
    await make_client(3004).send("/start")
    await a.click(AdmCB(s="users", a="ban", id=3004).pack())
    assert any("ما بتقدر" in x for x in a.alerts())
    await a.click(AdmCB(s="users", a="ban", id=SUPER_ADMIN).pack())
    assert not (await get_user(factory, 3004)).is_banned


async def test_admin_can_ban_and_unban_user_with_audit(make_client, factory):
    await _grant(factory, 3005, Role.ADMIN)
    target = make_client(3006, "Spammer")
    await target.send("/start")
    a = make_client(3005)
    await a.send("/admin")
    await a.click(AdmCB(s="users").pack())
    await a.send("3006")
    assert "Spammer" in a.last_text
    await a.press("حظر")
    assert (await get_user(factory, 3006)).is_banned
    await target.send("/start")
    assert target.last_text == texts.BANNED
    await a.press("فك الحظر")
    assert not (await get_user(factory, 3006)).is_banned
    async with factory() as s:
        actions = list(await s.scalars(select(AuditLog.action).order_by(AuditLog.id)))
        assert actions[-2:] == ["user.ban", "user.unban"]


async def test_revoked_role_blocks_pending_form_submission(make_client, factory, tg):
    await _grant(factory, 3007, Role.ADMIN)
    a = make_client(3007)
    await a.send("/admin")
    await a.click(AdmCB(s="bc").pack())
    await a.send("إعلان مهم للجميع")
    async with factory() as s:
        await admin_service.remove_admin(s, SUPER_ADMIN, 3007)
        await s.commit()
    await a.click(FormCB(action="ok").pack())
    assert texts.NOT_ALLOWED in a.last_text or texts.EXPIRED_BUTTON in a.alerts()
    assert not [c for c in tg.sent() if "من إدارة وَنَسَة" in (c.text or "") and c.chat_id != 3007]


async def test_env_super_admin_cannot_be_removed(factory):
    import pytest

    async with factory() as s:
        await admin_service.sync_env_admins(s)
        assert await s.scalar(select(Admin.role).where(Admin.telegram_id == SUPER_ADMIN)) == Role.SUPER_ADMIN
        with pytest.raises(admin_service.AdminError):
            await admin_service.remove_admin(s, 4242, SUPER_ADMIN)
        with pytest.raises(admin_service.AdminError):
            await admin_service.add_admin(s, 4242, SUPER_ADMIN, Role.MODERATOR)


async def test_add_admin_by_numeric_id_via_panel(make_client, factory):
    boss = make_client(SUPER_ADMIN)
    await boss.send("/admin")
    await boss.click(AdmCB(s="admins", a="add").pack())
    await boss.send("@someone")  # usernames rejected — numeric ID required
    assert texts.FORM_BAD_INT in boss.last_text
    await boss.send("3008")
    await boss.click(FormCB(action="pick", i=1).pack())  # moderator
    await boss.click(FormCB(action="ok").pack())
    async with factory() as s:
        assert await admin_service.get_role(s, 3008) == Role.MODERATOR


# ---------------- Rate limiting ----------------

async def test_rate_limiter_redis_and_memory(redis):
    for backend in (RateLimiter(redis), RateLimiter(None)):
        results = [(await backend.hit("unit", 1, limit=3, window=60)).allowed for _ in range(5)]
        assert results == [True, True, True, False, False]
        assert (await backend.hit("unit", 2, limit=3, window=60)).allowed  # per-subject


async def test_global_throttle_drops_flood(make_client, monkeypatch, tg):
    monkeypatch.setitem(RATE_LIMITS, "global", (5, 10))
    c = make_client(3100)
    for _ in range(12):
        await c.send("/help")
    replies = [m.text for m in tg.sent(3100)]
    assert sum(1 for t in replies if "ساعدة" in t) == 5          # 5 served
    assert sum(1 for t in replies if t == texts.THROTTLED) == 1  # one notice, rest silently dropped


# ---------------- Content filter ----------------

def test_content_filter_rules():
    banned = ["كلمةوحشة"]
    assert content_filter.check_anonymous("كلام عادي جداً عن يومي", banned) is None
    assert content_filter.check_anonymous("زوروا www.example.com", banned) == texts.FILTER_LINKS
    assert content_filter.check_anonymous("موقعي example.sd", banned) == texts.FILTER_LINKS
    assert content_filter.check_anonymous("+249 912 345 678", banned) == texts.FILTER_PHONE
    assert content_filter.check_anonymous("كَلِمَةوحشة", banned) == texts.FILTER_BANNED_WORDS  # tashkeel stripped
    assert content_filter.check_anonymous("كلمةوحششششة", banned) == texts.FILTER_BANNED_WORDS  # elongation


async def test_audit_log_written_for_admin_actions(factory):
    async with factory() as s:
        await admin_service.add_admin(s, SUPER_ADMIN, 3200, Role.MODERATOR)
        await s.commit()
        assert await s.scalar(select(func.count()).where(AuditLog.action == "admin.add")) == 1


async def test_command_during_form_aborts_form_instead_of_being_saved(make_client, factory):
    from app.bot.callbacks import PrCB
    from app.models import UserProfile

    c = make_client(3300)
    await c.send("/start")
    await c.click(PrCB(action="city").pack())
    await c.send("/points")
    assert "نقاطي" in c.last_text  # the command ran
    await c.send("الخرطوم")         # no longer inside the form
    assert texts.UNKNOWN_INPUT in c.last_text
    async with factory() as s:
        assert (await s.scalar(select(UserProfile))).city is None


async def test_bot_ignores_group_chats(dp, bot, tg):
    from datetime import UTC, datetime

    from aiogram.types import Chat, Message, Update
    from aiogram.types import User as TgUser

    msg = Message(message_id=1, date=datetime.now(UTC), chat=Chat(id=-500, type="supergroup"),
                  from_user=TgUser(id=3301, is_bot=False, first_name="G"), text="/start")
    await dp.feed_update(bot, Update(update_id=99001, message=msg))
    assert not tg.sent(-500)


async def test_non_text_message_during_form_is_rejected_politely(make_client, dp, bot, tg):
    from datetime import UTC, datetime

    from aiogram.types import Message, PhotoSize, Update

    from app.bot.callbacks import PrCB

    c = make_client(3302)
    await c.send("/start")
    await c.click(PrCB(action="city").pack())
    photo = Message(message_id=5, date=datetime.now(UTC), chat=c.chat, from_user=c.user,
                    photo=[PhotoSize(file_id="f", file_unique_id="u", width=1, height=1)])
    await dp.feed_update(bot, Update(update_id=99002, message=photo))
    assert tg.sent(3302)[-1].text == texts.FORM_NEED_TEXT


async def test_concurrent_taps_from_same_user_never_crash(make_client, errors):
    import asyncio

    from app.bot.callbacks import ConfCB, Nav

    c = make_client(3400)
    await c.send("/start")
    for _ in range(15):
        await asyncio.gather(c.click(Nav(to="confess").pack()), c.click(ConfCB(action="new", kind="story").pack()),
                             c.click(Nav(to="profile").pack()))
    assert not errors, errors
