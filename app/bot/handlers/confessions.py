from typing import Any

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import AdmCB, ConfCB, Nav
from app.bot.forms import Field, FormContext, FormError, FormSpec, register, start_form
from app.bot.keyboards.common import btn, grid, markup
from app.bot.staff import notify_staff
from app.bot.ui import show
from app.core import texts
from app.core.constants import CONFESSION_MAX_LEN, CONFESSION_MIN_LEN, CONFESSION_PHOTO_MAX_LEN
from app.core.enums import ConfessionKind
from app.models import User
from app.services import confessions
from app.services.ratelimit import RateLimiter
from app.utils.text import esc, truncate

router = Router(name="confessions")


def confess_menu() -> InlineKeyboardMarkup:
    kinds = [btn(label, ConfCB(action="new", kind=k.value)) for k, label in texts.CONFESS_KINDS.items()]
    rows = grid(kinds, 2) + [[btn(texts.MY_SUBMISSIONS.replace("<b>", "").replace("</b>", ""), ConfCB(action="mine"))]]
    return markup(rows)


def _back_menu() -> InlineKeyboardMarkup:
    return markup(back=Nav(to="confess"))


async def _submit(ctx: FormContext, values: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    kind = ConfessionKind(ctx.ctx["kind"])
    photo = values.get("photo")
    await confessions.validate(ctx.session, ctx.user, values["content"], photo)  # invalid input must not consume quota
    if ctx.limiter is not None:
        result = await ctx.limiter.hit("confession", ctx.user.telegram_id)
        if not result.allowed:
            raise FormError(texts.RATE_LIMITED)
    conf = await confessions.submit(ctx.session, ctx.user, kind, values["content"], photo)
    await ctx.session.commit()
    await notify_staff(
        ctx.bot, ctx.session, f"🗂 مشاركة مجهولة جديدة #{conf.id} مستنية المراجعة.",
        markup([[btn("🗂 افتح المراجعة", AdmCB(s="mod", a="conf"))]], home=False),
    )
    return texts.CONFESS_SUBMITTED, _back_menu()


register(
    FormSpec(
        name="confession",
        title="مشاركة مجهولة 🤐",
        fields=[
            Field(
                "content",
                "النص",
                texts.CONFESS_PROMPT.format(kind="مشاركتك", min=CONFESSION_MIN_LEN, max=CONFESSION_MAX_LEN),
                min_len=CONFESSION_MIN_LEN,
                max_len=CONFESSION_MAX_LEN,
            ),
            Field(
                "photo",
                "الصورة",
                texts.CONFESS_PHOTO_PROMPT,
                kind="photo",
                required=False,
                check=lambda _v, vals: texts.PHOTO_TEXT_TOO_LONG.format(n=CONFESSION_PHOTO_MAX_LEN)
                if len(vals.get("content", "")) > CONFESSION_PHOTO_MAX_LEN else None,
            ),
        ],
        on_submit=_submit,
        preview=lambda v, _l: confessions.preview(v["content"]) + (f"\n\n{texts.PHOTO_ATTACHED}" if v.get("photo") else ""),
        cancel_markup=_back_menu,
    )
)


@router.callback_query(Nav.filter(F.to == "confess"))
async def menu(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await show(cb, texts.CONFESS_MENU, confess_menu())


async def begin(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User,
                limiter: RateLimiter | None, kind: ConfessionKind) -> None:
    if limiter is not None and not await limiter.peek("confession", user.telegram_id):
        await cb.answer(texts.RATE_LIMITED, show_alert=True)
        return
    await start_form(cb, state, session, user, "confession", ctx={"kind": kind.value})


@router.callback_query(ConfCB.filter(F.action == "new"))
async def new(cb: CallbackQuery, callback_data: ConfCB, state: FSMContext, session: AsyncSession, user: User,
              limiter: RateLimiter | None = None) -> None:
    try:
        kind = ConfessionKind(callback_data.kind)
    except ValueError:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    await begin(cb, state, session, user, limiter, kind)


@router.callback_query(ConfCB.filter(F.action == "mine"))
async def mine(cb: CallbackQuery, session: AsyncSession, user: User) -> None:
    items = await confessions.list_for_user(session, user)
    if not items:
        await show(cb, f"{texts.MY_SUBMISSIONS}\n\n{texts.NOTHING_HERE}", _back_menu())
        return
    lines = [texts.MY_SUBMISSIONS, ""]
    for c in items:
        status = texts.STATUS_LABELS.get(c.status, c.status)  # type: ignore[call-overload]
        pic = " 📷" if c.photo_file_id else ""
        lines.append(f"#{c.id} · {status}{pic}\n<i>{esc(truncate(c.content, 80))}</i>\n")
    await show(cb, "\n".join(lines), _back_menu())
