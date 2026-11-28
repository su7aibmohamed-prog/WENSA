"""All user-facing Arabic (Sudanese dialect) strings live here for consistency."""

from app.core.enums import (
    AdCategory,
    CompetitionStatus,
    ConfessionKind,
    ContactMethod,
    ContentStatus,
    CultureKind,
    DirectoryKind,
    LoungeKind,
    OpportunityCategory,
    PointsReason,
    QuizCategory,
    Role,
)

BRAND = "وَنَسَة 🇸🇩"

WELCOME = (
    "أهلاً بيك في وَنَسَة 🇸🇩\n\n"
    "مساحتك السودانية للونسة والتواصل والفرص والترفيه.\n\n"
    "هنا بتلقى مجتمعك، شاركنا وخليك جزء من الحكاية ❤️"
)
WELCOME_NEW_HINT = "\n\n💡 أول حاجة: اختار بلدك من «👤 حسابي» عشان نوريك الحاجات القريبة منك."
MAIN_MENU = "🏠 <b>القائمة الرئيسية</b>\nاختار القسم الداير تمشي ليهو 👇"

HOME = "🏠 الرئيسية"
BACK = "🔙 رجوع"
CANCEL = "❌ إلغاء"
SKIP = "⏭ تخطي"
CONFIRM = "✅ تأكيد"
REDO = "✏️ عدّل من الأول"
NEXT = "التالي ⬅️"
PREV = "➡️ السابق"
MORE = "🔄 تاني"

SECTIONS = {
    "confess": "💬 الفضفضة والاعترافات",
    "lounge": "☕ الونسة السودانية",
    "challenges": "🏆 التحديات والمسابقات",
    "opps": "💼 فرصتك",
    "market": "🛍 السوق السوداني",
    "culture": "🎵 الفن والطرب",
    "community": "👥 مجتمعنا",
    "directory": "📍 دليلك",
    "profile": "👤 حسابي",
    "points": "⭐ نقاطي",
    "share": "📢 شارك البوت مع أصدقائك",
}

BANNED = "🚫 حسابك موقوف من استخدام وَنَسَة.\nلو شايف في غلط، راسل الإدارة."
THROTTLED = "شوية شوية يا زول 😅 استنى ثواني وجرّب تاني."
RATE_LIMITED = "⏳ وصلت الحد المسموح هسي. جرّب بعد شوية."
GENERIC_ERROR = "حصلت مشكلة صغيرة 🙏 جرّب تاني بعد شوية."
UNKNOWN_INPUT = "ما فهمتك 🤔 استخدم الأزرار تحت أو اكتب /start"
NOT_ALLOWED = "⛔ ما عندك صلاحية للحتة دي."
CANCELLED = "تمام، اتلغت ✅"
NOTHING_HERE = "لسه ما في حاجة هنا 🌱 تعال بعدين."
EXPIRED_BUTTON = "الزر ده قديم أو ما شغال، ارجع للقائمة."

# --- Forms ---
FORM_CHOOSE_FROM_BUTTONS = "اختار من الأزرار لو سمحت 👇"
FORM_TOO_SHORT = "النص قصير شديد، أقل حاجة {n} حروف."
FORM_TOO_LONG = "النص طويل شديد، أكتر حاجة {n} حرف."
FORM_NEED_TEXT = "رسل نص بس لو سمحت ✍️"
FORM_BAD_INT = "اكتب رقم صحيح لو سمحت."
FORM_BAD_DATE = "اكتب التاريخ بالشكل ده: 2026-12-31"
FORM_BAD_URL = "الرابط لازم يبدأ بـ https://"
FORM_NEED_PHOTO = "ابعت صورة لو سمحت 📷 أو اضغط «تخطي»."
FORM_PHOTO_AS_FILE = "ابعت الصورة كـ «صورة» مش كملف 📷 — الملفات ممكن تشيل معلومات مخفية زي مكان التصوير."
PHOTO_ATTACHED = "📷 صورة مرفقة"
PHOTO_TEXT_TOO_LONG = "مع الصورة النص لازم ما يزيد عن {n} حرف. اختصر النص أو تخطى الصورة."
CONFESS_PHOTO_PROMPT = (
    "📷 داير تضيف صورة؟ ابعتها هسي (كصورة، مش ملف) أو اضغط «تخطي».\n"
    "⚠️ اتأكد إن الصورة ما فيها وشك أو اسمك أو أي حاجة بتكشف هويتك."
)
AD_PHOTO_PROMPT = "📷 ابعت صورة للمنتج أو الخدمة (اختياري) أو اضغط «تخطي»:"
FORM_PREVIEW = "👀 <b>راجع قبل الإرسال:</b>\n\n{preview}\n\nكدا تمام؟"

