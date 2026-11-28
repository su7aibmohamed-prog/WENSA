"""Optional starter content (`python -m scripts.seed --demo`). Directory/community/event/opportunity
entries are explicitly marked «تجريبي» so they are never mistaken for real organisations."""

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums import QuizCategory
from app.models import Interest, LoungePost
from app.services import catalog, quizzes
from app.utils.timeutil import today_local

LOUNGE = [
    ("joke", "سألوا زول: بتحب الشغل؟ قال: بحبه شديد… لدرجة إني ما بقدر أشوفه بيتعب براهو 😂"),
    ("joke", "أمي لما تقول «تعال دقيقة» — دي ما دقيقة، دي خطة خمسية كاملة 😅"),
    ("expression", "«حبوبة»: يعني الجدة ❤️ — «مشيت لحبوبتي وكرمتني بالشاي باللبن»."),
    ("expression", "«شُفّع»: يعني الأطفال — «الشفع ديل ما خلونا ننوم»."),
    ("expression", "«عديل»: يعني مستقيم أو تمام — «الموضوع ماشي عديل»."),
    ("question", "شنو أكلتك السودانية المفضلة: الكسرة بالملاح ولا العصيدة؟ 🍲"),
    ("discussion", "لو رجعت السودان بكرة، أول مكان بتمشي ليهو وين؟ 🇸🇩"),
]

CULTURE = [
    ("artist", "محمد وردي", "فنان أفريقيا الأول (1932–2012)، من مواليد صواردة في شمال السودان، ومن أعظم أصوات الأغنية السودانية.",
     "https://ar.wikipedia.org/wiki/%D9%85%D8%AD%D9%85%D8%AF_%D9%88%D8%B1%D8%AF%D9%8A"),
    ("quote", "الطيب صالح", "روائي سوداني (1929–2009)، صاحب رواية «موسم الهجرة إلى الشمال» من أشهر الروايات العربية.", None),
    ("fact", "أهرامات مروي", "السودان فيهو أهرامات أكتر من مصر! أهرامات مروي في ولاية نهر النيل من مواقع التراث العالمي.", None),
    ("fact", "المقرن", "النيل الأبيض والنيل الأزرق بيلتقوا في الخرطوم في منطقة اسمها المقرن.", None),
]

QUESTIONS = [
    (QuizCategory.CULTURE, "في ياتو مدينة بيلتقي النيل الأبيض والنيل الأزرق؟", ["الخرطوم", "ود مدني", "عطبرة", "كوستي"], 0),
    (QuizCategory.CULTURE, "منو كاتب رواية «موسم الهجرة إلى الشمال»؟", ["الطيب صالح", "نجيب محفوظ", "محمد وردي"], 0),
    (QuizCategory.CULTURE, "السودان نال استقلاله في سنة كم؟", ["1952", "1956", "1960"], 1),
    (QuizCategory.GENERAL, "كم عدد قارات العالم؟", ["5", "6", "7"], 2),
    (QuizCategory.GENERAL, "شنو أكبر كوكب في المجموعة الشمسية؟", ["المريخ", "المشتري", "زحل"], 1),
]


async def seed_demo(session: AsyncSession, actor_id: int = 0) -> None:
    if await session.scalar(select(func.count(LoungePost.id))):
        return  # already seeded
    for kind, content in LOUNGE:
        await catalog.create(session, actor_id, "lounge", {"kind": kind, "content": content})
    await catalog.create(session, actor_id, "poll", {"question": "أحلى مشروب سوداني؟ ☕",
                                                     "options": ["شاي باللبن", "جبنة", "عرديب", "كركدي"]})
    for kind, title, content, link in CULTURE:
        await catalog.create(session, actor_id, "culture", {"kind": kind, "title": title, "content": content, "link": link})
    for cat, text, options, correct in QUESTIONS:
        await quizzes.create_question(session, actor_id, category=cat, text=text, options=options, correct_index=correct)
    await quizzes.create_question(
        session, actor_id, category=QuizCategory.DAILY, text="أهرامات مروي موجودة في ياتو ولاية؟",
        options=["نهر النيل", "الجزيرة", "كسلا"], correct_index=0, explanation="مروي القديمة في ولاية نهر النيل.",
    )
    comp = await quizzes.create_competition(session, actor_id, "تحدي الثقافة السودانية (تجريبي)",
                                            "جاوب أسرع وأصح واكسب!", today_local(), today_local() + timedelta(days=7))
    await quizzes.create_question(session, actor_id, category=QuizCategory.COMPETITION, competition_id=comp.id,
                                  text="شنو اسم القهوة السودانية التقليدية؟", options=["الجبنة", "الكابتشينو", "الإسبريسو"],
                                  correct_index=0)
    await catalog.create(session, actor_id, "opportunity", {
        "category": "remote", "title": "مطوّر/ة واجهات أمامية (تجريبي)", "description": "مثال لفرصة عمل عن بُعد. عدّل أو احذف من لوحة الإدارة.",
        "location": "عن بُعد", "deadline": today_local() + timedelta(days=30), "link": "https://example.com/apply"})
    await catalog.create(session, actor_id, "directory", {
        "kind": "initiative", "name": "مبادرة تعليم الأطفال (تجريبي)", "description": "مثال لمبادرة مجتمعية.",
        "country": "مصر", "city": "القاهرة", "contact": None})
    tech = await session.scalar(select(Interest).where(Interest.slug == "tech"))
    await catalog.create(session, actor_id, "community", {
        "name": "مبرمجين سودانيين (تجريبي)", "description": "مثال لمجتمع اهتمام.", "interest_id": tech.id if tech else None,
        "country": None, "city": None, "invite_link": "https://t.me/example"})
    await catalog.create(session, actor_id, "event", {
        "title": "لمة سودانية (تجريبي)", "description": "مثال لفعالية مجتمعية.", "country": None, "city": None,
        "event_date": today_local() + timedelta(days=10), "link": None})
    await session.flush()
