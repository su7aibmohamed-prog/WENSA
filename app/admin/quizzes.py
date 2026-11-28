"""Admin: quiz questions, question-of-the-day scheduling/publishing, competitions."""

from datetime import date
from typing import Any

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.common import back_admin
from app.bot.callbacks import AdmCB
from app.bot.filters.roles import HasPermission, IsStaff
from app.bot.forms import Field, FormContext, FormError, FormSpec, register, start_form
from app.bot.keyboards.channel import open_bot_markup
from app.bot.keyboards.common import btn
from app.bot.ui import show
from app.core import texts
from app.core.enums import ChannelKey, CompetitionStatus, Permission, QuizCategory
from app.models import Competition, Question, Quiz, User
from app.services import quizzes
from app.services.audit import log_action
from app.services.publisher import Publisher, PublishError
from app.services.quizzes import QuizError
from app.utils.text import esc, truncate
from app.utils.timeutil import fmt_date, now_utc, today_local

router = Router(name="admin_quizzes")
router.message.filter(IsStaff())
router.callback_query.filter(IsStaff())

QUIZ = AdmCB(s="quiz")
COMP = AdmCB(s="comp")


async def _comp_choices(session: AsyncSession, _u: User, _v: dict[str, Any]) -> list[tuple[str, str]]:
    comps = await quizzes.list_competitions(session, [CompetitionStatus.ACTIVE, CompetitionStatus.UPCOMING])
    return [(str(c.id), c.title) for c in comps]


def _correct_check(v: Any, values: dict[str, Any]) -> str | None:
    n = len(values.get("options") or [])
    return None if 1 <= v <= n else f"اكتب رقم بين 1 و {n}."


def _not_past(v: Any, _: dict[str, Any]) -> str | None:
    return "التاريخ ما بيكون في الماضي." if v and date.fromisoformat(v) < today_local() else None


