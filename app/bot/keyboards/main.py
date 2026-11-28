from aiogram.types import InlineKeyboardMarkup

from app.bot.callbacks import Nav
from app.bot.keyboards.common import btn
from app.core import texts

_ORDER = ["confess", "lounge", "challenges", "opps", "market", "culture", "community", "directory", "profile", "points"]


def main_menu() -> InlineKeyboardMarkup:
    buttons = [btn(texts.SECTIONS[key], Nav(to=key)) for key in _ORDER]
    rows = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
    rows.append([btn(texts.SECTIONS["share"], Nav(to="share"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)