# --- Confessions ---
CONFESS_MENU = (
    "💬 <b>الفضفضة والاعترافات</b>\n\n"
    "قول الفي قلبك وما تشيل هم — <b>هويتك ما بتظهر لأي زول</b> 🤐\n"
    "كل مشاركة بتتراجع من الإدارة قبل النشر."
)
CONFESS_KINDS = {
    ConfessionKind.CONFESSION: "🤫 اعتراف",
    ConfessionKind.STORY: "📖 قصة",
    ConfessionKind.QUESTION: "❓ سؤال",
    ConfessionKind.MESSAGE: "✉️ رسالة مجهولة",
}
CONFESS_PROMPT = "✍️ اكتب {kind} هنا في رسالة واحدة.\n(بين {min} و {max} حرف — بدون روابط أو أرقام تلفونات)"
CONFESS_SUBMITTED = "✅ وصلتنا مشاركتك وهسي في المراجعة.\nبنكلمك أول ما تتنشر 🤍"
CONFESS_APPROVED_USER = "🎉 مشاركتك رقم #{id} اتنشرت! وكسبت {points} نقطة ⭐"
CONFESS_REJECTED_USER = "معليش، مشاركتك ما اتنشرت ❌\nالسبب: {reason}"
CONFESS_CHANNEL = "{emoji} <b>{kind} #{id}</b>\n\n{content}\n\n— {brand}"
MY_SUBMISSIONS = "📋 <b>مشاركاتي</b>"

# --- Content filter ---
FILTER_LINKS = "ممنوع الروابط والمعرفات في المشاركات المجهولة عشان خصوصيتك 🔒"
FILTER_PHONE = "ما تكتب أرقام تلفونات عشان خصوصيتك 🔒"
FILTER_BANNED_WORDS = "المشاركة فيها كلام ما مناسب، عدّلها لو سمحت 🙏"
FILTER_DUPLICATE = "رسلت نفس الكلام ده قبل كده 🙂"

# --- Reports ---
REPORT_THANKS = "🚩 وصل بلاغك، شكراً ليك. الإدارة بتراجعه."
REPORT_DUP = "بلّغت عن الحاجة دي قبل كده ✅"
REPORT_BUTTON = "🚩 إبلاغ"

# --- Lounge ---
LOUNGE_MENU = "☕ <b>الونسة السودانية</b>\nونسة، ضحك، وتعابير من حلتنا 😄"
LOUNGE_KINDS = {
    LoungeKind.JOKE: "😂 نكتة",
    LoungeKind.EXPRESSION: "🗣 تعبير سوداني",
    LoungeKind.QUESTION: "🧠 سؤال ثقافي",
    LoungeKind.DISCUSSION: "💭 نقاش اليوم",
}
LOUNGE_POLL = "📊 تصويت اليوم"
LOUNGE_STORIES = "📚 قصص الأعضاء"
LOUNGE_SHARE_STORY = "✍️ شارك قصتك"
POLL_VOTED = "✅ صوتك اتسجل!"
POLL_ALREADY = "صوّت قبل كده ✅"
POLL_CLOSED = "التصويت ده انتهى."

