from datetime import date
from decimal import Decimal

from app.services.week_metrics import DayMetrics, build_week_metrics, monday_of

MONDAY = date(2026, 8, 17)
SUNDAY = date(2026, 8, 23)


def day(
    offset: int,
    *,
    food: str = "0",
    exercise: str = "0",
    balance: str | None = None,
    sleep: str | None = None,
    alcohol: str = "0",
    has_food: bool = False,
    has_exercise: bool = False,
) -> DayMetrics:
    return DayMetrics(
        day=date.fromordinal(MONDAY.toordinal() + offset),
        food_kcal=Decimal(food),
        exercise_kcal=Decimal(exercise),
        balance_kcal=None if balance is None else Decimal(balance),
        sleep_hours=None if sleep is None else Decimal(sleep),
        alcohol_g=Decimal(alcohol),
        has_food=has_food,
        has_exercise=has_exercise,
    )


def test_monday_of_holds_a_monday_still() -> None:
    assert monday_of(MONDAY) == MONDAY


def test_monday_of_pulls_sunday_back_six_days() -> None:
    assert monday_of(SUNDAY) == MONDAY


def test_averages_run_over_the_days_that_carry_the_thing_averaged() -> None:
    days = [
        day(0, food="2000", has_food=True),
        day(1, food="2400", has_food=True),
        *[day(offset) for offset in range(2, 7)],
    ]

    metrics = build_week_metrics(MONDAY, days, today=date(2026, 8, 24))

    # Two days eaten, not seven: dividing by seven would report an intake of
    # 629 kcal a day for someone who ate over two thousand on both.
    assert metrics.days_with_food == 2
    assert metrics.average_food_kcal == Decimal("2200.00")
    assert metrics.total_food_kcal == Decimal("4400.00")


def test_a_week_still_running_is_not_complete() -> None:
    days = [day(offset) for offset in range(7)]

    metrics = build_week_metrics(MONDAY, days, today=SUNDAY)

    assert metrics.is_complete is False


def test_a_week_is_complete_only_once_its_last_day_has_passed() -> None:
    days = [day(offset) for offset in range(7)]

    assert build_week_metrics(MONDAY, days, today=date(2026, 8, 24)).is_complete is True


def test_the_balance_average_ignores_days_with_no_food_recorded() -> None:
    days = [
        day(0, food="2000", balance="-300", has_food=True),
        # Nothing eaten and nothing recorded: counting this as a 2600 deficit
        # would make an unrecorded day look like a starved one.
        day(1, balance="-2600"),
        *[day(offset) for offset in range(2, 7)],
    ]

    metrics = build_week_metrics(MONDAY, days, today=date(2026, 8, 24))

    assert metrics.average_balance_kcal == Decimal("-300.00")


def test_sleep_averages_only_the_nights_recorded() -> None:
    days = [
        day(0, sleep="7.5"),
        day(1, sleep="6.5"),
        *[day(offset) for offset in range(2, 7)],
    ]

    metrics = build_week_metrics(MONDAY, days, today=date(2026, 8, 24))

    assert metrics.days_with_sleep == 2
    assert metrics.average_sleep_hours == Decimal("7.00")


def test_the_figures_say_what_the_scale_should_have_done() -> None:
    days = [day(offset, food="1800", balance="-1100", has_food=True) for offset in range(7)]

    metrics = build_week_metrics(MONDAY, days, today=date(2026, 8, 24))

    # 1100 kcal a day short over seven days is 7700 kcal, which is the rule of
    # thumb for one kilogram.
    assert metrics.expected_weight_change_kg == Decimal("-1.0")


def test_a_scale_that_did_not_move_disagrees_with_a_week_of_deficit() -> None:
    days = [day(offset, food="1800", balance="-1100", has_food=True) for offset in range(7)]

    metrics = build_week_metrics(
        MONDAY, days, today=date(2026, 8, 24), weight_change_kg=Decimal("0.0")
    )

    assert metrics.figures_disagree_with_scale is True


def test_a_scale_that_followed_the_figures_does_not_disagree() -> None:
    days = [day(offset, food="1800", balance="-1100", has_food=True) for offset in range(7)]

    metrics = build_week_metrics(
        MONDAY, days, today=date(2026, 8, 24), weight_change_kg=Decimal("-0.8")
    )

    assert metrics.figures_disagree_with_scale is False


def test_without_a_weighing_there_is_nothing_to_disagree_with() -> None:
    days = [day(offset, food="1800", balance="-1100", has_food=True) for offset in range(7)]

    metrics = build_week_metrics(MONDAY, days, today=date(2026, 8, 24))

    assert metrics.figures_disagree_with_scale is False


def test_the_implied_change_covers_only_the_days_recorded() -> None:
    days = [
        day(0, food="1800", balance="-1100", has_food=True),
        day(1, food="1800", balance="-1100", has_food=True),
        *[day(offset) for offset in range(2, 7)],
    ]

    metrics = build_week_metrics(MONDAY, days, today=date(2026, 8, 24))

    # Two days of deficit, not seven: 2200 kcal is under a third of a kilo.
    assert metrics.expected_weight_change_kg == Decimal("-0.3")


def test_alcohol_is_totalled_and_its_days_counted() -> None:
    days = [
        day(0, food="2000", has_food=True, alcohol="26"),
        day(1, food="2000", has_food=True),
        day(2, food="2000", has_food=True, alcohol="13"),
        *[day(offset) for offset in range(3, 7)],
    ]

    metrics = build_week_metrics(MONDAY, days, today=date(2026, 8, 24))

    assert metrics.total_alcohol_g == Decimal("39.00")
    assert metrics.days_with_alcohol == 2
