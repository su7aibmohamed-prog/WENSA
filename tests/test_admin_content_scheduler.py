from datetime import timedelta

from sqlalchemy import select

from app.bot.callbacks import AdmCB, ChCB, FormCB, OppCB
from app.core.enums import CompetitionStatus, QuizCategory
from app.models import BotSetting, Competition, Opportunity, Question, User
from app.services import broadcast, quizzes, scheduler
from app.utils.timeutil import today_local
from tests.conftest import SUPER_ADMIN
from tests.helpers import make_user


async def test_admin_creates_edits_publishes_deletes_opportunity(make_client, factory, tg, errors):
    boss = make_client(SUPER_ADMIN)
    await boss.send("/admin")
    await boss.click(AdmCB(s="cat", x="opportunity").pack())
    await boss.press("أضف جديد")
    await boss.click(FormCB(action="pick", i=1).pack())  # scholarship
    await boss.send("منحة ماجستير في ألمانيا")
    await boss.send("منحة ممولة بالكامل للطلاب السودانيين")
    await boss.send("ألمانيا")
    await boss.send("2020-01-01")  # past date rejected
    assert "اليوم أو بعده" in boss.last_text
    await boss.send((today_local() + timedelta(days=20)).isoformat())
    await boss.send("http://insecure.example")  # must be https
    assert "https://" in boss.last_text
    await boss.send("https://example.org/apply")
    await boss.click(FormCB(action="ok").pack())
    assert "اتضاف" in boss.last_text
    await boss.press("انشر في القناة")
    post = tg.sent(-1003, kinds=("SendMessage",))
    assert post and "منحة ماجستير" in post[0].text

    # edit one field -> channel post edited too
    await boss.click(AdmCB(s="cat", a="edf", id=1, x="opportunity.title").pack())
    await boss.send("منحة ماجستير ممولة في ألمانيا")
    await boss.click(FormCB(action="ok").pack())
    assert any(type(c).__name__ == "EditMessageText" and c.chat_id == -1003 for c in tg.calls)

    # users see it
    u = make_client(9501)
    await u.send("/start")
    await u.click(OppCB(action="cat", cat="scholarship").pack())
    assert any("ممولة" in b[0] for b in u.buttons())

    await boss.click(AdmCB(s="cat", a="del2", id=1, x="opportunity").pack())
    async with factory() as s:
        assert not (await s.get(Opportunity, 1)).is_active
    await u.click(OppCB(action="cat", cat="scholarship").pack())
    assert not any("ممولة" in b[0] for b in u.buttons())
    assert not errors


async def test_admin_question_form_schedules_qotd(make_client, factory):
    boss = make_client(SUPER_ADMIN)
    await boss.send("/admin")
    await boss.click(AdmCB(s="quiz", a="add").pack())
    await boss.click(FormCB(action="pick", i=0).pack())  # daily -> competition field skipped
    await boss.send("عاصمة السودان شنو؟")
    await boss.send("الخرطوم\nبورتسودان\nكسلا")
    await boss.send("4")  # out of range
    assert "بين 1 و 3" in boss.last_text
    await boss.send("1")
    await boss.click(FormCB(action="skip").pack())  # points
    await boss.click(FormCB(action="skip").pack())  # explanation
    await boss.click(FormCB(action="skip").pack())  # date -> today
    await boss.click(FormCB(action="ok").pack())
    assert "اتضاف" in boss.last_text
    u = make_client(9502)
    await u.send("/start")
    await u.click(ChCB(action="qotd").pack())
    assert "عاصمة السودان" in u.last_text


async def test_channel_config_validation_and_override(make_client, factory):
    boss = make_client(SUPER_ADMIN)
    await boss.send("/admin")
    await boss.click(AdmCB(s="chan", a="set", x="main").pack())
    await boss.send("not a channel")
    await boss.click(FormCB(action="ok").pack())
    assert "الصيغة غلط" in boss.last_text
    await boss.click(FormCB(action="redo").pack())
    await boss.send("-1009876543210")
    await boss.click(FormCB(action="ok").pack())
    assert "اتحفظت" in boss.last_text
    async with factory() as s:
        assert (await s.get(BotSetting, "channel:main")).value == "-1009876543210"


async def test_broadcast_skips_banned_and_marks_blocked(factory, bot, tg):
    async with factory() as s:
        await make_user(s, 9601)
        blocked = await make_user(s, 9602)
        banned = await make_user(s, 9603)
        banned.is_banned = True
        await s.commit()
    tg.blocked.add(blocked.telegram_id)
    report = await broadcast.run(bot, factory, SUPER_ADMIN, "hello")
    assert (report.total, report.sent, report.blocked) == (2, 1, 1)
    assert not tg.sent(9603)
    async with factory() as s:
        assert (await s.scalar(select(User).where(User.telegram_id == 9602))).blocked_bot


async def test_scheduler_publishes_qotd_once(factory, bot, tg):
    async with factory() as s:
        await quizzes.create_question(s, None, category=QuizCategory.DAILY, text="سؤال اليوم؟", options=["أ", "ب"], correct_index=0)
        await s.commit()
    await scheduler.job_publish_qotd(bot, factory)
    await scheduler.job_publish_qotd(bot, factory)
    posts = tg.sent(-1004, kinds=("SendMessage",))
    assert len(posts) == 1 and "سؤال اليوم" in posts[0].text
    assert posts[0].reply_markup.inline_keyboard[0][0].url == "https://t.me/wensa_bot?start=qotd"
    async with factory() as s:
        assert (await s.scalar(select(Question))).published_at is not None


async def test_scheduler_ends_competitions_and_announces(factory, bot, tg):
    async with factory() as s:
        winner = await make_user(s, 9701, "Winner")
        comp = await quizzes.create_competition(s, 1, "كأس ونسة", "", today_local(), today_local())
        q = await quizzes.create_question(s, None, category=QuizCategory.COMPETITION, competition_id=comp.id, text="س؟",
                                          options=["أ", "ب"], correct_index=0)
        await quizzes.answer(s, winner, q.id, 0)
        comp.ends_at = comp.starts_at
        await s.commit()
    await scheduler.job_competitions(bot, factory)
    async with factory() as s:
        c = await s.get(Competition, 1)
        assert c.status == CompetitionStatus.ENDED and c.winner_user_id == 1
    assert any("كأس ونسة" in (m.text or "") for m in tg.sent(-1004))
    assert any("فزت" in (m.text or "") for m in tg.sent(9701))
