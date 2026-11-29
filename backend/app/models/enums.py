from enum import StrEnum


class AuthProvider(StrEnum):
    LOCAL = "local"
    GOOGLE = "google"


class UserRole(StrEnum):
    USER = "user"
    ADMIN = "admin"


class UserStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"


class MealType(StrEnum):
    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"
    SNACK = "snack"


class MealSource(StrEnum):
    PHOTO_AI = "photo_ai"
    MANUAL = "manual"
    IMPORTED = "imported"


class MealStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    NEEDS_REVIEW = "needs_review"
    CONFIRMED = "confirmed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ExerciseIntensity(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"


class ExerciseSource(StrEnum):
    MANUAL = "manual"
    DEVICE = "device"
    IMPORTED = "imported"


class CaloriesKind(StrEnum):
    """What a device's calorie figure for a workout includes."""

    #: Everything burned in those minutes, resting included.
    TOTAL = "total"
    #: Only what the effort added on top of resting.
    ACTIVE = "active"


class FoodSource(StrEnum):
    """Where a food's figures came from, which says how far to trust them."""

    #: Read off the packet.
    LABEL = "label"
    #: Weighed, with the figures of a generic food table.
    WEIGHED = "weighed"
    #: Judged by eye or from a photo.
    ESTIMATED = "estimated"
    #: A share of a kept dish.
    RECIPE = "recipe"


class EventType(StrEnum):
    """Something that happened to the body and is worth keeping next to the day."""

    CALAMBRE = "calambre"
    DESPERTAR_NOCTURNO = "despertar_nocturno"
    DOLOR = "dolor"
    SINTOMA = "sintoma"
    OTRO = "otro"


class SleepQuality(StrEnum):
    POOR = "poor"
    FAIR = "fair"
    GOOD = "good"
    VERY_GOOD = "very_good"


class ScaleMode(StrEnum):
    """How the bioimpedance scale read the body, which changes its fat and muscle.

    The athlete mode assumes more muscle and so reports far less fat; readings
    in different modes are not comparable.
    """

    NORMAL = "normal"
    ATHLETE = "athlete"
