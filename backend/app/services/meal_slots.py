from datetime import time

from app.models.enums import MealType

# Spanish hours: breakfast until half past eleven, lunch until half past three,
# an afternoon snack and dinner from half past seven. Eating in the small hours
# is nobody's dinner, so until five it counts as a snack.
_SLOTS: tuple[tuple[time, MealType], ...] = (
    (time(5, 0), MealType.BREAKFAST),
    (time(11, 30), MealType.LUNCH),
    (time(15, 30), MealType.SNACK),
    (time(19, 30), MealType.DINNER),
)


def meal_type_at(local_time: time) -> MealType:
    """The meal a time of day stands for, read on the person's own clock."""
    chosen = MealType.SNACK  # from midnight until five
    for start, meal_type in _SLOTS:
        if local_time >= start:
            chosen = meal_type
    return chosen
