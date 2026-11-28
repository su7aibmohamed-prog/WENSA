"""Anonymous confessions/stories/questions/messages."""

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import texts
from app.core.constants import CONFESSION_MAX_LEN, CONFESSION_MIN_LEN, CONFESSION_PHOTO_MAX_LEN
from app.core.enums import ConfessionKind, ContentStatus, ModerationItemType
from app.models import Confession, ModerationQueue, User
from app.services import content_filter, settings_store
from app.utils.text import content_hash, esc, normalize
from app.utils.timeutil import now_utc

KIND_EMOJI = {
    ConfessionKind.CONFESSION: "🤫",
    ConfessionKind.STORY: "📖",
    ConfessionKind.QUESTION: "❓",
    ConfessionKind.MESSAGE: "✉️",
}
KIND_TITLE = {
    ConfessionKind.CONFESSION: "اعتراف",
    ConfessionKind.STORY: "قصة",
    ConfessionKind.QUESTION: "سؤال",
    ConfessionKind.MESSAGE: "رسالة مجهولة",
}


class SubmissionError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


async def validate(session: AsyncSession, user: User, content: str, photo_file_id: str | None = None) -> str:
    content = content.strip()
    if photo_file_id and len(content) > CONFESSION_PHOTO_MAX_LEN:
        raise SubmissionError(texts.PHOTO_TEXT_TOO_LONG.format(n=CONFESSION_PHOTO_MAX_LEN))
    if len(content) < CONFESSION_MIN_LEN:
        raise SubmissionError(texts.FORM_TOO_SHORT.format(n=CONFESSION_MIN_LEN))
    if len(content) > CONFESSION_MAX_LEN:
        raise SubmissionError(texts.FORM_TOO_LONG.format(n=CONFESSION_MAX_LEN))
    error = content_filter.check_anonymous(content, await settings_store.get_banned_words(session))
    if error:
        raise SubmissionError(error)
    dup = await session.scalar(
        select(Confession.id).where(
            Confession.user_id == user.id,
            Confession.content_hash == content_hash(content),
            Confession.created_at >= now_utc() - timedelta(days=7),
        )
    )
    if dup:
        raise SubmissionError(texts.FILTER_DUPLICATE)
    return content


async def submit(session: AsyncSession, user: User, kind: ConfessionKind, content: str,
                 photo_file_id: str | None = None) -> Confession:
    if user.is_banned:
        raise SubmissionError(texts.BANNED)
    content = await validate(session, user, content, photo_file_id)
    conf = Confession(
        photo_file_id=photo_file_id,
        user_id=user.id,
        kind=kind.value,
        content=content,
        content_hash=content_hash(content),
        status=ContentStatus.PENDING,
    )
    session.add(conf)
    await session.flush()
    session.add(
        ModerationQueue(
            item_type=ModerationItemType.CONFESSION, item_id=conf.id, submitted_by=user.id, status="pending"
        )
    )
    await session.flush()
    return conf


def render_public(conf: Confession) -> str:
    """Public rendering. Contains NO sender information by construction."""
    kind = ConfessionKind(conf.kind)
    return texts.CONFESS_CHANNEL.format(
        emoji=KIND_EMOJI[kind], kind=KIND_TITLE[kind], id=conf.id, content=esc(conf.content), brand=texts.BRAND
    )


def render_for_moderator(conf: Confession) -> str:
    """Moderators see content and anonymised metadata only — never the sender identity."""
    kind = ConfessionKind(conf.kind)
    return (
        f"🗂 <b>مراجعة {KIND_TITLE[kind]} #{conf.id}</b>\n"
        f"🕒 {conf.created_at:%Y-%m-%d %H:%M} UTC\n🔒 هوية المرسل مخفية"
        f"{chr(10) + texts.PHOTO_ATTACHED if conf.photo_file_id else ''}\n\n{esc(conf.content)}"
    )


async def list_for_user(session: AsyncSession, user: User, limit: int = 10) -> list[Confession]:
    rows = await session.scalars(
        select(Confession).where(Confession.user_id == user.id).order_by(Confession.id.desc()).limit(limit)
    )
    return list(rows)


async def approved_stories(session: AsyncSession, offset: int, limit: int) -> tuple[list[Confession], int]:
    cond = (Confession.kind == ConfessionKind.STORY, Confession.status == ContentStatus.APPROVED)
    total = await session.scalar(select(func.count()).where(*cond)) or 0
    rows = await session.scalars(
        select(Confession).where(*cond).order_by(Confession.published_at.desc()).offset(offset).limit(limit)
    )
    return list(rows), total


def preview(content: str) -> str:
    return esc(normalize(content)[:CONFESSION_MAX_LEN])
