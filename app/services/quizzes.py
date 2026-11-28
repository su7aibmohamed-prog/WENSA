"""Quizzes, question of the day, competitions."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import LEADERBOARD_SIZE, POINTS
from app.core.enums import CompetitionStatus, PointsReason, QuizCategory
from app.models import Achievement, Competition, Question, Quiz, QuizAnswer, User
from app.services import achievements, points
from app.services.audit import log_action
from app.services.points import BoardRow, ParticipationResult
from app.utils.timeutil import now_utc, today_local

CATEGORY_TITLES = {
    QuizCategory.DAILY: "سؤال اليوم",
    QuizCategory.GENERAL: "معلومات عامة",
    QuizCategory.CULTURE: "ثقافة سودانية",
}


class QuizError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


async def get_or_create_quiz(session: AsyncSession, category: QuizCategory, competition: Competition | None = None) -> Quiz:
    stmt = select(Quiz).where(Quiz.category == category)
    stmt = stmt.where(Quiz.competition_id == competition.id) if competition else stmt.where(Quiz.competition_id.is_(None))
    quiz = await session.scalar(stmt.limit(1))
    if quiz is None:
        title = competition.title if competition else CATEGORY_TITLES.get(category, category.value)
        quiz = Quiz(title=title, category=category, competition_id=competition.id if competition else None)
        session.add(quiz)
        await session.flush()
    return quiz


async def create_question(
    session: AsyncSession,
    actor_id: int | None,
    *,
    category: QuizCategory,
    text: str,
    options: list[str],
    correct_index: int,
    points_value: int | None = None,
    explanation: str | None = None,
    scheduled_for: date | None = None,
    competition_id: int | None = None,
) -> Question:
    if not 2 <= len(options) <= 6:
        raise QuizError("لازم من 2 لـ 6 اختيارات.")
    if not 0 <= correct_index < len(options):
        raise QuizError("رقم الإجابة الصاح برّه الاختيارات.")
    competition = None
    if category is QuizCategory.COMPETITION:
        competition = await session.get(Competition, competition_id) if competition_id else None
        if competition is None:
            raise QuizError("اختار مسابقة صحيحة.")
    if category is QuizCategory.DAILY and scheduled_for is None:
        scheduled_for = today_local()
    if category is not QuizCategory.DAILY:
        scheduled_for = None
    if scheduled_for is not None:
        taken = await session.scalar(select(Question.id).where(Question.scheduled_for == scheduled_for))
        if taken:
            raise QuizError(f"في سؤال مجدول لتاريخ {scheduled_for} من قبل.")
    quiz = await get_or_create_quiz(session, category, competition)
    q = Question(
        quiz_id=quiz.id,
        text=text.strip(),
        options=[o.strip() for o in options],
        correct_option=correct_index,
        points=points_value or POINTS[PointsReason.QUIZ_CORRECT],
        explanation=(explanation or "").strip() or None,
        scheduled_for=scheduled_for,
    )
    session.add(q)
    await session.flush()
    await log_action(session, actor_id, "question.create", "question", q.id, {"category": category.value})
    return q


async def get_qotd(session: AsyncSession) -> Question | None:
    return await session.scalar(
        select(Question)
        .join(Quiz, Quiz.id == Question.quiz_id)
        .where(
            Quiz.category == QuizCategory.DAILY,
            Question.is_active.is_(True),
            Question.scheduled_for <= today_local(),
        )
        .order_by(Question.scheduled_for.desc())
        .limit(1)
    )


async def next_question(session: AsyncSession, user: User, category: QuizCategory) -> Question | None:
    answered = select(QuizAnswer.question_id).where(QuizAnswer.user_id == user.id)
    return await session.scalar(
        select(Question)
        .join(Quiz, Quiz.id == Question.quiz_id)
        .where(
            Quiz.category == category,
            Quiz.is_active.is_(True),
            Question.is_active.is_(True),
            Question.id.not_in(answered),
        )
        .order_by(func.random())
        .limit(1)
    )


async def next_competition_question(session: AsyncSession, user: User, comp: Competition) -> Question | None:
    answered = select(QuizAnswer.question_id).where(QuizAnswer.user_id == user.id)
    return await session.scalar(
        select(Question)
        .join(Quiz, Quiz.id == Question.quiz_id)
        .where(Quiz.competition_id == comp.id, Question.is_active.is_(True), Question.id.not_in(answered))
        .order_by(Question.id)
        .limit(1)
    )


def _comp_running(comp: Competition, now: datetime) -> bool:
    return comp.status == CompetitionStatus.ACTIVE and comp.starts_at <= now < comp.ends_at


@dataclass
class AnswerResult:
    status: str  # correct | wrong | already | unavailable
    question: Question | None = None
    points: int = 0
    participation: ParticipationResult | None = None
    competition_bonus: int = 0
    badges: list[Achievement] = field(default_factory=list)


async def answer(session: AsyncSession, user: User, question_id: int, option: int) -> AnswerResult:
    q = await session.get(Question, question_id)
    if q is None or not q.is_active:
        return AnswerResult("unavailable")
    quiz = await session.get(Quiz, q.quiz_id)
    if quiz is None or not quiz.is_active:
        return AnswerResult("unavailable", q)
    if q.scheduled_for is not None and q.scheduled_for > today_local():
        return AnswerResult("unavailable", q)
    comp: Competition | None = None
    if quiz.competition_id:
        comp = await session.get(Competition, quiz.competition_id)
        if comp is None or not _comp_running(comp, now_utc()):
            return AnswerResult("unavailable", q)
    if not 0 <= option < len(q.options):
        return AnswerResult("unavailable", q)

    correct = option == q.correct_option
    try:
        async with session.begin_nested():
            session.add(
                QuizAnswer(
                    user_id=user.id,
                    question_id=q.id,
                    selected_option=option,
                    is_correct=correct,
                    points_awarded=q.points if correct else 0,
                )
            )
            await session.flush()
    except IntegrityError:
        return AnswerResult("already", q)

    result = AnswerResult("correct" if correct else "wrong", q)
    if correct and await points.award(session, user, q.points, PointsReason.QUIZ_CORRECT, f"q:{q.id}"):
        result.points = q.points
    if comp is not None:
        bonus = POINTS[PointsReason.COMPETITION_PARTICIPATION]
        if await points.award(session, user, bonus, PointsReason.COMPETITION_PARTICIPATION, f"comp:{comp.id}"):
            result.competition_bonus = bonus
    result.participation = await points.record_participation(session, user)
    result.badges = list(result.participation.new_badges) + await achievements.check(session, user)
    return result


# ---------------- Competitions ----------------

async def create_competition(
    session: AsyncSession, actor_id: int, title: str, description: str, starts: date, ends: date
) -> Competition:
    from app.utils.timeutil import local_day_start_utc

    if ends < starts:
        raise QuizError("تاريخ النهاية لازم يكون بعد البداية.")
    starts_at = local_day_start_utc(starts)
    ends_at = local_day_start_utc(ends + timedelta(days=1))  # inclusive end date
    now = now_utc()
    status = CompetitionStatus.ACTIVE if starts_at <= now < ends_at else CompetitionStatus.UPCOMING
    comp = Competition(title=title.strip(), description=description.strip(), starts_at=starts_at, ends_at=ends_at, status=status)
    session.add(comp)
    await session.flush()
    await get_or_create_quiz(session, QuizCategory.COMPETITION, comp)
    await log_action(session, actor_id, "competition.create", "competition", comp.id)
    return comp


async def list_competitions(session: AsyncSession, statuses: list[CompetitionStatus]) -> list[Competition]:
    rows = await session.scalars(
        select(Competition).where(Competition.status.in_(statuses)).order_by(Competition.starts_at.desc()).limit(20)
    )
    return list(rows)


async def competition_board(session: AsyncSession, comp_id: int, limit: int = LEADERBOARD_SIZE) -> list[BoardRow]:
    total = func.sum(QuizAnswer.points_awarded).label("total")
    rows = await session.execute(
        select(User.id, User.display_name, total)
        .join(QuizAnswer, QuizAnswer.user_id == User.id)
        .join(Question, Question.id == QuizAnswer.question_id)
        .join(Quiz, Quiz.id == Question.quiz_id)
        .where(Quiz.competition_id == comp_id, User.is_banned.is_(False))
        .group_by(User.id, User.display_name)
        .having(func.sum(QuizAnswer.points_awarded) > 0)
        .order_by(total.desc(), func.min(QuizAnswer.created_at), User.id)
        .limit(limit)
    )
    return [BoardRow(r[0], r[1], int(r[2])) for r in rows]


async def end_competition(session: AsyncSession, actor_id: int | None, comp_id: int) -> tuple[Competition, User | None]:
    comp = await session.get(Competition, comp_id, with_for_update=True)
    if comp is None:
        raise QuizError("ما لقينا المسابقة.")
    if comp.status == CompetitionStatus.ENDED:
        raise QuizError("المسابقة دي انتهت قبل كده.")
    board = await competition_board(session, comp.id, limit=1)
    winner = await session.get(User, board[0].user_id) if board else None
    comp.status = CompetitionStatus.ENDED
    if comp.ends_at > now_utc():
        comp.ends_at = now_utc()
    comp.winner_user_id = winner.id if winner else None
    if winner:
        await points.award(
            session, winner, POINTS[PointsReason.COMPETITION_WIN], PointsReason.COMPETITION_WIN, f"win:{comp.id}"
        )
    await session.flush()
    await log_action(session, actor_id, "competition.end", "competition", comp.id, {"winner": winner.id if winner else None})
    return comp, winner


async def refresh_competition_statuses(session: AsyncSession) -> list[tuple[Competition, User | None]]:
    now = now_utc()
    upcoming = await session.scalars(
        select(Competition).where(Competition.status == CompetitionStatus.UPCOMING, Competition.starts_at <= now)
    )
    for c in upcoming:
        c.status = CompetitionStatus.ACTIVE
    await session.flush()
    ended = []
    due = list(
        await session.scalars(
            select(Competition).where(Competition.status == CompetitionStatus.ACTIVE, Competition.ends_at <= now)
        )
    )
    for c in due:
        ended.append(await end_competition(session, None, c.id))
    return ended


async def todays_unpublished_qotd(session: AsyncSession) -> Question | None:
    return await session.scalar(
        select(Question).where(Question.scheduled_for == today_local(), Question.published_at.is_(None))
    )


async def scheduled_questions(session: AsyncSession, limit: int = 10) -> list[Question]:
    rows = await session.scalars(
        select(Question)
        .where(Question.scheduled_for >= today_local())
        .order_by(Question.scheduled_for)
        .limit(limit)
    )
    return list(rows)
