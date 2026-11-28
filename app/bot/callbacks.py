"""Typed callback data factories. Every inline button in the bot uses one of these."""

from aiogram.filters.callback_data import CallbackData


class Nav(CallbackData, prefix="nav"):
    to: str


class ConfCB(CallbackData, prefix="cf"):
    action: str
    kind: str = ""


class LoungeCB(CallbackData, prefix="lg"):
    action: str
    kind: str = ""
    id: int = 0
    page: int = 0


class PollCB(CallbackData, prefix="pv"):
    poll_id: int
    option: int


class ChCB(CallbackData, prefix="ch"):
    action: str
    id: int = 0


class AnsCB(CallbackData, prefix="ans"):
    q: int
    o: int


class OppCB(CallbackData, prefix="op"):
    action: str
    cat: str = ""
    id: int = 0
    page: int = 0


class MkCB(CallbackData, prefix="mk"):
    action: str
    cat: str = ""
    id: int = 0
    page: int = 0


class CuCB(CallbackData, prefix="cu"):
    action: str
    kind: str = ""
    id: int = 0
    page: int = 0


class CmCB(CallbackData, prefix="cm"):
    action: str
    id: int = 0
    page: int = 0


class DirCB(CallbackData, prefix="dr"):
    action: str
    kind: str = ""
    ci: int = -1  # country index
    ti: int = -1  # city index
    id: int = 0
    page: int = 0


class PrCB(CallbackData, prefix="pr"):
    action: str
    id: int = 0


class PtCB(CallbackData, prefix="pt"):
    action: str


class RepCB(CallbackData, prefix="rep"):
    target: str
    id: int


class FormCB(CallbackData, prefix="fm"):
    action: str
    i: int = 0


class AdmCB(CallbackData, prefix="ad"):
    s: str            # section
    a: str = ""       # action
    id: int = 0
    p: int = 0        # page
    x: str = ""       # extra
