from datetime import time

import pytest

from app.models.enums import MealType
from app.services.meal_slots import meal_type_at


@pytest.mark.parametrize(
    ("clock", "expected"),
    [
        (time(0, 30), MealType.SNACK),
        (time(4, 59), MealType.SNACK),
        (time(5, 0), MealType.BREAKFAST),
        (time(8, 15), MealType.BREAKFAST),
        (time(11, 29), MealType.BREAKFAST),
        (time(11, 30), MealType.LUNCH),
        (time(14, 0), MealType.LUNCH),
        (time(15, 29), MealType.LUNCH),
        # The 16:00 coffee that came out as lunch.
        (time(16, 0), MealType.SNACK),
        (time(19, 29), MealType.SNACK),
        (time(19, 30), MealType.DINNER),
        (time(23, 59), MealType.DINNER),
    ],
)
def test_the_hour_names_the_meal_on_spanish_hours(clock: time, expected: MealType) -> None:
    assert meal_type_at(clock) == expected
