from datetime import time

from app.models.enums import MealType

# Spanish hours: breakfast early, a mid-morning bite, lunch well after one,
# an afternoon snack and dinner from eight. Night-time eating past two in the
# morning is not anybody's dinner, so it counts as a snack.
_SLOTS: tuple[tuple[time, MealType], ...] = (
    (time(2, 0), MealType.SNACK),
    (time(5, 0), MealType.BREAKFAST),
    (time(11, 0), MealType.SNACK),
    (time(13, 0), MealType.LUNCH),
    (time(17, 0), MealType.SNACK),
    (time(20, 0), MealType.DINNER),
)


def meal_type_at(local_time: time) -> MealType:
    """The meal a time of day stands for, read on the person's own clock."""
    chosen = MealType.DINNER  # from midnight until two, still last night's dinner
    for start, meal_type in _SLOTS:
        if local_time >= start:
            chosen = meal_type
    return chosen
