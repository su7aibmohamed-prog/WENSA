"""Domain enumerations (stored as strings for migration-friendly schemas)."""

from enum import StrEnum


class Role(StrEnum):
    SUPER_ADMIN = "super_admin"
    ADMIN = "admin"
    MODERATOR = "moderator"


ROLE_RANK = {Role.MODERATOR: 1, Role.ADMIN: 2, Role.SUPER_ADMIN: 3}


class Permission(StrEnum):
    VIEW_STATS = "view_stats"
    MODERATE = "moderate"            # confessions, ads, reports
    MANAGE_USERS = "manage_users"    # ban/unban
    MANAGE_POINTS = "manage_points"
    MANAGE_CONTENT = "manage_content"  # opportunities, lounge, culture, directory...
    MANAGE_QUIZZES = "manage_quizzes"
    BROADCAST = "broadcast"
    VIEW_LOGS = "view_logs"
    CONFIGURE_CHANNELS = "configure_channels"
    MANAGE_ADMINS = "manage_admins"
    REVEAL_IDENTITY = "reveal_identity"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.MODERATOR: frozenset({Permission.VIEW_STATS, Permission.MODERATE}),
    Role.ADMIN: frozenset(
        {
            Permission.VIEW_STATS,
            Permission.MODERATE,
            Permission.MANAGE_USERS,
            Permission.MANAGE_POINTS,
            Permission.MANAGE_CONTENT,
            Permission.MANAGE_QUIZZES,
            Permission.BROADCAST,
            Permission.VIEW_LOGS,
        }
    ),
    Role.SUPER_ADMIN: frozenset(Permission),
}


class ConfessionKind(StrEnum):
    CONFESSION = "confession"
    STORY = "story"
    QUESTION = "question"
    MESSAGE = "message"


class ContentStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REMOVED = "removed"
    EXPIRED = "expired"


class ModerationItemType(StrEnum):
    CONFESSION = "confession"
    ADVERTISEMENT = "advertisement"


class ReportTarget(StrEnum):
    CONFESSION = "confession"
    ADVERTISEMENT = "advertisement"


class ReportStatus(StrEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class PointsReason(StrEnum):
    DAILY_PARTICIPATION = "daily_participation"
    STREAK_BONUS = "streak_bonus"
    QUIZ_CORRECT = "quiz_correct"
    CONTRIBUTION_APPROVED = "contribution_approved"
    REFERRAL = "referral"
    COMPETITION_PARTICIPATION = "competition_participation"
    COMPETITION_WIN = "competition_win"
    ADMIN_ADJUSTMENT = "admin_adjustment"


class ReferralStatus(StrEnum):
    PENDING = "pending"
    REWARDED = "rewarded"
    REJECTED = "rejected"


class QuizCategory(StrEnum):
    DAILY = "daily"
    GENERAL = "general"
    CULTURE = "culture"
    COMPETITION = "competition"


class CompetitionStatus(StrEnum):
    UPCOMING = "upcoming"
    ACTIVE = "active"
    ENDED = "ended"


class AdCategory(StrEnum):
    ELECTRONICS = "electronics"
    SERVICES = "services"
    HOUSING = "housing"
    USED = "used"
    OTHER = "other"


class ContactMethod(StrEnum):
    USERNAME = "username"
    RELAY = "relay"


class OpportunityCategory(StrEnum):
    JOB = "job"
    SCHOLARSHIP = "scholarship"
    COURSE = "course"
    REMOTE = "remote"
    TRAINING = "training"
    VOLUNTEER = "volunteer"


class LoungeKind(StrEnum):
    JOKE = "joke"
    EXPRESSION = "expression"
    QUESTION = "question"
    DISCUSSION = "discussion"


class CultureKind(StrEnum):
    ARTIST = "artist"
    MUSIC = "music"
    POETRY = "poetry"
    QUOTE = "quote"
    FACT = "fact"


class DirectoryKind(StrEnum):
    SERVICE = "service"
    INITIATIVE = "initiative"
    ORGANIZATION = "organization"
    BUSINESS = "business"


class ChannelKey(StrEnum):
    MAIN = "main"
    CONFESSIONS = "confessions"
    OPPORTUNITIES = "opportunities"
    ENTERTAINMENT = "entertainment"
