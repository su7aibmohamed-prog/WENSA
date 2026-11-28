from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import Nav, PrCB, PtCB
from app.bot.handlers.challenges import render_board
from app.bot.keyboards.common import btn, markup
from app.bot.ui import show
from app.core import texts
from app.core.constants import POINTS, STREAK_BONUS_EVERY, STREAK_BONUS_POINTS
from app.core.enums import PointsReason
from app.models import User
from app.services import points
from app.utils.timeutil import fmt_date, month_start_utc, week_start_utc

router = Router(name="points")
BACK = Nav(to="points")


async def render_points(session: AsyncSession, user: User) -> tuple[str, InlineKeyboardMarkup]:
    rank, _ = await points.rank_since(session, user, week_start_utc())
    text = texts.POINTS_MENU.format(
        points=user.points,
        streak=user.streak_current,
        rank=f"#{rank}" if rank else "لسه ما عندك نقاط الأسبوع ده",
        daily=POINTS[PointsReason.DAILY_PARTICIPATION],
        quiz=POINTS[PointsReason.QUIZ_CORRECT],
        contrib=POINTS[PointsReason.CONTRIBUTION_APPROVED],
        referral=POINTS[PointsReason.REFERRAL],
        streak_every=STREAK_BONUS_EVERY,
        streak_bonus=STREAK_BONUS_POINTS,
    )
    rows = [
        [btn(texts.WEEKLY_BOARD, PtCB(action="week")), btn(texts.MONTHLY_BOARD, PtCB(action="month"))],
        [btn(texts.ALLTIME_BOARD, PtCB(action="all")), btn(texts.POINTS_HISTORY, PtCB(action="history"))],
        [btn(texts.BADGES_TITLE, PrCB(action="badges")), btn(texts.SECTIONS["share"], Nav(to="share"))],
    ]
    return text, markup(rows)


@router.callback_query(Nav.filter(F.to == "points"))
async def menu(cb: CallbackQuery, session: AsyncSession, user: User) -> None:
    text, kb = await render_points(session, user)
    await show(cb, text, kb)


@router.message(Command("points"))
async def cmd_points(message: Message, session: AsyncSession, user: User) -> None:
    text, kb = await render_points(session, user)
    await message.answer(text, reply_markup=kb)


@router.callback_query(PtCB.filter(F.action.in_({"week", "month", "all"})))
async def board(cb: CallbackQuery, callback_data: PtCB, session: AsyncSession, user: User) -> None:
    since = {"week": week_start_utc(), "month": month_start_utc(), "all": None}[callback_data.action]
    title = {"week": texts.WEEKLY_BOARD, "month": texts.MONTHLY_BOARD, "all": texts.ALLTIME_BOARD}[callback_data.action]
    rows = await points.leaderboard(session, since)
    await show(cb, render_board(title, rows, user), markup(back=BACK))


@router.callback_query(PtCB.filter(F.action == "history"))
async def history(cb: CallbackQuery, session: AsyncSession, user: User) -> None:
    items = await points.history(session, user)
    if not items:
        await show(cb, f"<b>{texts.POINTS_HISTORY}</b>\n\n{texts.NOTHING_HERE}", markup(back=BACK))
        return
    lines = [f"<b>{texts.POINTS_HISTORY}</b>", ""]
    for t in items:
        label = texts.POINTS_REASONS.get(PointsReason(t.reason), t.reason)
        sign = "+" if t.amount > 0 else ""
        lines.append(f"{fmt_date(t.created_at)} · {label}: <b>{sign}{t.amount}</b>")
    await show(cb, "\n".join(lines), markup(back=BACK))
