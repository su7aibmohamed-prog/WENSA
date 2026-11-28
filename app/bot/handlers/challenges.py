from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import AnsCB, ChCB, Nav
from app.bot.feedback import after_commit_notifications, badges_lines, participation_lines
from app.bot.keyboards.common import btn, markup
from app.bot.ui import show
from app.core import texts
from app.core.enums import CompetitionStatus, QuizCategory
from app.models import Competition, Question, Quiz, User
from app.services import points, quizzes
from app.services.points import BoardRow
from app.utils.text import esc, truncate
from app.utils.timeutil import fmt_date, month_start_utc, now_utc, week_start_utc

router = Router(name="challenges")
BACK = Nav(to="challenges")
MEDALS = ["🥇", "🥈", "🥉"]


def challenges_menu() -> InlineKeyboardMarkup:
    rows = [
        [btn(texts.QOTD, ChCB(action="qotd"))],
        [btn(texts.QUIZ_GENERAL, ChCB(action="general")), btn(texts.QUIZ_CULTURE, ChCB(action="culture"))],
        [btn(texts.COMPETITIONS, ChCB(action="comps")), btn(texts.COMP_HISTORY, ChCB(action="history"))],
        [btn(texts.WEEKLY_BOARD, ChCB(action="week")), btn(texts.MONTHLY_BOARD, ChCB(action="month"))],
    ]
    return markup(rows)


def render_board(title: str, rows: list[BoardRow], me: User | None = None) -> str:
    if not rows:
        return f"<b>{title}</b>\n\n{texts.NOTHING_HERE}"
    lines = [f"<b>{title}</b>", ""]
    for i, r in enumerate(rows):
        medal = MEDALS[i] if i < 3 else f"{i + 1}."
        you = " ← إنت" if me and r.user_id == me.id else ""
        lines.append(f"{medal} {esc(truncate(r.name, 24))} — {r.points} ⭐{you}")
    return "\n".join(lines)


def question_markup(q: Question, back: Nav | ChCB = BACK) -> InlineKeyboardMarkup:
    rows = [[btn(opt, AnsCB(q=q.id, o=i))] for i, opt in enumerate(q.options)]
    return markup(rows, back=back)


def question_text(header: str, q: Question) -> str:
    return f"<b>{header}</b>\n\n{esc(q.text)}\n\n⭐ {q.points} نقطة للإجابة الصاح"


@router.callback_query(Nav.filter(F.to == "challenges"))
async def menu(cb: CallbackQuery) -> None:
    await show(cb, texts.CHALLENGES_MENU, challenges_menu())


async def show_qotd(event: Message | CallbackQuery, session: AsyncSession, user: User) -> None:
    q = await quizzes.get_qotd(session)
    if q is None:
        await show(event, f"<b>{texts.QOTD}</b>\n\n{texts.NOTHING_HERE}", markup(back=BACK))
        return
    await show(event, question_text(texts.QOTD, q), question_markup(q))


@router.callback_query(ChCB.filter(F.action == "qotd"))
async def qotd(cb: CallbackQuery, session: AsyncSession, user: User) -> None:
    await show_qotd(cb, session, user)


@router.callback_query(ChCB.filter(F.action.in_({"general", "culture"})))
async def quiz(cb: CallbackQuery, callback_data: ChCB, session: AsyncSession, user: User) -> None:
    category = QuizCategory(callback_data.action)
    header = texts.QUIZ_GENERAL if category is QuizCategory.GENERAL else texts.QUIZ_CULTURE
    q = await quizzes.next_question(session, user, category)
    if q is None:
        await show(cb, f"<b>{header}</b>\n\n{texts.NO_MORE_QUESTIONS}", markup(back=BACK))
        return
    await show(cb, question_text(header, q), question_markup(q))


@router.callback_query(AnsCB.filter())
async def on_answer(cb: CallbackQuery, callback_data: AnsCB, session: AsyncSession, user: User, bot: Bot) -> None:
    result = await quizzes.answer(session, user, callback_data.q, callback_data.o)
    if result.status == "unavailable":
        await cb.answer(texts.QUESTION_UNAVAILABLE, show_alert=True)
        return
    if result.status == "already":
        await cb.answer(texts.ANSWER_ALREADY, show_alert=True)
        return
    q = result.question
    assert q is not None
    quiz_row = await session.get(Quiz, q.quiz_id)
    lines = [f"<b>{esc(q.text)}</b>", ""]
    if result.status == "correct":
        lines.append(texts.ANSWER_CORRECT.format(points=result.points))
    else:
        lines.append(texts.ANSWER_WRONG.format(correct=esc(q.options[q.correct_option])))
    if q.explanation:
        lines.append(f"💡 {esc(q.explanation)}")
    if result.competition_bonus:
        lines.append(f"🏁 مشاركة في المسابقة: +{result.competition_bonus}")
    lines += participation_lines(result.participation) + badges_lines(result.badges)
    rows = []
    if quiz_row and quiz_row.category in (QuizCategory.GENERAL, QuizCategory.CULTURE):
        rows.append([btn("➡️ السؤال الجاي", ChCB(action=quiz_row.category))])
    elif quiz_row and quiz_row.competition_id:
        rows.append([btn("➡️ السؤال الجاي", ChCB(action="play", id=quiz_row.competition_id))])
    await show(cb, "\n".join(lines), markup(rows, back=BACK), toast="✅" if result.status == "correct" else "❌")
    await after_commit_notifications(bot, session, result.participation)


