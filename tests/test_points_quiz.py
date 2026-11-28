import asyncio
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.bot.callbacks import AnsCB, ChCB
from app.core import texts
from app.core.enums import CompetitionStatus, PointsReason, QuizCategory
from app.models import Competition, QuizAnswer
from app.services import points, quizzes
from app.services.quizzes import QuizError
from app.utils.timeutil import today_local, week_start_utc
from tests.helpers import get_user, make_user


async def test_award_is_idempotent_and_ledger_matches_total(session):
    u = await make_user(session, 7101)
    assert await points.award(session, u, 10, PointsReason.QUIZ_CORRECT, "q:1")
    assert not await points.award(session, u, 10, PointsReason.QUIZ_CORRECT, "q:1")
    assert await points.award(session, u, 15, PointsReason.CONTRIBUTION_APPROVED, "conf:1")
    assert u.points == 25 == await points.ledger_total(session, u)


async def test_admin_adjust_never_negative(session):
    u = await make_user(session, 7102)
    await points.award(session, u, 5, PointsReason.QUIZ_CORRECT, "q:1")
    applied = await points.admin_adjust(session, 1000, u, -50, "test")
    assert applied == -5 and u.points == 0 == await points.ledger_total(session, u)


async def test_daily_participation_streak_and_bonus(session, monkeypatch):
    u = await make_user(session, 7103)
    start = date(2026, 1, 1)
    for day in range(8):
        monkeypatch.setattr(points, "today_local", lambda d=start + timedelta(days=day): d)
        r = await points.record_participation(session, u)
        assert r.first_today and r.streak == day + 1
        again = await points.record_participation(session, u)  # same day: nothing more
        assert not again.first_today
    assert u.streak_current == 8 and u.streak_best == 8
    # 8 daily rewards (5 each) + one streak bonus on day 7 (20)
    assert u.points == 8 * 5 + 20 == await points.ledger_total(session, u)
    # A missed day resets the streak but keeps the best.
    monkeypatch.setattr(points, "today_local", lambda: start + timedelta(days=10))
    await points.record_participation(session, u)
    assert u.streak_current == 1 and u.streak_best == 8


async def test_weekly_leaderboard_excludes_banned(session):
    a, b = await make_user(session, 7104, "A"), await make_user(session, 7105, "B")
    await points.award(session, a, 30, PointsReason.QUIZ_CORRECT, "x")
    await points.award(session, b, 50, PointsReason.QUIZ_CORRECT, "x")
    b.is_banned = True
    await session.flush()
    board = await points.leaderboard(session, week_start_utc())
    assert [r.name for r in board] == ["A"]
    rank, mine = await points.rank_since(session, a, week_start_utc())
    assert (rank, mine) == (1, 30)


async def _question(session, category=QuizCategory.GENERAL, **kw):
    return await quizzes.create_question(session, None, category=category, text="2+2؟", options=["3", "4"], correct_index=1, **kw)


async def test_quiz_correct_answer_awards_once(session):
    u = await make_user(session, 7201)
    q = await _question(session)
    r = await quizzes.answer(session, u, q.id, 1)
    assert r.status == "correct" and r.points == 10
    assert r.participation and r.participation.daily_points == 5
    again = await quizzes.answer(session, u, q.id, 1)
    assert again.status == "already"
    wrong_retry = await quizzes.answer(session, u, q.id, 0)
    assert wrong_retry.status == "already"
    assert u.points == 15


async def test_wrong_answer_cannot_be_retried_for_points(session):
    u = await make_user(session, 7202)
    q = await _question(session)
    assert (await quizzes.answer(session, u, q.id, 0)).status == "wrong"
    assert (await quizzes.answer(session, u, q.id, 1)).status == "already"
    assert u.points == 5  # participation only


