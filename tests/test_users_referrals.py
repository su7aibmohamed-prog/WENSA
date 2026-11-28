from sqlalchemy import func, select

from app.bot.callbacks import AnsCB, Nav, PrCB
from app.core import texts
from app.core.enums import QuizCategory, ReferralStatus
from app.models import PointsTransaction, Referral, User, UserProfile
from app.services import quizzes, referrals
from tests.helpers import get_user, make_user


async def _qotd(factory) -> int:
    async with factory() as s:
        q = await quizzes.create_question(s, None, category=QuizCategory.GENERAL, text="سؤال؟", options=["أ", "ب"], correct_index=0)
        q2 = await quizzes.create_question(s, None, category=QuizCategory.GENERAL, text="سؤال 2؟", options=["أ", "ب"], correct_index=0)
        await s.commit()
        return q.id * 1000 + q2.id


async def test_registration_creates_user_profile_once(make_client, factory, errors):
    c = make_client(5001, "أحمد", "ahmed")
    await c.send("/start")
    assert texts.WELCOME_NEW_HINT.strip() in c.last_text
    await c.send("/start")
    assert texts.WELCOME_NEW_HINT.strip() not in c.last_text  # hint only for brand-new users
    async with factory() as s:
        assert await s.scalar(select(func.count(User.id))) == 1
        u = await s.scalar(select(User))
        assert u.telegram_id == 5001 and u.username == "ahmed" and u.display_name == "أحمد"
        assert len(u.referral_code) == 8 and u.points == 0
        assert await s.get(UserProfile, u.id) is not None
    assert not errors


async def test_profile_updates_username_changes(make_client, factory):
    await make_client(5002, "Old", "old_name").send("/start")
    await make_client(5002, "New", "new_name").send("/start")
    u = await get_user(factory, 5002)
    assert (u.username, u.display_name) == ("new_name", "New")


async def test_referral_rewarded_only_after_country_and_participation(make_client, factory, tg, errors):
    ids = await _qotd(factory)
    q1, q2 = divmod(ids, 1000)
    a = make_client(6001, "Referrer")
    await a.send("/start")
    code = (await get_user(factory, 6001)).referral_code

    b = make_client(6002, "Friend")
    await b.send(f"/start ref_{code}")
    async with factory() as s:
        ref = await s.scalar(select(Referral))
        assert ref is not None and ref.status == ReferralStatus.PENDING

    # Opening the bot / browsing never pays.
    await b.click(Nav(to="lounge").pack())
    assert (await get_user(factory, 6001)).points == 0

    # Country alone is not enough.
    await b.click(PrCB(action="setcountry", id=0).pack())
    assert (await get_user(factory, 6001)).points == 0

    # First real participation activates the referral.
    await b.click(AnsCB(q=q1, o=0).pack())
    assert (await get_user(factory, 6001)).points == 20
    notices = [c.text for c in tg.sent(6001) if "صاحبك انضم" in (c.text or "")]
    assert len(notices) == 1

    # More activity never pays twice.
    await b.click(AnsCB(q=q2, o=0).pack())
    referrer = await get_user(factory, 6001)
    assert referrer.points == 20
    async with factory() as s:
        n = await s.scalar(select(func.count()).where(PointsTransaction.user_id == referrer.id, PointsTransaction.reason == "referral"))
        assert n == 1
        assert (await s.scalar(select(Referral))).status == ReferralStatus.REWARDED
    assert not errors


async def test_existing_user_cannot_be_referred(make_client, factory):
    await make_client(6101).send("/start")
    code = (await get_user(factory, 6101)).referral_code
    late = make_client(6102)
    await late.send("/start")            # already registered...
    await late.send(f"/start ref_{code}")  # ...so a later referral link is ignored
    async with factory() as s:
        assert await s.scalar(select(func.count(Referral.id))) == 0


async def test_self_and_invalid_and_banned_referrals_rejected(session):
    a = await make_user(session, 6201)
    assert await referrals.register(session, a, a.referral_code) is None       # self
    b = await make_user(session, 6202)
    assert await referrals.register(session, b, "doesnotexist") is None        # invalid
    a.is_banned = True
    assert await referrals.register(session, b, a.referral_code) is None       # banned referrer
    c = await make_user(session, 6203)
    assert await referrals.register(session, c, b.referral_code, is_bot=True) is None  # bots


async def test_referral_daily_cap(session, monkeypatch):
    from app.services import points

    monkeypatch.setattr(referrals, "REFERRAL_DAILY_CAP", 1)
    referrer = await make_user(session, 6301)
    paid = []
    for tg in (6302, 6303):
        u = await make_user(session, tg)
        await referrals.register(session, u, referrer.referral_code)
        await points.record_participation(session, u)
        paid.append(await session.scalar(select(Referral.status).where(Referral.referred_id == u.id)))
    assert paid == [ReferralStatus.REWARDED, ReferralStatus.PENDING]
    await session.refresh(referrer)
    assert referrer.points == 20


async def test_one_referral_per_user_db_constraint(session):
    import pytest
    from sqlalchemy.exc import IntegrityError

    a, b, c = await make_user(session, 6401), await make_user(session, 6402), await make_user(session, 6403)
    session.add(Referral(referrer_id=a.id, referred_id=c.id))
    await session.flush()
    session.add(Referral(referrer_id=b.id, referred_id=c.id))
    with pytest.raises(IntegrityError):
        await session.flush()