@router.callback_query(ChCB.filter(F.action == "comps"))
async def comps(cb: CallbackQuery, session: AsyncSession) -> None:
    items = await quizzes.list_competitions(session, [CompetitionStatus.ACTIVE, CompetitionStatus.UPCOMING])
    if not items:
        await show(cb, f"<b>{texts.COMPETITIONS}</b>\n\n{texts.NOTHING_HERE}", markup(back=BACK))
        return
    rows = [[btn(f"{texts.COMP_STATUS_LABELS[CompetitionStatus(c.status)]} {c.title}", ChCB(action="comp", id=c.id))] for c in items]
    await show(cb, f"<b>{texts.COMPETITIONS}</b>\nاختار مسابقة 👇", markup(rows, back=BACK))


@router.callback_query(ChCB.filter(F.action == "comp"))
async def comp_view(cb: CallbackQuery, callback_data: ChCB, session: AsyncSession, user: User) -> None:
    comp = await session.get(Competition, callback_data.id)
    if comp is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    board = await quizzes.competition_board(session, comp.id, limit=5)
    status = texts.COMP_STATUS_LABELS[CompetitionStatus(comp.status)]
    text = (
        f"🏁 <b>{esc(comp.title)}</b>\n{status}\n"
        f"📅 {fmt_date(comp.starts_at)} ← {fmt_date(comp.ends_at)}\n\n{esc(comp.description)}\n\n"
        + render_board("🏆 المتصدرين", board, user)
    )
    rows = []
    if comp.status == CompetitionStatus.ACTIVE:
        rows.append([btn("▶️ ابدأ / كمّل", ChCB(action="play", id=comp.id))])
    await show(cb, text, markup(rows, back=ChCB(action="comps")))


@router.callback_query(ChCB.filter(F.action == "play"))
async def comp_play(cb: CallbackQuery, callback_data: ChCB, session: AsyncSession, user: User) -> None:
    comp = await session.get(Competition, callback_data.id)
    if comp is None or comp.status != CompetitionStatus.ACTIVE or not comp.starts_at <= now_utc() < comp.ends_at:
        await cb.answer(texts.COMP_NOT_ACTIVE, show_alert=True)
        return
    q = await quizzes.next_competition_question(session, user, comp)
    back = ChCB(action="comp", id=comp.id)
    if q is None:
        await show(cb, f"🏁 <b>{esc(comp.title)}</b>\n\n{texts.NO_MORE_QUESTIONS}", markup(back=back))
        return
    await show(cb, question_text(f"🏁 {esc(comp.title)}", q), question_markup(q, back))


@router.callback_query(ChCB.filter(F.action == "history"))
async def history(cb: CallbackQuery, session: AsyncSession) -> None:
    items = await quizzes.list_competitions(session, [CompetitionStatus.ENDED])
    if not items:
        await show(cb, f"<b>{texts.COMP_HISTORY}</b>\n\n{texts.NOTHING_HERE}", markup(back=BACK))
        return
    lines = [f"<b>{texts.COMP_HISTORY}</b>", ""]
    for c in items:
        winner = await session.get(User, c.winner_user_id) if c.winner_user_id else None
        lines.append(f"🏁 {esc(c.title)} · {fmt_date(c.ends_at)}\n🏆 {esc(winner.display_name) if winner else 'بدون فائز'}\n")
    rows = [[btn(f"📊 {c.title}", ChCB(action="comp", id=c.id))] for c in items[:8]]
    await show(cb, "\n".join(lines), markup(rows, back=BACK))


@router.callback_query(ChCB.filter(F.action.in_({"week", "month"})))
async def boards(cb: CallbackQuery, callback_data: ChCB, session: AsyncSession, user: User) -> None:
    weekly = callback_data.action == "week"
    since = week_start_utc() if weekly else month_start_utc()
    rows = await points.leaderboard(session, since)
    title = texts.WEEKLY_BOARD if weekly else texts.MONTHLY_BOARD
    await show(cb, render_board(title, rows, user), markup(back=BACK))
