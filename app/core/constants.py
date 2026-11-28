"""Tunable business constants."""

from app.core.enums import PointsReason

POINTS: dict[PointsReason, int] = {
    PointsReason.DAILY_PARTICIPATION: 5,
    PointsReason.QUIZ_CORRECT: 10,  # default; each question may override
    PointsReason.CONTRIBUTION_APPROVED: 15,
    PointsReason.REFERRAL: 20,
    PointsReason.COMPETITION_PARTICIPATION: 3,
    PointsReason.COMPETITION_WIN: 50,
}
STREAK_BONUS_EVERY = 7  # days
STREAK_BONUS_POINTS = 20

# Referral anti-abuse
REFERRAL_DAILY_CAP = 10  # max rewarded referrals per referrer per day

# Rate limits: (max hits, window seconds)
RATE_LIMITS: dict[str, tuple[int, int]] = {
    "global": (25, 10),
    "confession": (3, 3600),
    "advertisement": (3, 86400),
    "report": (10, 86400),
    "contact": (5, 3600),
    "search": (20, 60),
}

# Content limits
CONFESSION_MIN_LEN = 10
CONFESSION_MAX_LEN = 2000
AD_TITLE_MAX = 80
AD_DESC_MAX = 800
# Telegram caption limit is 1024 chars; keep photo posts safely under it.
CAPTION_MAX = 1024
CONFESSION_PHOTO_MAX_LEN = 900
AD_PHOTO_DESC_MAX = 550
REPORTS_TO_FLAG = 3

PAGE_SIZE = 5
LEADERBOARD_SIZE = 10
BROADCAST_RATE_PER_SEC = 20
