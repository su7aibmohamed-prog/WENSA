"""Test harness.

* Real PostgreSQL (TEST_DATABASE_URL) — schema created by running the Alembic migrations.
* Real Redis (TEST_REDIS_URL, db 15) for rate limiting.
* A mocked Telegram Bot API session: every API call is recorded and answered with a realistic
  object, so real `Update`s flow through the complete aiogram dispatcher + middlewares + handlers.
"""

from __future__ import annotations

import itertools
import os
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

os.environ.setdefault("TEST_DATABASE_URL", "postgresql+asyncpg://wensa:wensa@localhost:5432/wensa_test")
os.environ.update(
    BOT_TOKEN="123456789:TEST_TOKEN_DO_NOT_USE_aaaaaaaaaaaaaaaaaaaa",
    DATABASE_URL=os.environ["TEST_DATABASE_URL"],
    ADMIN_IDS="1000",
    CONFESSIONS_CHANNEL_ID="-1001",
    MAIN_CHANNEL_ID="-1002",
    OPPORTUNITIES_CHANNEL_ID="-1003",
    ENTERTAINMENT_CHANNEL_ID="-1004",
    TIMEZONE="Africa/Khartoum",
    LOG_JSON="false",
    LOG_LEVEL="WARNING",
)

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.dispatcher.event.bases import UNHANDLED
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import TelegramMethod
from aiogram.types import (
    CallbackQuery,
    Chat,
    ChatMemberAdministrator,
    InlineKeyboardMarkup,
    Message,
    PhotoSize,
    Update,
)
from aiogram.types import (
    User as TgUser,
)
from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.factory import create_bot, create_dispatcher
from app.bot.handlers import fallback
from app.database.session import create_engine, create_session_factory
from app.models import Base
from app.services.ratelimit import RateLimiter
from app.services.seed import seed_reference_data

BOT_ID = 999
SUPER_ADMIN = 1000


class MockTelegram(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod[Any]] = []
        self.blocked: set[int] = set()
        self._ids = itertools.count(100)

    async def close(self) -> None:  # pragma: no cover
        pass

    async def stream_content(self, *args: Any, **kwargs: Any):  # type: ignore[override]  # pragma: no cover
        yield b""

    async def make_request(self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None) -> Any:  # noqa: ASYNC109 - aiogram signature
        self.calls.append(method)
        name = type(method).__name__
        if name == "GetMe":
            return TgUser(id=BOT_ID, is_bot=True, first_name="WENSA", username="wensa_bot")
        if name in ("SendMessage", "EditMessageText"):
            chat_id = method.chat_id if method.chat_id is not None else 0
            if isinstance(chat_id, int) and chat_id in self.blocked:
                raise TelegramForbiddenError(method=method, message="Forbidden: bot was blocked by the user")
            cid = chat_id if isinstance(chat_id, int) else -100999
            return Message(
                message_id=method.message_id if name == "EditMessageText" and method.message_id else next(self._ids),
                date=datetime.now(UTC),
                chat=Chat(id=cid, type="private" if cid > 0 else "channel"),
                text=method.text,
                reply_markup=method.reply_markup,
            )
        if name == "SendPhoto":
            chat_id = method.chat_id
            if isinstance(chat_id, int) and chat_id in self.blocked:
                raise TelegramForbiddenError(method=method, message="Forbidden: bot was blocked by the user")
            cid = chat_id if isinstance(chat_id, int) else -100999
            return Message(
                message_id=next(self._ids), date=datetime.now(UTC),
                chat=Chat(id=cid, type="private" if cid > 0 else "channel"),
                photo=[PhotoSize(file_id=str(method.photo), file_unique_id="u", width=800, height=600)],
                caption=method.caption, reply_markup=method.reply_markup,
            )
        if name == "GetChatMember":
            return ChatMemberAdministrator(
                user=TgUser(id=BOT_ID, is_bot=True, first_name="WENSA"),
                can_be_edited=False, is_anonymous=False, can_manage_chat=True, can_delete_messages=True,
                can_manage_video_chats=False, can_restrict_members=False, can_promote_members=False,
                can_change_info=False, can_invite_users=True, can_post_stories=False, can_edit_stories=False,
                can_delete_stories=False, can_send_welcome_messages=False, can_post_messages=True, can_edit_messages=True,
            )
        return True  # AnswerCallbackQuery, DeleteMessage, SetMyCommands, ...

    # -------- helpers --------
    def sent(self, chat_id: int | None = None, kinds: tuple[str, ...] = ("SendMessage", "EditMessageText", "SendPhoto")) -> list[Any]:
        return [c for c in self.calls if type(c).__name__ in kinds and (chat_id is None or c.chat_id == chat_id)]

    def photos(self, chat_id: int | None = None) -> list[Any]:
        return self.sent(chat_id, kinds=("SendPhoto",))

    def answers(self) -> list[Any]:
        return [c for c in self.calls if type(c).__name__ == "AnswerCallbackQuery"]