# --- Challenges ---
CHALLENGES_MENU = "🏆 <b>التحديات والمسابقات</b>\nجاوب صاح واكسب نقاط ⭐"
QOTD = "❓ سؤال اليوم"
QUIZ_GENERAL = "🧠 معلومات عامة"
QUIZ_CULTURE = "🇸🇩 ثقافة سودانية"
COMPETITIONS = "🏁 المسابقات"
WEEKLY_BOARD = "📈 ترتيب الأسبوع"
MONTHLY_BOARD = "🗓 ترتيب الشهر"
ALLTIME_BOARD = "👑 الترتيب العام"
COMP_HISTORY = "📜 سجل المسابقات"
ANSWER_CORRECT = "✅ إجابة صاح! +{points} نقطة"
ANSWER_WRONG = "❌ للأسف غلط. الإجابة الصاح: <b>{correct}</b>"
ANSWER_ALREADY = "جاوبت السؤال ده قبل كده ✅"
NO_MORE_QUESTIONS = "خلّصت كل الأسئلة المتاحة 👏 تعال بكرة!"
COMP_NOT_ACTIVE = "المسابقة دي ما شغالة هسي."
QUESTION_UNAVAILABLE = "السؤال ده ما متاح."

# --- Opportunities ---
OPPS_MENU = "💼 <b>فرصتك</b>\nاختار نوع الفرصة 👇"
OPP_KINDS = {
    OpportunityCategory.JOB: "👔 وظائف",
    OpportunityCategory.SCHOLARSHIP: "🎓 منح دراسية",
    OpportunityCategory.COURSE: "📚 كورسات مجانية",
    OpportunityCategory.REMOTE: "💻 شغل عن بُعد",
    OpportunityCategory.TRAINING: "🛠 تدريب",
    OpportunityCategory.VOLUNTEER: "🤝 تطوع",
}

# --- Market ---
MARKET_MENU = "🛍 <b>السوق السوداني</b>\nبيع واشتري مع أهلك بأمان 🤝\nكل الإعلانات بتتراجع قبل النشر."
AD_CATEGORIES = {
    AdCategory.ELECTRONICS: "📱 إلكترونيات",
    AdCategory.SERVICES: "🧰 خدمات",
    AdCategory.HOUSING: "🏠 سكن",
    AdCategory.USED: "♻️ مستعمل",
    AdCategory.OTHER: "📦 حاجات تانية",
}
CONTACT_METHODS = {
    ContactMethod.USERNAME: "👤 اعرض يوزري للمشترين",
    ContactMethod.RELAY: "🔒 تواصل عبر البوت (بدون ما يظهر حسابي)",
}
AD_POST = "➕ أضف إعلان"
MY_ADS = "📋 إعلاناتي"
AD_SUBMITTED = "✅ إعلانك وصل وهسي في المراجعة. بنكلمك أول ما يتنشر."
AD_APPROVED_USER = "🎉 إعلانك «{title}» اتنشر وبيكون شغال لحدي {expires}."
AD_REJECTED_USER = "معليش، إعلانك «{title}» ما اتقبل ❌\nالسبب: {reason}"
AD_NEED_USERNAME = "عشان تعرض يوزرك لازم يكون عندك username في تيليجرام. اختار التواصل عبر البوت بدل كده."
CONTACT_CONSENT = (
    "📩 داير تتواصل مع صاحب الإعلان «{title}»؟\n\n"
    "لما ترسل رسالتك، البائع حيشوف <b>اسمك ورابط حسابك</b> عشان يرد عليك. موافق؟"
)
CONTACT_AGREE = "✅ موافق، أكتب رسالتي"
CONTACT_PROMPT = "✍️ اكتب رسالتك للبائع (أقصى حاجة 500 حرف):"
CONTACT_SENT = "✅ رسالتك وصلت للبائع."
CONTACT_FAILED = "ما قدرنا نوصل للبائع هسي 😕"
CONTACT_TO_SELLER = "📩 <b>رسالة جديدة بخصوص إعلانك «{title}»</b>\nمن: {buyer}\n\n{text}"
AD_NOT_AVAILABLE = "الإعلان ده ما متاح هسي."

