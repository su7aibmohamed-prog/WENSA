from typing import Any

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import ConfCB, Nav, PrCB
from app.bot.forms import Field, FormContext, FormSpec, register, start_form
from app.bot.keyboards.common import btn, grid, markup
from app.bot.ui import show
from app.core import texts
from app.core.constants import POINTS
from app.core.enums import PointsReason
from app.models import Achievement, User
from app.repositories import users as repo
from app.services import notify, referrals
from app.services import users as user_service
from app.utils.text import esc
from app.utils.timeutil import fmt_date

router = Router(name="profile")
BACK = Nav(to="profile")


async def render_profile(session: AsyncSession, user: User) -> tuple[str, InlineKeyboardMarkup]:
    profile = await repo.get_profile(session, user.id)
    interests = await repo.interests_of(session, user.id)
    stats = await user_service.stats(session, user)
    text = texts.PROFILE.format(
        name=esc(user.display_name),
        username=f"@{esc(user.username)}" if user.username else texts.NOT_SET,
        country=esc(profile.country) if profile.country else texts.NOT_SET,
        city=esc(profile.city) if profile.city else texts.NOT_SET,
        interests="، ".join(f"{i.emoji} {esc(i.name)}" for i in interests) or texts.NOT_SET,
        joined=fmt_date(user.created_at),
        points=user.points,
        streak=user.streak_current,
        best=user.streak_best,
        referrals=stats.referrals,
        badges=" ".join(b.emoji for b in stats.badges) or "—",
        visible="✅ ظاهر" if profile.show_in_city_stats else "🙈 مخفي",
    )
    rows = [
        [btn("🌍 البلد", PrCB(action="country")), btn("🏙 المدينة", PrCB(action="city"))],
        [btn("🎯 الاهتمامات", PrCB(action="interests")), btn("👀 الظهور", PrCB(action="visibility"))],
        [btn(texts.BADGES_TITLE, PrCB(action="badges")), btn("📋 مشاركاتي", ConfCB(action="mine"))],
    ]
    return text, markup(rows)


async def _notify_referrer(bot: Bot, session: AsyncSession, user: User) -> None:
    referrer = await referrals.try_reward(session, user)
    if referrer is not None:
        await session.commit()
        await notify.send(bot, referrer.telegram_id, texts.REFERRAL_REWARDED.format(points=POINTS[PointsReason.REFERRAL]))


@router.callback_query(Nav.filter(F.to == "profile"))
async def profile(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User) -> None:
    await state.clear()
    text, kb = await render_profile(session, user)
    await show(cb, text, kb)


@router.message(Command("profile"))
async def cmd_profile(message: Message, state: FSMContext, session: AsyncSession, user: User) -> None:
    await state.clear()
    text, kb = await render_profile(session, user)
    await message.answer(text, reply_markup=kb)


@router.callback_query(PrCB.filter(F.action == "country"))
async def choose_country(cb: CallbackQuery) -> None:
    buttons = [btn(c, PrCB(action="setcountry", id=i)) for i, c in enumerate(texts.COUNTRIES)]
    await show(cb, texts.CHOOSE_COUNTRY, markup(grid(buttons, 3), back=BACK))


@router.callback_query(PrCB.filter(F.action == "setcountry"))
async def set_country(cb: CallbackQuery, callback_data: PrCB, session: AsyncSession, user: User, bot: Bot) -> None:
    if not 0 <= callback_data.id < len(texts.COUNTRIES):
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    await user_service.set_country(session, user, texts.COUNTRIES[callback_data.id])
    text, kb = await render_profile(session, user)
    await show(cb, text, kb, toast=texts.SAVED)
    await _notify_referrer(bot, session, user)


async def _city_submit(ctx: FormContext, v: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    await user_service.set_city(ctx.session, ctx.user, v.get("city"))
    text, kb = await render_profile(ctx.session, ctx.user)
    return f"{texts.SAVED}\n\n{text}", kb


register(
    FormSpec(
        name="city",
        title="مدينتي",
        fields=[Field("city", "المدينة", texts.CITY_PROMPT, required=False, min_len=2, max_len=64,
                      check=lambda v, _: None if v is None or not any(ch.isdigit() for ch in v) else "اسم المدينة ما بيكون فيه أرقام.")],
        on_submit=_city_submit,
        confirm=False,
        cancel_markup=lambda: markup(back=BACK),
    )
)


@router.callback_query(PrCB.filter(F.action == "city"))
async def city(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User) -> None:
    await start_form(cb, state, session, user, "city")


async def _interests_markup(session: AsyncSession, user: User) -> InlineKeyboardMarkup:
    mine = {i.id for i in await repo.interests_of(session, user.id)}
    buttons = [
        btn(f"{'✅ ' if i.id in mine else ''}{i.emoji} {i.name}", PrCB(action="toggle", id=i.id))
        for i in await repo.all_interests(session)
    ]
    return markup(grid(buttons, 2) + [[btn(texts.DONE, BACK)]], back=None)


@router.callback_query(PrCB.filter(F.action == "interests"))
async def interests(cb: CallbackQuery, session: AsyncSession, user: User) -> None:
    await show(cb, texts.INTERESTS_PROMPT, await _interests_markup(session, user))


@router.callback_query(PrCB.filter(F.action == "toggle"))
async def toggle_interest(cb: CallbackQuery, callback_data: PrCB, session: AsyncSession, user: User) -> None:
    from app.models import Interest

    if await session.get(Interest, callback_data.id) is None:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    await user_service.toggle_interest(session, user, callback_data.id)
    await show(cb, texts.INTERESTS_PROMPT, await _interests_markup(session, user))


@router.callback_query(PrCB.filter(F.action == "visibility"))
async def visibility(cb: CallbackQuery, session: AsyncSession, user: User) -> None:
    visible = await user_service.toggle_city_visibility(session, user)
    text, kb = await render_profile(session, user)
    await show(cb, text, kb, toast="✅ بقيت ظاهر في إحصائيات المدينة" if visible else "🙈 بقيت مخفي")


@router.callback_query(PrCB.filter(F.action == "badges"))
async def badges(cb: CallbackQuery, session: AsyncSession, user: User) -> None:
    stats = await user_service.stats(session, user)
    owned = {b.id for b in stats.badges}
    all_badges = list(await session.scalars(select(Achievement).order_by(Achievement.id)))
    lines = [f"<b>{texts.BADGES_TITLE}</b>", ""]
    for a in all_badges:
        mark = a.emoji if a.id in owned else "🔒"
        lines.append(f"{mark} <b>{esc(a.name)}</b> — {esc(a.description)}")
    await show(cb, "\n".join(lines), markup(back=BACK))