class Client:
    """Simulates one Telegram user talking to the bot."""

    _update_ids = itertools.count(1)

    def __init__(self, dp: Dispatcher, bot: Bot, tg: MockTelegram, user_id: int, first_name: str = "Test",
                 username: str | None = None) -> None:
        self.dp, self.bot, self.tg = dp, bot, tg
        self.user = TgUser(id=user_id, is_bot=False, first_name=first_name, username=username, language_code="ar")
        self.chat = Chat(id=user_id, type="private")
        self.last_message_id = 1
        self.last_text = ""
        self.last_markup: InlineKeyboardMarkup | None = None
        self.new_calls: list[Any] = []

    async def _feed(self, update: Update) -> Any:
        start = len(self.tg.calls)
        result = await self.dp.feed_update(self.bot, update)
        for call in self.tg.calls[start:]:
            if type(call).__name__ in ("SendMessage", "EditMessageText", "SendPhoto") and call.chat_id == self.user.id:
                self.last_text = call.caption if type(call).__name__ == "SendPhoto" else call.text
                self.last_markup = call.reply_markup if isinstance(call.reply_markup, InlineKeyboardMarkup) else None
                if type(call).__name__ == "SendMessage":
                    self.last_message_id = 10_000 + start
        self.new_calls = self.tg.calls[start:]
        return result

    async def send(self, text: str) -> Any:
        msg = Message(message_id=next(self._update_ids), date=datetime.now(UTC), chat=self.chat, from_user=self.user, text=text)
        return await self._feed(Update(update_id=next(self._update_ids), message=msg))

    async def send_photo(self, file_id: str, media_group_id: str | None = None) -> Any:
        msg = Message(message_id=next(self._update_ids), date=datetime.now(UTC), chat=self.chat, from_user=self.user,
                      photo=[PhotoSize(file_id=file_id + "_small", file_unique_id="s", width=90, height=90),
                             PhotoSize(file_id=file_id, file_unique_id="b", width=1280, height=960)],
                      media_group_id=media_group_id)
        return await self._feed(Update(update_id=next(self._update_ids), message=msg))

    async def send_document(self, file_id: str, mime: str = "image/jpeg") -> Any:
        from aiogram.types import Document

        msg = Message(message_id=next(self._update_ids), date=datetime.now(UTC), chat=self.chat, from_user=self.user,
                      document=Document(file_id=file_id, file_unique_id="d", mime_type=mime, file_name="pic.jpg"))
        return await self._feed(Update(update_id=next(self._update_ids), message=msg))

    async def click(self, data: str, chat: Chat | None = None, on_photo: bool = False) -> Any:
        extra: dict[str, Any] = (
            {"photo": [PhotoSize(file_id="p", file_unique_id="p", width=1, height=1)], "caption": self.last_text or "x"}
            if on_photo else {"text": self.last_text or "x"}
        )
        msg = Message(
            message_id=self.last_message_id, date=datetime.now(UTC), chat=chat or self.chat,
            from_user=TgUser(id=BOT_ID, is_bot=True, first_name="WENSA"), **extra,
        )
        cb = CallbackQuery(id=str(next(self._update_ids)), from_user=self.user, chat_instance="ci", data=data, message=msg)
        return await self._feed(Update(update_id=next(self._update_ids), callback_query=cb))

    def buttons(self) -> list[tuple[str, str | None, str | None]]:
        if not self.last_markup:
            return []
        return [(b.text, b.callback_data, b.url) for row in self.last_markup.inline_keyboard for b in row]

    def data_for(self, label_part: str) -> str:
        for label, data, _ in self.buttons():
            if label_part in label and data:
                return data
        raise AssertionError(f"button containing {label_part!r} not found in {[b[0] for b in self.buttons()]}")

    async def press(self, label_part: str) -> Any:
        return await self.click(self.data_for(label_part))

    def alerts(self) -> list[str]:
        return [c.text for c in self.new_calls if type(c).__name__ == "AnswerCallbackQuery" and c.text]


