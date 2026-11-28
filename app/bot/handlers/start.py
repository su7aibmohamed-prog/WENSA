from urllib.parse import quote

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import Nav
from app.bot.keyboards.channel import deep_link
from app.bot.keyboards.common import home_only, markup, url_btn
from app.bot.keyboards.main import main_menu
from app.bot.ui import show
from app.core import texts
from app.core.constants import POINTS
from app.core.enums import PointsReason
from app.models import User
from app.services import referrals
from app.services import users as user_service

router = Router(name="start")


@router.message(CommandStart(deep_link=True))
@router.message(CommandStart())
async def cmd_start(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    session: AsyncSession,
    user: User,
    user_created: bool = False,
) -> None:
    await state.clear()
    payload = (command.args or "").strip()
    if payload.startswith(referrals.REF_PREFIX) and user_created:
        await referrals.register(session, user, payload[len(referrals.REF_PREFIX):], is_bot=bool(message.from_user and message.from_user.is_bot))
    if payload.startswith("ad_") and payload[3:].isdigit():
        from app.bot.handlers.market import open_contact

        await open_contact(message, session, user, int(payload[3:]))
        return
    if payload == "qotd":
        from app.bot.handlers.challenges import show_qotd

        await show_qotd(message, session, user)
        return
    text = texts.WELCOME + (texts.WELCOME_NEW_HINT if user_created else "")
    await message.answer(text, reply_markup=main_menu())


@router.message(Command("menu"))
async def cmd_menu(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(texts.MAIN_MENU, reply_markup=main_menu())


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(texts.HELP, reply_markup=home_only())


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(texts.CANCELLED, reply_markup=main_menu())


@router.callback_query(Nav.filter(F.to == "home"))
async def nav_home(cb: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await show(cb, texts.MAIN_MENU, main_menu())


@router.callback_query(Nav.filter(F.to == "share"))
async def nav_share(cb: CallbackQuery, session: AsyncSession, user: User, bot: Bot) -> None:
    me = await bot.me()
    link = deep_link(me.username or "", f"{referrals.REF_PREFIX}{user.referral_code}")
    stats = await user_service.stats(session, user)
    share_url = f"https://t.me/share/url?url={quote(link)}&text={quote(texts.SHARE_TEXT)}"
    text = texts.SHARE.format(
        link=link, points=POINTS[PointsReason.REFERRAL], count=stats.referrals, pending=stats.pending_referrals
    )
    await show(cb, text, markup([[url_btn(texts.SHARE_BUTTON, share_url)]]))
