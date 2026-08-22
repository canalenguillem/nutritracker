from datetime import date
from decimal import Decimal

import pytest

from app.services.week_metrics import DayMetrics, WeekMetrics, build_week_metrics
from app.services.week_review import WeekReviewError, describe_week, to_review

MONDAY = date(2026, 8, 17)


def week(*days: DayMetrics, today: date = date(2026, 8, 22)) -> WeekMetrics:
    filled = list(days) + [
        DayMetrics(
            day=date.fromordinal(MONDAY.toordinal() + offset),
            food_kcal=Decimal("0"),
            exercise_kcal=Decimal("0"),
            balance_kcal=None,
            sleep_hours=None,
            has_food=False,
            has_exercise=False,
            is_future=date.fromordinal(MONDAY.toordinal() + offset) > today,
        )
        for offset in range(len(days), 7)
    ]
    return build_week_metrics(MONDAY, filled, today=today)


def a_day(offset: int, **overrides: object) -> DayMetrics:
    values: dict[str, object] = {
        "day": date.fromordinal(MONDAY.toordinal() + offset),
        "food_kcal": Decimal("0"),
        "exercise_kcal": Decimal("0"),
        "balance_kcal": None,
        "sleep_hours": None,
        "has_food": False,
        "has_exercise": False,
        "is_future": False,
        "alcohol_g": Decimal("0"),
    }
    values.update(overrides)
    return DayMetrics(**values)  # type: ignore[arg-type]


def test_figures_reach_the_model_rounded_not_weighed() -> None:
    metrics = week(a_day(0, food_kcal=Decimal("620.00"), has_food=True))

    described = describe_week(metrics, "this week")

    # 620.00 handed over comes back as "620.00 kilocalories", which reads as a
    # figure someone put on a scale.
    assert described["average_food_kcal_on_days_recorded"] == 620
    assert described["days"][0]["food_kcal"] == 620


def test_sleep_and_weight_keep_one_decimal() -> None:
    metrics = week(a_day(0, sleep_hours=Decimal("7.53")))

    described = describe_week(metrics, "this week")

    assert described["average_sleep_hours"] == "7.5"


def test_days_still_to_come_are_marked_as_such() -> None:
    # Saturday, so Sunday has not happened: calling it an unrecorded day would
    # blame someone for a day they have not lived yet.
    metrics = week(a_day(0, food_kcal=Decimal("500"), has_food=True))

    described = describe_week(metrics, "this week")

    assert described["days"][6]["still_to_come"] is True
    assert described["days"][0]["still_to_come"] is False
    assert described["days_still_to_come"] == 1


def test_a_review_that_says_nothing_is_refused() -> None:
    with pytest.raises(WeekReviewError):
        to_review('{"headline": "", "observations": [], "comparison": null, "watch_out": null}')


def test_a_review_keeps_at_most_five_observations() -> None:
    body = (
        '{"headline": "Una semana sostenida.", "observations": '
        '["a", "b", "c", "d", "e", "f"], "comparison": null, "watch_out": null}'
    )

    assert len(to_review(body).observations) == 5


def test_blank_observations_are_dropped() -> None:
    body = (
        '{"headline": "Bien.", "observations": ["a", "   ", "b"], '
        '"comparison": "  ", "watch_out": null}'
    )

    review = to_review(body)

    assert review.observations == ["a", "b"]
    assert review.comparison is None


def test_the_model_is_told_what_the_scale_should_have_done() -> None:
    days = [
        a_day(offset, food_kcal=Decimal("1800"), balance_kcal=Decimal("-1100"), has_food=True)
        for offset in range(7)
    ]
    metrics = build_week_metrics(
        MONDAY, days, today=date(2026, 8, 25), weight_change_kg=Decimal("0.0")
    )

    described = describe_week(metrics, "this week")

    assert described["weight_change_the_figures_imply_kg"] == "-1.0"
    assert described["weight_trend_change_kg"] == "0.0"
    assert described["figures_and_scale_disagree"] is True


def test_alcohol_reaches_the_model_in_grams_and_kilocalories() -> None:
    days = [a_day(0, food_kcal=Decimal("2000"), has_food=True, alcohol_g=Decimal("26"))]
    days += [a_day(offset) for offset in range(1, 7)]
    metrics = build_week_metrics(MONDAY, days, today=date(2026, 8, 25))

    described = describe_week(metrics, "this week")

    assert described["total_alcohol_g"] == 26
    assert described["total_alcohol_kcal"] == 182
    assert described["days_with_alcohol_recorded"] == 1


def test_a_week_without_alcohol_carries_none_for_any_day() -> None:
    days = [a_day(offset, food_kcal=Decimal("2000"), has_food=True) for offset in range(7)]
    metrics = build_week_metrics(MONDAY, days, today=date(2026, 8, 25))

    described = describe_week(metrics, "this week")

    assert described["total_alcohol_g"] == 0
    assert all(day["alcohol_g"] is None for day in described["days"])


def test_at_most_four_things_to_improve_are_kept() -> None:
    body = (
        '{"headline": "Una semana sostenida.", "observations": ["a", "b"], '
        '"comparison": null, "watch_out": null, "weight_note": null, '
        '"alcohol_note": null, "improve": ["a", "b", "c", "d", "e"]}'
    )

    assert len(to_review(body).improve) == 4


def test_the_new_fields_are_optional_for_the_provider() -> None:
    body = '{"headline": "Bien.", "observations": ["a"], "comparison": null, "watch_out": null}'

    review = to_review(body)

    assert review.weight_note is None
    assert review.improve == []
