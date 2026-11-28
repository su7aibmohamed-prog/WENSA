from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import LoungeCB, Nav, PollCB
from app.bot.feedback import after_commit_notifications, badges_lines, participation_lines
from app.bot.handlers.confessions import begin as begin_confession
from app.bot.keyboards.common import btn, grid, markup, pager
from app.bot.ui import show
from app.core import texts
from app.core.constants import PAGE_SIZE
from app.core.enums import ConfessionKind, LoungeKind
from app.models import Poll, User
from app.services import catalog, confessions, points
from app.services.ratelimit import RateLimiter
from app.utils.text import esc, truncate

router = Router(name="lounge")
BACK = Nav(to="lounge")


def lounge_menu() -> InlineKeyboardMarkup:
    kinds = [btn(label, LoungeCB(action="kind", kind=k.value)) for k, label in texts.LOUNGE_KINDS.items()]
    rows = grid(kinds, 2)
    rows.append([btn(texts.LOUNGE_POLL, LoungeCB(action="poll")), btn(texts.LOUNGE_STORIES, LoungeCB(action="stories"))])
    rows.append([btn(texts.LOUNGE_SHARE_STORY, LoungeCB(action="share"))])
    return markup(rows)


@router.callback_query(Nav.filter(F.to == "lounge"))
async def menu(cb: CallbackQuery) -> None:
    await show(cb, texts.LOUNGE_MENU, lounge_menu())


@router.callback_query(LoungeCB.filter(F.action.in_({"kind", "rand"})))
async def show_kind(cb: CallbackQuery, callback_data: LoungeCB, session: AsyncSession) -> None:
    try:
        kind = LoungeKind(callback_data.kind)
    except ValueError:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    if callback_data.action == "rand":
        post = await catalog.lounge_random(session, kind.value, callback_data.id)
    else:
        post = await catalog.lounge_latest(session, kind.value)
    title = texts.LOUNGE_KINDS[kind]
    if post is None:
        await show(cb, f"<b>{title}</b>\n\n{texts.NOTHING_HERE}", markup(back=BACK))
        return
    rows = [[btn(texts.MORE, LoungeCB(action="rand", kind=kind.value, id=post.id))]]
    await show(cb, f"<b>{title}</b>\n\n{esc(post.content)}", markup(rows, back=BACK))


async def _render_poll(session: AsyncSession, poll: Poll, user: User, extra: str = "") -> tuple[str, InlineKeyboardMarkup]:
    voted = await catalog.user_vote(session, poll, user)
    head = f"{texts.LOUNGE_POLL}\n\n<b>{esc(poll.question)}</b>\n"
    if voted is None:
        rows = [[btn(opt, PollCB(poll_id=poll.id, option=i))] for i, opt in enumerate(poll.options)]
        return head, markup(rows, back=BACK)
    counts = await catalog.poll_results(session, poll)
    total = sum(counts) or 1
    lines = [head]
    for i, (opt, n) in enumerate(zip(poll.options, counts, strict=True)):
        pct = round(n * 100 / total)
        bar = "▰" * (pct // 10) + "▱" * (10 - pct // 10)
        mark = " ✅" if i == voted else ""
        lines.append(f"{esc(opt)}{mark}\n{bar} {pct}% ({n})")
    if extra:
        lines.append("\n" + extra)
    return "\n".join(lines), markup(back=BACK)


@router.callback_query(LoungeCB.filter(F.action == "poll"))
async def poll_view(cb: CallbackQuery, session: AsyncSession, user: User) -> None:
    poll = await catalog.active_poll(session)
    if poll is None:
        await show(cb, f"{texts.LOUNGE_POLL}\n\n{texts.NOTHING_HERE}", markup(back=BACK))
        return
    text, kb = await _render_poll(session, poll, user)
    await show(cb, text, kb)


@router.callback_query(PollCB.filter())
async def poll_vote(cb: CallbackQuery, callback_data: PollCB, session: AsyncSession, user: User, bot: Bot) -> None:
    outcome = await catalog.vote(session, user, callback_data.poll_id, callback_data.option)
    if outcome == "closed":
        await cb.answer(texts.POLL_CLOSED, show_alert=True)
        return
    poll = await session.get(Poll, callback_data.poll_id)
    assert poll is not None
    extra_lines: list[str] = []
    participation = None
    if outcome == "ok":
        participation = await points.record_participation(session, user)
        extra_lines = participation_lines(participation) + badges_lines(participation.new_badges)
    text, kb = await _render_poll(session, poll, user, "\n".join(extra_lines))
    await show(cb, text, kb, toast=texts.POLL_VOTED if outcome == "ok" else texts.POLL_ALREADY)
    await after_commit_notifications(bot, session, participation)


@router.callback_query(LoungeCB.filter(F.action == "stories"))
async def stories(cb: CallbackQuery, callback_data: LoungeCB, session: AsyncSession) -> None:
    page = max(callback_data.page, 0)
    items, total = await confessions.approved_stories(session, page * PAGE_SIZE, PAGE_SIZE)
    if not items:
        await show(cb, f"{texts.LOUNGE_STORIES}\n\n{texts.NOTHING_HERE}", markup(back=BACK))
        return
    body = "\n\n".join(
        f"📖 <b>#{c.id}</b>{' · 📷 الصورة في القناة' if c.photo_file_id else ''}\n{esc(truncate(c.content, 600))}" for c in items
    )
    nav = pager(lambda p: LoungeCB(action="stories", page=p), page, total, PAGE_SIZE)
    await show(cb, f"<b>{texts.LOUNGE_STORIES}</b>\n\n{body}", markup([nav], back=BACK))


@router.callback_query(LoungeCB.filter(F.action == "share"))
async def share_story(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User,
                      limiter: RateLimiter | None = None) -> None:
    await begin_confession(cb, state, session, user, limiter, ConfessionKind.STORY)