# --- Culture ---
CULTURE_MENU = "🎵 <b>الفن والطرب</b>\nمن روائع الفن والأدب السوداني 🎶\n<i>بنشارك روابط من مصادرها الرسمية بس.</i>"
CULTURE_KINDS = {
    CultureKind.ARTIST: "🎤 فنانين",
    CultureKind.MUSIC: "🎶 ترشيحات موسيقى",
    CultureKind.POETRY: "📝 شعر",
    CultureKind.QUOTE: "💬 اقتباسات أدبية",
    CultureKind.FACT: "💡 معلومات ثقافية",
}

# --- Community ---
COMMUNITY_MENU = "👥 <b>مجتمعنا</b>\nلاقي ناس بتشاركك نفس الاهتمامات 💫"
COMMUNITY_SUGGESTED = "✨ مقترحة ليك"
COMMUNITY_ALL = "📂 كل المجتمعات"
COMMUNITY_CITY = "🏙 ناس مدينتي"
COMMUNITY_EVENTS = "📅 الفعاليات"
COMMUNITY_INTERESTS = "🎯 اهتماماتي"

# --- Directory ---
DIRECTORY_MENU = "📍 <b>دليلك</b>\nخدمات ومبادرات ومنظمات وأعمال سودانية حول العالم 🌍"
DIRECTORY_KINDS = {
    DirectoryKind.SERVICE: "🧰 خدمات",
    DirectoryKind.INITIATIVE: "🌱 مبادرات",
    DirectoryKind.ORGANIZATION: "🏛 منظمات",
    DirectoryKind.BUSINESS: "🏪 أعمال",
}
DIRECTORY_SEARCH = "🔎 بحث"
DIRECTORY_SEARCH_PROMPT = "🔎 اكتب الداير تبحث عنه (اسم، مدينة، أو بلد):"

# --- Profile ---
PROFILE = (
    "👤 <b>حسابي</b>\n\n"
    "الاسم: {name}\n"
    "اليوزر: {username}\n"
    "البلد: {country}\n"
    "المدينة: {city}\n"
    "الاهتمامات: {interests}\n"
    "تاريخ الانضمام: {joined}\n\n"
    "⭐ النقاط: <b>{points}</b>\n"
    "🔥 السلسلة: {streak} يوم (أحسن سلسلة: {best})\n"
    "👥 الدعوات الناجحة: {referrals}\n"
    "🏅 الأوسمة: {badges}\n"
    "👀 الظهور في إحصائيات المدينة: {visible}"
)
NOT_SET = "ما محدد"
CHOOSE_COUNTRY = "🌍 إنت في ياتو بلد؟"
CITY_PROMPT = "🏙 اكتب اسم مدينتك (أو اضغط تخطي):"
INTERESTS_PROMPT = "🎯 اختار اهتماماتك (ممكن أكتر من واحد) وبعدين اضغط «تم»:"
SAVED = "✅ اتحفظ!"
DONE = "✅ تم"

COUNTRIES = [
    "السودان", "مصر", "السعودية", "الإمارات", "قطر", "عُمان", "الكويت", "البحرين",
    "ليبيا", "تشاد", "جنوب السودان", "إثيوبيا", "يوغندا", "كينيا", "تركيا",
    "المملكة المتحدة", "أمريكا", "كندا", "ألمانيا", "هولندا", "أستراليا", "أخرى",
]

