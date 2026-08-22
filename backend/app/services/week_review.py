import json
import logging
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Protocol

from openai import AsyncOpenAI, OpenAIError
from pydantic import BaseModel, Field, ValidationError

from app.core.config import Settings
from app.services.nutrition_check import KCAL_PER_ALCOHOL_G
from app.services.week_metrics import WeekMetrics

logger = logging.getLogger(__name__)

MAX_OBSERVATIONS = 5
MAX_IMPROVEMENTS = 4

SYSTEM_PROMPT = """You look back at one week of a person's food, training and sleep.

You are given figures, already calculated. Do not recalculate them and do not
invent any that are not there.

Rules you must follow:
- Address the person directly, as "you", one person and not several. Never write
  about them in the third person.
- The headline says something about the week. "Weekly summary" and other titles
  of that kind are not headlines; write what the week was like.
- Point at what the figures actually show. If three days out of seven were
  recorded, say the week is thinly recorded rather than drawing conclusions from
  it as though it were complete.
- Every number you were given is an estimate. Round them as you speak, and never
  repeat a figure to the decimal as though the food had been weighed.
- A day marked as still to come has not happened yet. Never call it unrecorded
  and never count it against the person.
- If a previous week is given, say how this one differs. If none is given, leave
  the comparison empty rather than imagining one.
- Keep each observation to one sentence. Between two and five of them.
- Write everything in the language named by the user.

About the weight, in weight_note:
- Weight moves with water, salt, glycogen and what is still in the gut as much
  as with fat, so never read a single week's change as fat gained or lost.
- You are told what the recorded balance implies the scale should have done and
  what the trend actually did. When they disagree, say so plainly and say why
  that happens: intake is the figure that is usually underestimated, portions
  and oil go unrecorded, drinks are forgotten, and training burn is usually
  overestimated. A scale that has not moved is evidence about the record, not a
  failure of the person.
- When only part of the week was recorded, the implied figure covers only those
  days, and say so.
- One week is too short to read a trend from. Say that rather than pretending
  the number means more than it does.

About alcohol, in alcohol_note:
- Leave it empty when no alcohol was recorded that week. Never bring it up
  unprompted.
- When there was, say how much energy it accounted for. Alcohol carries 7 kcal
  a gram, feeds no muscle and no training, is usually drunk on top of a meal
  rather than instead of it, and the body burns it first, so what was eaten
  alongside is what gets stored. It also breaks up sleep, which shows up in the
  next day's hunger and training.
- Describe what it did in that week. Do not tell the person to stop drinking and
  do not moralise about it.

About what to improve, in improve:
- Between two and four concrete things, drawn from this week's own figures.
  "Anotaste cuatro noches de siete" is worth saying; "come menos" is not.
- Aim them at what is recorded and at habits: the days left unrecorded, the
  meals estimated instead of read from a label, sleep, how the training was
  spread across the week, drinking.
- Never prescribe a calorie figure, a diet, a weight to reach or a supplement,
  and never diagnose anything. If the figures suggest something medical, say it
  is worth asking a professional and leave it there.
- Say what would make the next week's answer better, not what the person should
  weigh."""

RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "headline",
        "observations",
        "comparison",
        "watch_out",
        "weight_note",
        "alcohol_note",
        "improve",
    ],
    "properties": {
        "headline": {"type": "string"},
        "observations": {"type": "array", "items": {"type": "string"}},
        "comparison": {"type": ["string", "null"]},
        "watch_out": {"type": ["string", "null"]},
        "weight_note": {"type": ["string", "null"]},
        "alcohol_note": {"type": ["string", "null"]},
        "improve": {"type": "array", "items": {"type": "string"}},
    },
}


class _Review(BaseModel):
    headline: str = Field(default="", max_length=300)
    observations: list[str] = Field(default_factory=list)
    comparison: str | None = None
    watch_out: str | None = None
    weight_note: str | None = None
    alcohol_note: str | None = None
    improve: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class WeekReview:
    headline: str
    observations: list[str] = field(default_factory=list)
    comparison: str | None = None
    watch_out: str | None = None
    weight_note: str | None = None
    alcohol_note: str | None = None
    improve: list[str] = field(default_factory=list)


class WeekReviewer(Protocol):
    async def review(
        self, metrics: WeekMetrics, previous: WeekMetrics | None, language: str
    ) -> WeekReview: ...


class WeekReviewDisabledError(Exception):
    pass