async def test_concurrent_double_submit_counts_once(factory):
    async with factory() as s:
        u = await make_user(s, 7203)
        q = await _question(s)
        await s.commit()
        uid, qid = u.id, q.id

    async def submit():
        async with factory() as s:
            from app.models import User

            user = await s.get(User, uid)
            r = await quizzes.answer(s, user, qid, 1)
            await s.commit()
            return r.status

    results = await asyncio.gather(*(submit() for _ in range(5)), return_exceptions=True)
    assert all(isinstance(r, str) for r in results), results
    assert sorted(results) == ["already"] * 4 + ["correct"]
    async with factory() as s:
        assert await s.scalar(select(func.count(QuizAnswer.id)).where(QuizAnswer.question_id == qid)) == 1
    assert (await get_user(factory, 7203)).points == 15


async def test_unavailable_questions(session):
    u = await make_user(session, 7204)
    future = await _question(session, QuizCategory.DAILY, scheduled_for=today_local() + timedelta(days=2))
    assert (await quizzes.answer(session, u, future.id, 1)).status == "unavailable"
    q = await _question(session)
    assert (await quizzes.answer(session, u, q.id, 9)).status == "unavailable"
    assert (await quizzes.answer(session, u, 999999, 0)).status == "unavailable"
    q.is_active = False
    assert (await quizzes.answer(session, u, q.id, 1)).status == "unavailable"


async def test_competition_flow_and_winner(session):
    a, b = await make_user(session, 7301, "A"), await make_user(session, 7302, "B")
    comp = await quizzes.create_competition(session, 1000, "Cup", "", today_local(), today_local() + timedelta(days=1))
    assert comp.status == CompetitionStatus.ACTIVE
    q = await _question(session, QuizCategory.COMPETITION, competition_id=comp.id)
    ra = await quizzes.answer(session, a, q.id, 1)
    assert ra.competition_bonus == 3
    await quizzes.answer(session, b, q.id, 0)
    ended, winner = await quizzes.end_competition(session, 1000, comp.id)
    assert ended.status == CompetitionStatus.ENDED and winner.id == a.id
    assert a.points == 10 + 3 + 5 + 50
    with pytest.raises(QuizError):
        await quizzes.end_competition(session, 1000, comp.id)
    # Answers after the end are rejected.
    q2 = await _question(session, QuizCategory.COMPETITION, competition_id=comp.id)
    assert (await quizzes.answer(session, b, q2.id, 1)).status == "unavailable"


async def test_upcoming_competition_rejects_answers(session):
    u = await make_user(session, 7303)
    comp = await quizzes.create_competition(session, 1000, "Later", "", today_local() + timedelta(days=3), today_local() + timedelta(days=5))
    assert comp.status == CompetitionStatus.UPCOMING
    q = await _question(session, QuizCategory.COMPETITION, competition_id=comp.id)
    assert (await quizzes.answer(session, u, q.id, 1)).status == "unavailable"


async def test_duplicate_qotd_date_rejected(session):
    await _question(session, QuizCategory.DAILY)
    with pytest.raises(QuizError):
        await _question(session, QuizCategory.DAILY)


async def test_quiz_via_bot_double_click(make_client, factory, errors):
    async with factory() as s:
        q = await _question(s)
        await s.commit()
    c = make_client(7401)
    await c.send("/start")
    await c.click(ChCB(action="general").pack())
    assert "2+2" in c.last_text
    await c.click(AnsCB(q=q.id, o=1).pack())
    assert "إجابة صاح" in c.last_text
    await c.click(AnsCB(q=q.id, o=1).pack())
    assert texts.ANSWER_ALREADY in c.alerts()
    assert (await get_user(factory, 7401)).points == 15
    assert not errors


async def test_competition_status_refresh(session):
    comp = await quizzes.create_competition(session, 1000, "C", "", today_local(), today_local())
    comp.ends_at = comp.starts_at  # force due
    await session.flush()
    ended = await quizzes.refresh_competition_statuses(session)
    assert ended and (await session.get(Competition, comp.id)).status == CompetitionStatus.ENDED
