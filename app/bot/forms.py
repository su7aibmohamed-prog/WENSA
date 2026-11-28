"""Generic step-by-step form wizard on top of aiogram FSM.

A FormSpec declares fields (text/int/date/url/choice/lines) with validation, an optional
confirmation preview, an optional permission re-checked at submit time, and an async
`on_submit` callback. All values stored in FSM are JSON-serialisable (Redis storage safe).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from aiogram import Bot, F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.callbacks import FormCB
from app.bot.keyboards.common import btn, grid, home_only
from app.bot.ui import show
from app.core import texts
from app.core.enums import Permission, Role
from app.core.logging import get_logger
from app.models import User
from app.services.admins import get_role, role_has
from app.services.confessions import SubmissionError
from app.services.ratelimit import RateLimiter
from app.utils.text import esc, truncate

log = get_logger(__name__)


class FormStates(StatesGroup):
    filling = State()
    confirming = State()


class FormError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class FormContext:
    session: AsyncSession
    bot: Bot
    user: User
    state: FSMContext
    limiter: RateLimiter | None
    ctx: dict[str, Any]
    labels: dict[str, str]


Choices = list[tuple[str, str]]  # (value, label)
ChoiceProvider = Callable[[AsyncSession, User, dict[str, Any]], Awaitable[Choices]]
Check = Callable[[Any, dict[str, Any]], str | None]
SubmitResult = tuple[str, InlineKeyboardMarkup | None]


@dataclass
class Field:
    key: str
    label: str
    prompt: str
    kind: str = "text"  # text | int | date | url | choice | lines | photo
    required: bool = True
    min_len: int = 1
    max_len: int = 1000
    min_value: int | None = None
    max_value: int | None = None
    choices: Choices | ChoiceProvider | None = None
    check: Check | None = None
    when: Callable[[dict[str, Any]], bool] | None = None  # ask only if True


@dataclass
class FormSpec:
    name: str
    title: str
    fields: list[Field]
    on_submit: Callable[[FormContext, dict[str, Any]], Awaitable[SubmitResult]]
    confirm: bool = True
    permission: Permission | None = None
    preview: Callable[[dict[str, Any], dict[str, str]], str] | None = None
    cancel_markup: Callable[[], InlineKeyboardMarkup] = field(default=home_only)


FORMS: dict[str, FormSpec] = {}


def register(spec: FormSpec) -> FormSpec:
    FORMS[spec.name] = spec
    return spec


def _fields(spec: FormSpec, only: list[str] | None) -> list[Field]:
    return [f for f in spec.fields if not only or f.key in only]


async def start_form(
    event: Message | CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    user: User,
    name: str,
    ctx: dict[str, Any] | None = None,
    only: list[str] | None = None,
) -> None:
    if name not in FORMS:
        raise KeyError(name)
    await state.set_state(FormStates.filling)
    await state.set_data({"form": name, "only": only, "idx": 0, "values": {}, "labels": {}, "ctx": ctx or {}})
    await _ask(event, state, session, user)


async def _resolve_choices(fld: Field, session: AsyncSession, user: User, values: dict[str, Any]) -> Choices:
    if fld.choices is None:
        return []
    if callable(fld.choices):
        return await fld.choices(session, user, values)
    return list(fld.choices)


async def _ask(event: Message | CallbackQuery, state: FSMContext, session: AsyncSession, user: User, error: str | None = None) -> None:
    data = await state.get_data()
    spec = FORMS.get(data.get("form", ""))
    if spec is None or data.get("idx", 0) >= len(_fields(spec, data.get("only"))):
        await state.clear()  # state vanished (e.g. cleared by another action): fail safe, never crash
        await show(event, texts.CANCELLED, home_only())
        return
    flds = _fields(spec, data["only"])
    fld = flds[data["idx"]]
    choices = await _resolve_choices(fld, session, user, data["values"])
    await state.update_data(choices=[c[0] for c in choices], choice_labels=[c[1] for c in choices])
    rows = grid([btn(label, FormCB(action="pick", i=i)) for i, (_, label) in enumerate(choices)], 2)
    controls = []
    if not fld.required:
        controls.append(btn(texts.SKIP, FormCB(action="skip")))
    controls.append(btn(texts.CANCEL, FormCB(action="cancel")))
    rows.append(controls)
    step = f" ({data['idx'] + 1}/{len(flds)})" if len(flds) > 1 else ""
    text = f"📝 <b>{esc(spec.title)}</b>{step}\n\n{fld.prompt}"
    if fld.kind == "choice" and not choices:
        text += "\n\n" + texts.NOTHING_HERE
    if error:
        text = f"⚠️ {error}\n\n" + text
    await show(event, text, InlineKeyboardMarkup(inline_keyboard=rows))


def parse_value(fld: Field, raw: str, values: dict[str, Any]) -> Any:
    """Validate and convert raw text into a JSON-serialisable value. Raises FormError."""
    raw = raw.strip()
    if fld.kind == "int":
        try:
            num = int(raw.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")))
        except ValueError as e:
            raise FormError(texts.FORM_BAD_INT) from e
        if (fld.min_value is not None and num < fld.min_value) or (fld.max_value is not None and num > fld.max_value):
            raise FormError(f"الرقم لازم يكون بين {fld.min_value} و {fld.max_value}.")
        value: Any = num
    elif fld.kind == "date":
        try:
            value = date.fromisoformat(raw).isoformat()
        except ValueError as e:
            raise FormError(texts.FORM_BAD_DATE) from e
    elif fld.kind == "url":
        if not raw.lower().startswith("https://") or len(raw) > 500 or " " in raw:
            raise FormError(texts.FORM_BAD_URL)
        value = raw
    elif fld.kind == "lines":
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if not lines:
            raise FormError(texts.FORM_NEED_TEXT)
        if any(len(ln) > fld.max_len for ln in lines):
            raise FormError(texts.FORM_TOO_LONG.format(n=fld.max_len))
        value = lines
    else:
        if len(raw) < fld.min_len:
            raise FormError(texts.FORM_TOO_SHORT.format(n=fld.min_len))
        if len(raw) > fld.max_len:
            raise FormError(texts.FORM_TOO_LONG.format(n=fld.max_len))
        value = raw
    if fld.check:
        err = fld.check(value, values)
        if err:
            raise FormError(err)
    return value


async def _store_and_advance(event: Message | CallbackQuery, state: FSMContext, session: AsyncSession, user: User,
                             key: str, value: Any, label: str | None) -> None:
    data = await state.get_data()
    values, labels = data["values"], data["labels"]
    values[key] = value
    if label is not None:
        labels[key] = label
    idx = data["idx"] + 1
    spec = FORMS[data["form"]]
    flds = _fields(spec, data["only"])
    while idx < len(flds) and flds[idx].when is not None and not flds[idx].when(values):  # type: ignore[misc]
        idx += 1
    await state.update_data(values=values, labels=labels, idx=idx)
    if idx < len(flds):
        await _ask(event, state, session, user)
    elif spec.confirm:
        await state.set_state(FormStates.confirming)
        preview = spec.preview(values, labels) if spec.preview else _default_preview(flds, values, labels)
        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [btn(texts.CONFIRM, FormCB(action="ok"))],
                [btn(texts.REDO, FormCB(action="redo")), btn(texts.CANCEL, FormCB(action="cancel"))],
            ]
        )
        await show(event, texts.FORM_PREVIEW.format(preview=preview), kb)
    else:
        await _submit(event, state, session, user, event.bot)  # type: ignore[arg-type]


def _default_preview(flds: list[Field], values: dict[str, Any], labels: dict[str, str]) -> str:
    lines = []
    for f in flds:
        if f.when is not None and not f.when(values):
            continue
        v = values.get(f.key)
        if f.kind == "photo":
            lines.append(f"<b>{esc(f.label)}:</b> {texts.PHOTO_ATTACHED if v else '—'}")
            continue
        shown = labels.get(f.key) or ("\n".join(v) if isinstance(v, list) else v)
        lines.append(f"<b>{esc(f.label)}:</b> {esc(truncate(str(shown), 700)) if shown not in (None, '') else '—'}")
    return "\n".join(lines)


async def _submit(event: Message | CallbackQuery, state: FSMContext, session: AsyncSession, user: User, bot: Bot,
                  limiter: RateLimiter | None = None) -> None:
    data = await state.get_data()
    spec = FORMS[data["form"]]
    if spec.permission is not None:
        role: Role | None = await get_role(session, user.telegram_id)  # re-check: role may have been revoked
        if not role_has(role, spec.permission):
            await state.clear()
            await show(event, texts.NOT_ALLOWED, home_only())
            return
    fctx = FormContext(session, bot, user, state, limiter, data["ctx"], data["labels"])
    try:
        text, kb = await spec.on_submit(fctx, data["values"])
    except (FormError, SubmissionError) as e:
        kb_err = InlineKeyboardMarkup(
            inline_keyboard=[[btn(texts.REDO, FormCB(action="redo")), btn(texts.CANCEL, FormCB(action="cancel"))]]
        )
        await show(event, f"⚠️ {e.message}", kb_err)
        return
    await state.clear()
    await show(event, text, kb or spec.cancel_markup())


router = Router(name="forms")


@router.callback_query(FormCB.filter(F.action == "cancel"))
async def on_cancel(cb: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    spec = FORMS.get(data.get("form", ""))
    await state.clear()
    await show(cb, texts.CANCELLED, spec.cancel_markup() if spec else home_only())


@router.callback_query(FormStates.filling, FormCB.filter(F.action == "pick"))
async def on_pick(cb: CallbackQuery, callback_data: FormCB, state: FSMContext, session: AsyncSession, user: User) -> None:
    data = await state.get_data()
    spec = FORMS[data["form"]]
    fld = _fields(spec, data["only"])[data["idx"]]
    choices, labels = data.get("choices", []), data.get("choice_labels", [])
    if fld.kind != "choice" or not 0 <= callback_data.i < len(choices):
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    value = choices[callback_data.i]
    if fld.check:
        err = fld.check(value, data["values"])
        if err:
            await _ask(cb, state, session, user, error=err)
            return
    await _store_and_advance(cb, state, session, user, fld.key, value, labels[callback_data.i])


@router.callback_query(FormStates.filling, FormCB.filter(F.action == "skip"))
async def on_skip(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User) -> None:
    data = await state.get_data()
    fld = _fields(FORMS[data["form"]], data["only"])[data["idx"]]
    if fld.required:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    await _store_and_advance(cb, state, session, user, fld.key, None, None)


@router.callback_query(FormStates.confirming, FormCB.filter(F.action == "ok"))
async def on_ok(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User, bot: Bot,
                limiter: RateLimiter | None = None) -> None:
    await _submit(cb, state, session, user, bot, limiter)


@router.callback_query(FormStates.confirming, FormCB.filter(F.action == "redo"))
@router.callback_query(FormStates.filling, FormCB.filter(F.action == "redo"))
async def on_redo(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User) -> None:
    data = await state.get_data()
    await state.set_state(FormStates.filling)
    await state.update_data(idx=0, values={}, labels={})
    if data.get("form") in FORMS:
        await _ask(cb, state, session, user)
    else:
        await state.clear()
        await show(cb, texts.CANCELLED, home_only())


@router.callback_query(FormCB.filter())
async def on_stale(cb: CallbackQuery) -> None:
    await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)


@router.message(FormStates.filling, F.text.startswith("/"))
@router.message(FormStates.confirming, F.text.startswith("/"))
async def on_command_during_form(message: Message, state: FSMContext) -> None:
    """A command aborts the form and is then dispatched normally (never saved as a form value)."""
    await state.clear()
    raise SkipHandler


@router.message(FormStates.filling, F.text, ~F.text.startswith("/"))
async def on_text(message: Message, state: FSMContext, session: AsyncSession, user: User) -> None:
    data = await state.get_data()
    spec = FORMS.get(data.get("form", ""))
    if spec is None:
        await state.clear()
        return
    fld = _fields(spec, data["only"])[data["idx"]]
    if fld.kind == "choice":
        await message.answer(texts.FORM_CHOOSE_FROM_BUTTONS)
        return
    if fld.kind == "photo":
        await _ask(message, state, session, user, error=texts.FORM_NEED_PHOTO)
        return
    try:
        value = parse_value(fld, message.text or "", data["values"])
    except FormError as e:
        await _ask(message, state, session, user, error=e.message)
        return
    await _store_and_advance(message, state, session, user, fld.key, value, None)


def _current_field(data: dict[str, Any]) -> Field | None:
    spec = FORMS.get(data.get("form", ""))
    if spec is None:
        return None
    flds = _fields(spec, data["only"])
    return flds[data["idx"]] if data["idx"] < len(flds) else None


@router.message(FormStates.filling, F.photo)
@router.message(FormStates.confirming, F.photo)
async def on_photo(message: Message, state: FSMContext, session: AsyncSession, user: User) -> None:
    data = await state.get_data()
    if message.media_group_id and data.get("album_seen") == message.media_group_id:
        return  # only the first photo of an album is used; ignore the rest silently
    if await state.get_state() == FormStates.confirming.state:
        await message.answer(texts.FORM_CHOOSE_FROM_BUTTONS)
        return
    fld = _current_field(data)
    if fld is None:
        await state.clear()
        return
    if fld.kind != "photo":
        await message.answer(texts.FORM_NEED_TEXT)
        return
    file_id = message.photo[-1].file_id  # type: ignore[index]  # largest size
    if fld.check:
        err = fld.check(file_id, data["values"])
        if err:
            await _ask(message, state, session, user, error=err)
            return
    if message.media_group_id:
        await state.update_data(album_seen=message.media_group_id)
    await _store_and_advance(message, state, session, user, fld.key, file_id, None)


@router.message(FormStates.filling, F.document)
async def on_document(message: Message, state: FSMContext) -> None:
    fld = _current_field(await state.get_data())
    if fld is not None and fld.kind == "photo":
        await message.answer(texts.FORM_PHOTO_AS_FILE)
    else:
        await message.answer(texts.FORM_NEED_TEXT)


@router.message(FormStates.filling, ~F.text.startswith("/"))
@router.message(FormStates.confirming, ~F.text.startswith("/"))
async def on_non_text(message: Message) -> None:
    await message.answer(texts.FORM_NEED_TEXT if message.text is None else texts.FORM_CHOOSE_FROM_BUTTONS)