# --- Points ---
POINTS_MENU = (
    "⭐ <b>نقاطي</b>\n\n"
    "مجموعك: <b>{points}</b> نقطة\n"
    "🔥 السلسلة الحالية: {streak} يوم\n"
    "📈 ترتيبك الأسبوعي: {rank}\n\n"
    "<b>كيف تكسب نقاط؟</b>\n"
    "• مشاركة يومية (جاوب سؤال أو صوّت): +{daily}\n"
    "• إجابة صاح: +{quiz} (أو حسب السؤال)\n"
    "• مشاركة اتقبلت ونُشرت: +{contrib}\n"
    "• صاحبك اتسجل ونشط: +{referral}\n"
    "• كل {streak_every} أيام متتالية: +{streak_bonus}"
)
POINTS_HISTORY = "🧾 سجل النقاط"
POINTS_REASONS = {
    PointsReason.DAILY_PARTICIPATION: "مشاركة يومية",
    PointsReason.STREAK_BONUS: "مكافأة السلسلة",
    PointsReason.QUIZ_CORRECT: "إجابة صاح",
    PointsReason.CONTRIBUTION_APPROVED: "مشاركة منشورة",
    PointsReason.REFERRAL: "دعوة صديق",
    PointsReason.COMPETITION_PARTICIPATION: "مشاركة في مسابقة",
    PointsReason.COMPETITION_WIN: "فوز بمسابقة",
    PointsReason.ADMIN_ADJUSTMENT: "تعديل إداري",
}
BADGES_TITLE = "🏅 أوسمتي"

# --- Share ---
SHARE = (
    "📢 <b>شارك وَنَسَة مع أصحابك</b>\n\n"
    "رابطك الخاص:\n<code>{link}</code>\n\n"
    "لما صاحبك يدخل من رابطك، يختار بلده ويشارك أول مشاركة، بتكسب <b>{points}</b> نقطة ⭐\n\n"
    "👥 دعواتك الناجحة: {count}\n⏳ في الانتظار: {pending}"
)
SHARE_TEXT = "تعال انضم لوَنَسَة 🇸🇩 — مساحة السودانيين للونسة والفرص والترفيه ❤️"
SHARE_BUTTON = "📤 شارك الرابط"
REFERRAL_REWARDED = "🎉 صاحبك انضم لوَنَسَة عن طريقك! كسبت {points} نقطة ⭐"
ACHIEVEMENT_UNLOCKED = "🏅 مبروك! كسبت وسام جديد: {emoji} <b>{name}</b>"

# --- Labels for enums ---
OPP_LABELS = OPP_KINDS
STATUS_LABELS = {
    ContentStatus.PENDING: "⏳ في المراجعة",
    ContentStatus.APPROVED: "✅ منشور",
    ContentStatus.REJECTED: "❌ مرفوض",
    ContentStatus.REMOVED: "🗑 محذوف",
    ContentStatus.EXPIRED: "⌛ منتهي",
}
QUIZ_CATEGORY_LABELS = {
    QuizCategory.DAILY: "سؤال اليوم",
    QuizCategory.GENERAL: "معلومات عامة",
    QuizCategory.CULTURE: "ثقافة سودانية",
    QuizCategory.COMPETITION: "مسابقة",
}
COMP_STATUS_LABELS = {
    CompetitionStatus.UPCOMING: "🔜 قريباً",
    CompetitionStatus.ACTIVE: "🟢 شغالة",
    CompetitionStatus.ENDED: "🏁 انتهت",
}
ROLE_LABELS = {Role.SUPER_ADMIN: "👑 مدير عام", Role.ADMIN: "🛡 مشرف", Role.MODERATOR: "🧹 مراجع"}

REJECT_REASONS = {
    "inappropriate": "محتوى ما مناسب",
    "spam": "سبام أو إعلان",
    "privacy": "فيها معلومات شخصية",
    "duplicate": "مكررة",
    "other": "ما بتوافق سياسة المجتمع",
}

HELP = (
    "ℹ️ <b>مساعدة وَنَسَة</b>\n\n"
    "/start — القائمة الرئيسية\n"
    "/profile — حسابي\n"
    "/points — نقاطي\n"
    "/cancel — إلغاء العملية الحالية\n\n"
    "🔒 خصوصيتك مهمة لينا: المشاركات المجهولة ما بتظهر هويتك لأي زول."
)