class WeekReviewError(Exception):
    pass


def describe_week(metrics: WeekMetrics, label: str) -> dict[str, Any]:
    """The week as plain figures, which is all the model should work from."""
    return {
        "which": label,
        "from": metrics.week_start.isoformat(),
        "to": metrics.week_end.isoformat(),
        "week_finished": metrics.is_complete,
        "days_with_food_recorded": metrics.days_with_food,
        "days_with_training_recorded": metrics.days_with_exercise,
        "days_with_sleep_recorded": metrics.days_with_sleep,
        "days_still_to_come": sum(1 for day in metrics.days if day.is_future),
        "average_food_kcal_on_days_recorded": _whole(metrics.average_food_kcal),
        "total_training_kcal": _whole(metrics.total_exercise_kcal),
        "average_sleep_hours": _one_place(metrics.average_sleep_hours),
        "average_daily_balance_kcal": _whole(metrics.average_balance_kcal),
        "weight_trend_change_kg": _one_place(metrics.weight_change_kg),
        "weight_change_the_figures_imply_kg": _one_place(metrics.expected_weight_change_kg),
        "figures_and_scale_disagree": metrics.figures_disagree_with_scale,
        "total_alcohol_g": _whole(metrics.total_alcohol_g),
        "total_alcohol_kcal": _whole(metrics.total_alcohol_g * KCAL_PER_ALCOHOL_G),
        "days_with_alcohol_recorded": metrics.days_with_alcohol,
        "days": [
            {
                "day": day.day.isoformat(),
                "still_to_come": day.is_future,
                "food_kcal": _whole(day.food_kcal) if day.has_food else None,
                "training_kcal": _whole(day.exercise_kcal) if day.has_exercise else None,
                "sleep_hours": _one_place(day.sleep_hours),
                "alcohol_g": _whole(day.alcohol_g) or None,
            }
            for day in metrics.days
        ],
    }


def _whole(value: Decimal | None) -> int | None:
    """Rounded to the kilocalorie before the model ever sees it.

    Handing over 620.00 invites the answer to repeat 620.00, and a figure
    carried to two decimal places reads as something that was weighed.
    """
    return None if value is None else int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _one_place(value: Decimal | None) -> str | None:
    return None if value is None else str(value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


class OpenAIWeekReviewer:
    def __init__(self, settings: Settings) -> None:
        self._model = settings.openai_model
        self._client = AsyncOpenAI(
            api_key=settings.openai_api_key.get_secret_value(),
            timeout=settings.openai_timeout_seconds,
        )

    async def review(
        self, metrics: WeekMetrics, previous: WeekMetrics | None, language: str
    ) -> WeekReview:
        payload: dict[str, Any] = {"this_week": describe_week(metrics, "this week")}
        if previous is not None:
            payload["previous_week"] = describe_week(previous, "the week before")

        try:
            completion = await self._client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": (
                            f"Language: {language}\n{json.dumps(payload, ensure_ascii=False)}"
                        ),
                    },
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {
                        "name": "week_review",
                        "schema": RESPONSE_SCHEMA,
                        "strict": True,
                    },
                },
            )
            content = completion.choices[0].message.content
        except (OpenAIError, IndexError) as error:
            logger.warning(
                "week_review_failed",
                extra={"error_type": type(error).__name__, "model": self._model},
            )
            raise WeekReviewError from error

        return to_review(content)


def to_review(content: str | None) -> WeekReview:
    if not content:
        raise WeekReviewError("The provider returned an empty body.")

    try:
        parsed = _Review.model_validate(json.loads(content))
    except (json.JSONDecodeError, ValidationError) as error:
        logger.warning("week_review_invalid", extra={"error_type": type(error).__name__})
        raise WeekReviewError from error

    observations = [line.strip() for line in parsed.observations if line.strip()]
    if not parsed.headline.strip() or not observations:
        raise WeekReviewError("The review says nothing.")

    return WeekReview(
        headline=parsed.headline.strip(),
        observations=observations[:MAX_OBSERVATIONS],
        comparison=(parsed.comparison or "").strip() or None,
        watch_out=(parsed.watch_out or "").strip() or None,
        weight_note=(parsed.weight_note or "").strip() or None,
        alcohol_note=(parsed.alcohol_note or "").strip() or None,
        improve=[line.strip() for line in parsed.improve if line.strip()][:MAX_IMPROVEMENTS],
    )