async def _question_submit(ctx: FormContext, v: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    try:
        q = await quizzes.create_question(
            ctx.session, ctx.user.telegram_id,
            category=QuizCategory(v["category"]),
            text=v["text"],
            options=v["options"],
            correct_index=int(v["correct"]) - 1,
            points_value=v.get("points"),
            explanation=v.get("explanation"),
            scheduled_for=date.fromisoformat(v["scheduled_for"]) if v.get("scheduled_for") else None,
            competition_id=int(v["competition"]) if v.get("competition") else None,
        )
    except QuizError as e:
        raise FormError(e.message) from e
    when = f"\n📅 مجدول ليوم {q.scheduled_for}" if q.scheduled_for else ""
    return f"✅ السؤال #{q.id} اتضاف.{when}", back_admin([[btn("➕ سؤال تاني", AdmCB(s="quiz", a="add"))]], back=QUIZ)


register(
    FormSpec(
        name="question_add",
        title="سؤال جديد",
        fields=[
            Field("category", "النوع", "نوع السؤال:", kind="choice",
                  choices=[(c.value, texts.QUIZ_CATEGORY_LABELS[c]) for c in QuizCategory]),
            Field("competition", "المسابقة", "ياتو مسابقة؟", kind="choice", choices=_comp_choices,
                  when=lambda v: v.get("category") == QuizCategory.COMPETITION),
            Field("text", "السؤال", "اكتب نص السؤال:", min_len=5, max_len=500),
            Field("options", "الاختيارات", "الاختيارات، <b>كل اختيار في سطر</b> (2-6):", kind="lines", max_len=60,
                  check=lambda v, _: None if 2 <= len(v) <= 6 else "لازم من 2 لـ 6 اختيارات."),
            Field("correct", "رقم الإجابة الصاح", "رقم الإجابة الصاح (1 = أول اختيار):", kind="int", min_value=1, max_value=6,
                  check=_correct_check),
            Field("points", "النقاط", "كم نقطة للإجابة الصاح؟ (تخطي = 10)", kind="int", required=False, min_value=1, max_value=100),
            Field("explanation", "الشرح", "شرح قصير بيظهر بعد الإجابة (أو تخطي):", required=False, max_len=500),
            Field("scheduled_for", "التاريخ", "ياتو يوم يكون سؤال اليوم؟ (YYYY-MM-DD) — تخطي = النهارده", kind="date",
                  required=False, check=_not_past, when=lambda v: v.get("category") == QuizCategory.DAILY),
        ],
        on_submit=_question_submit,
        permission=Permission.MANAGE_QUIZZES,
        cancel_markup=lambda: back_admin(back=QUIZ),
    )
)


@router.callback_query(AdmCB.filter((F.s == "quiz") & (F.a == "")), HasPermission(Permission.MANAGE_QUIZZES))
async def quiz_home(cb: CallbackQuery, session: AsyncSession) -> None:
    scheduled = await quizzes.scheduled_questions(session)
    lines = ["❓ <b>الأسئلة</b>", "", "📅 <b>الأسئلة المجدولة:</b>"]
    lines += [f"{q.scheduled_for} · #{q.id} {esc(truncate(q.text, 50))}{' ✅' if q.published_at else ''}" for q in scheduled] or ["—"]
    rows = [
        [btn("➕ سؤال جديد", AdmCB(s="quiz", a="add"))],
        [btn("📢 انشر سؤال اليوم في القناة", AdmCB(s="quiz", a="pubq"))],
        [btn("📋 آخر الأسئلة", AdmCB(s="quiz", a="list"))],
    ]
    await show(cb, "\n".join(lines), back_admin(rows))


@router.callback_query(AdmCB.filter((F.s == "quiz") & (F.a == "add")), HasPermission(Permission.MANAGE_QUIZZES))
async def quiz_add(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User) -> None:
    await start_form(cb, state, session, user, "question_add")


@router.callback_query(AdmCB.filter((F.s == "quiz") & (F.a == "list")), HasPermission(Permission.MANAGE_QUIZZES))
async def quiz_list(cb: CallbackQuery, session: AsyncSession) -> None:
    rows_q = list(
        await session.execute(
            select(Question, Quiz.category).join(Quiz, Quiz.id == Question.quiz_id)
            .where(Question.is_active.is_(True)).order_by(Question.id.desc()).limit(10)
        )
    )
    if not rows_q:
        await show(cb, f"📋 <b>آخر الأسئلة</b>\n\n{texts.NOTHING_HERE}", back_admin(back=QUIZ))
        return
    lines = ["📋 <b>آخر الأسئلة</b>", ""]
    rows = []
    for q, cat in rows_q:
        lines.append(f"#{q.id} [{texts.QUIZ_CATEGORY_LABELS[QuizCategory(cat)]}] {esc(truncate(q.text, 60))}")
        rows.append([btn(f"🗑 عطّل #{q.id}", AdmCB(s="quiz", a="off", id=q.id))])
    await show(cb, "\n".join(lines), back_admin(rows, back=QUIZ))


@router.callback_query(AdmCB.filter((F.s == "quiz") & (F.a == "off")), HasPermission(Permission.MANAGE_QUIZZES))
async def quiz_off(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, user: User) -> None:
    q = await session.get(Question, callback_data.id)
    if q is None or not q.is_active:
        await cb.answer(texts.EXPIRED_BUTTON, show_alert=True)
        return
    q.is_active = False
    await log_action(session, user.telegram_id, "question.disable", "question", q.id)
    await cb.answer("✅ اتعطّل", show_alert=False)
    await quiz_list(cb, session)


async def publish_qotd(bot: Bot, session: AsyncSession, question: Question) -> None:
    me = await bot.me()
    opts = "\n".join(f"{i + 1}. {esc(o)}" for i, o in enumerate(question.options))
    text = f"❓ <b>سؤال اليوم</b>\n\n{esc(question.text)}\n\n{opts}\n\n⭐ جاوب في البوت واكسب {question.points} نقطة!"
    published = await Publisher(bot, session).publish(
        ChannelKey.ENTERTAINMENT, text, open_bot_markup(me.username or "", "qotd", "✍️ جاوب هسي")
    )
    question.published_at = now_utc()
    question.channel_message_id = published.message_id


@router.callback_query(AdmCB.filter((F.s == "quiz") & (F.a == "pubq")), HasPermission(Permission.MANAGE_QUIZZES))
async def quiz_publish(cb: CallbackQuery, session: AsyncSession, bot: Bot, user: User) -> None:
    q = await quizzes.get_qotd(session)
    if q is None or q.scheduled_for != today_local():
        await cb.answer("ما في سؤال مجدول للنهارده. ضيف سؤال من نوع «سؤال اليوم».", show_alert=True)
        return
    try:
        await publish_qotd(bot, session, q)
    except PublishError as e:
        await cb.answer(f"⚠️ {e.message}", show_alert=True)
        return
    await log_action(session, user.telegram_id, "qotd.publish", "question", q.id)
    await cb.answer("📢 سؤال اليوم اتنشر ✅", show_alert=True)


# ---------------- Competitions ----------------

async def _comp_submit(ctx: FormContext, v: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup | None]:
    try:
        comp = await quizzes.create_competition(
            ctx.session, ctx.user.telegram_id, v["title"], v.get("description") or "",
            date.fromisoformat(v["starts"]), date.fromisoformat(v["ends"]),
        )
    except QuizError as e:
        raise FormError(e.message) from e
    return (
        f"✅ المسابقة «{esc(comp.title)}» اتعملت ({texts.COMP_STATUS_LABELS[CompetitionStatus(comp.status)]}).\n"
        "هسي ضيف ليها أسئلة من ❓ الأسئلة ← نوع «مسابقة».",
        back_admin([[btn("➕ سؤال للمسابقة", AdmCB(s="quiz", a="add"))]], back=COMP),
    )


register(
    FormSpec(
        name="competition_add",
        title="مسابقة جديدة",
        fields=[
            Field("title", "العنوان", "اسم المسابقة:", min_len=3, max_len=120),
            Field("description", "الوصف", "وصف وجوايز المسابقة (أو تخطي):", required=False, max_len=1000),
            Field("starts", "البداية", "تاريخ البداية (YYYY-MM-DD):", kind="date", check=_not_past),
            Field("ends", "النهاية", "تاريخ النهاية (YYYY-MM-DD):", kind="date",
                  check=lambda v, vals: "النهاية لازم تكون بعد البداية." if v < vals.get("starts", v) else None),
        ],
        on_submit=_comp_submit,
        permission=Permission.MANAGE_QUIZZES,
        cancel_markup=lambda: back_admin(back=COMP),
    )
)


@router.callback_query(AdmCB.filter((F.s == "comp") & (F.a == "")), HasPermission(Permission.MANAGE_QUIZZES))
async def comp_home(cb: CallbackQuery, session: AsyncSession) -> None:
    items = await quizzes.list_competitions(session, list(CompetitionStatus))
    lines = ["🏁 <b>المسابقات</b>", ""]
    rows = []
    for c in items:
        status = texts.COMP_STATUS_LABELS[CompetitionStatus(c.status)]
        lines.append(f"#{c.id} {esc(c.title)} · {status} · {fmt_date(c.starts_at)} ← {fmt_date(c.ends_at)}")
        if c.status != CompetitionStatus.ENDED:
            rows.append([btn(f"🏁 أنهي #{c.id} وأعلن الفائز", AdmCB(s="comp", a="end", id=c.id))])
    if not items:
        lines.append(texts.NOTHING_HERE)
    rows.append([btn("➕ مسابقة جديدة", AdmCB(s="comp", a="add"))])
    await show(cb, "\n".join(lines), back_admin(rows))


@router.callback_query(AdmCB.filter((F.s == "comp") & (F.a == "add")), HasPermission(Permission.MANAGE_QUIZZES))
async def comp_add(cb: CallbackQuery, state: FSMContext, session: AsyncSession, user: User) -> None:
    await start_form(cb, state, session, user, "competition_add")


@router.callback_query(AdmCB.filter((F.s == "comp") & (F.a == "end")), HasPermission(Permission.MANAGE_QUIZZES))
async def comp_end_confirm(cb: CallbackQuery, callback_data: AdmCB) -> None:
    rows = [[btn("🏁 أيوة أنهيها", AdmCB(s="comp", a="end2", id=callback_data.id))]]
    await show(cb, f"متأكد من إنهاء المسابقة #{callback_data.id}؟", back_admin(rows, back=COMP))


@router.callback_query(AdmCB.filter((F.s == "comp") & (F.a == "end2")), HasPermission(Permission.MANAGE_QUIZZES))
async def comp_end(cb: CallbackQuery, callback_data: AdmCB, session: AsyncSession, user: User, bot: Bot) -> None:
    try:
        comp, winner = await quizzes.end_competition(session, user.telegram_id, callback_data.id)
    except QuizError as e:
        await cb.answer(e.message, show_alert=True)
        return
    await session.commit()
    from app.services.scheduler import announce_competition_end

    await announce_competition_end(bot, session, comp, winner)
    await session.commit()
    winner_txt = esc(winner.display_name) if winner else "بدون فائز"
    await show(cb, f"🏁 المسابقة «{esc(comp.title)}» انتهت.\n🏆 الفائز: {winner_txt}", back_admin(back=COMP))


__all__ = ["router", "publish_qotd", "Competition"]