@pytest.fixture(scope="session")
async def engine():
    eng = create_engine(os.environ["TEST_DATABASE_URL"])
    async with eng.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    # Build the schema with the real Alembic migrations (verifies they run on PostgreSQL).
    import asyncio

    proc = await asyncio.create_subprocess_exec(
        os.path.join(os.path.dirname(sys.executable), "alembic"), "upgrade", "head",
        cwd=os.path.dirname(os.path.dirname(__file__)), env=os.environ.copy(),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    out, _ = await proc.communicate()
    assert proc.returncode == 0, out.decode()
    yield eng
    await eng.dispose()


@pytest.fixture(scope="session")
async def factory(engine) -> async_sessionmaker[AsyncSession]:
    return create_session_factory(engine)


@pytest.fixture(scope="session")
async def redis() -> AsyncIterator[Redis]:
    r = Redis.from_url(os.environ.get("TEST_REDIS_URL", "redis://localhost:6379/15"))
    yield r
    await r.aclose()


@pytest.fixture(autouse=True)
async def clean_db(factory, redis):
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    async with factory() as s:
        await s.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
        await seed_reference_data(s)
        await s.commit()
    await redis.flushdb()
    yield


@pytest.fixture(autouse=True)
def relaxed_global_throttle(monkeypatch):
    """Scenario tests send updates faster than a human; throttling has its own dedicated test."""
    from app.core.constants import RATE_LIMITS

    monkeypatch.setitem(RATE_LIMITS, "global", (100_000, 10))


@pytest.fixture
async def session(factory) -> AsyncIterator[AsyncSession]:
    async with factory() as s:
        yield s
        await s.rollback()


@pytest.fixture
def tg() -> MockTelegram:
    return MockTelegram()


@pytest.fixture
async def bot(tg) -> Bot:
    return create_bot(os.environ["BOT_TOKEN"], session=tg)


@pytest.fixture(scope="session")
async def _dispatcher(factory, redis) -> Dispatcher:
    return create_dispatcher(factory, RateLimiter(redis))


@pytest.fixture
async def dp(_dispatcher) -> Dispatcher:
    fallback.errors_router.sink = []  # type: ignore[attr-defined]
    _dispatcher.storage.storage.clear()  # type: ignore[attr-defined]  # fresh FSM state per test
    return _dispatcher


@pytest.fixture
def errors() -> list[BaseException]:
    return fallback.errors_router.sink  # type: ignore[attr-defined,no-any-return]


@pytest.fixture
def make_client(dp, bot, tg):
    def _make(user_id: int, first_name: str = "Test", username: str | None = None) -> Client:
        return Client(dp, bot, tg, user_id, first_name, username)

    return _make


__all__ = ["UNHANDLED", "SUPER_ADMIN", "Client", "MockTelegram"]
