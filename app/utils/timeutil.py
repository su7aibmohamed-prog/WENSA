from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.core.config import get_settings


def tz() -> ZoneInfo:
    return get_settings().tz


def now_utc() -> datetime:
    return datetime.now(UTC)


def today_local() -> date:
    return datetime.now(tz()).date()


def local_day_start_utc(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=tz()).astimezone(UTC)


def week_start_utc() -> datetime:
    """Week starts Saturday (common Sudanese work-week convention), local midnight."""
    today = today_local()
    delta = (today.weekday() - 5) % 7  # Monday=0 ... Saturday=5
    return local_day_start_utc(today - timedelta(days=delta))


def month_start_utc() -> datetime:
    today = today_local()
    return local_day_start_utc(today.replace(day=1))


def fmt_date(d: date | datetime | None) -> str:
    if d is None:
        return "—"
    if isinstance(d, datetime):
        d = d.astimezone(tz()).date()
    return d.strftime("%Y-%m-%d")
