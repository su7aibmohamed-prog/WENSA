from aiogram.types import InlineKeyboardMarkup

from app.bot.callbacks import AdmCB
from app.bot.keyboards.common import Row, btn, markup
from app.core.enums import Permission, Role
from app.services.admins import role_has

ADMIN_HOME = AdmCB(s="home")

# (section, label, permission)
SECTIONS: list[tuple[AdmCB, str, Permission]] = [
    (AdmCB(s="stats"), "📊 الإحصائيات", Permission.VIEW_STATS),
    (AdmCB(s="mod"), "🗂 المراجعة", Permission.MODERATE),
    (AdmCB(s="rep"), "🚩 البلاغات", Permission.MODERATE),
    (AdmCB(s="users"), "👤 المستخدمين", Permission.MANAGE_USERS),
    (AdmCB(s="quiz"), "❓ الأسئلة", Permission.MANAGE_QUIZZES),
    (AdmCB(s="comp"), "🏁 المسابقات", Permission.MANAGE_QUIZZES),
    (AdmCB(s="cat", x="opportunity"), "💼 الفرص", Permission.MANAGE_CONTENT),
    (AdmCB(s="cat", x="lounge"), "☕ الونسة", Permission.MANAGE_CONTENT),
    (AdmCB(s="cat", x="poll"), "📊 التصويت", Permission.MANAGE_CONTENT),
    (AdmCB(s="cat", x="culture"), "🎵 الفن والثقافة", Permission.MANAGE_CONTENT),
    (AdmCB(s="cat", x="directory"), "📍 الدليل", Permission.MANAGE_CONTENT),
    (AdmCB(s="cat", x="community"), "👥 المجتمعات", Permission.MANAGE_CONTENT),
    (AdmCB(s="cat", x="event"), "📅 الفعاليات", Permission.MANAGE_CONTENT),
    (AdmCB(s="bc"), "📢 إذاعة", Permission.BROADCAST),
    (AdmCB(s="logs"), "📜 سجل الإدارة", Permission.VIEW_LOGS),
    (AdmCB(s="words"), "🚫 الكلمات الممنوعة", Permission.CONFIGURE_CHANNELS),
    (AdmCB(s="chan"), "⚙️ القنوات", Permission.CONFIGURE_CHANNELS),
    (AdmCB(s="admins"), "👑 المشرفين", Permission.MANAGE_ADMINS),
]


def admin_menu(role: Role | None) -> InlineKeyboardMarkup:
    buttons = [btn(label, cb) for cb, label, perm in SECTIONS if role_has(role, perm)]
    rows: list[Row] = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    return markup(rows)


def back_admin(rows: list[Row] | None = None, back: AdmCB = ADMIN_HOME) -> InlineKeyboardMarkup:
    return markup(rows or [], back=back)
