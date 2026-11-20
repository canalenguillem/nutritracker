from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile, status

from app.api.ai_errors import ai_failure, ai_not_configured
from app.api.day_summary import summarise_day
from app.api.deps import (
    CurrentUserDependency,
    DailyActivityServiceDependency,
    ExerciseServiceDependency,
    FoodAnalysisServiceDependency,
    MealServiceDependency,
    ProfileServiceDependency,
    SettingsDependency,
)
from app.core.errors import ApiError
from app.models.base import utc_now
from app.models.meal import Meal, MealItem
from app.schemas.analysis import (
    ClarificationQuestionResponse,
    EstimatedItemResponse,
    FoodEstimateResponse,
)
from app.schemas.meals import (
    DailySummaryResponse,
    MealCreateRequest,
    MealItemRequest,
    MealResponse,
    MealUpdateRequest,
)
from app.services.daily_logs import local_log_date
from app.services.food_analysis import (
    FoodAnalysisDisabledError,
    FoodAnalysisError,
    FoodEstimate,
    MealPhoto,
)
from app.services.image_validation import ImageTooLargeError, InvalidImageError, validate_photo
from app.services.meals import (
    EmptyMealError,
    MealChanges,
    MealNotFoundError,
    NewMeal,
    NewMealItem,
)

router = APIRouter(prefix="/meals", tags=["meals"])

LogDateQuery = Annotated[date | None, Query(alias="date")]


_ORIGIN_FIELDS = ("source", "brand", "kcal_per_100g")


def _to_new_item(item: MealItemRequest, stored: MealItem | None = None) -> NewMealItem:
    """The food as sent; where it came from is kept from the stored one unless sent.

    The connector records the origin of each food, and a page that does not
    know about it must not wipe it when it saves the meal.
    """
    sent = item.model_fields_set
    origin = {
        name: getattr(item, name) if name in sent or stored is None else getattr(stored, name)
        for name in _ORIGIN_FIELDS
    }
    return NewMealItem(
        name=item.name,
        quantity=item.quantity,
        unit=item.unit,
        kcal=item.kcal,
        protein_g=item.protein_g,
        fat_g=item.fat_g,
        carbohydrates_g=item.carbohydrates_g,
        alcohol_g=item.alcohol_g,
        source=origin["source"],
        brand=origin["brand"],
        kcal_per_100g=origin["kcal_per_100g"],
    )


def _stored_by_name(meal: Meal) -> dict[str, MealItem]:
    return {item.name.strip().casefold(): item for item in meal.items}


@router.get("", response_model=list[MealResponse])
async def list_meals(
    user: CurrentUserDependency,
    service: MealServiceDependency,
    log_date: LogDateQuery = None,
) -> list[MealResponse]:
    meals = await service.list_meals(user, log_date)
    return [MealResponse.model_validate(meal) for meal in meals]


MAX_HISTORY_DAYS = 31


@router.get("/history", response_model=list[DailySummaryResponse])
async def read_history(
    user: CurrentUserDependency,
    service: MealServiceDependency,
    exercises: ExerciseServiceDependency,
    activity: DailyActivityServiceDependency,
    profiles: ProfileServiceDependency,
    start: Annotated[date | None, Query()] = None,
    end: Annotated[date | None, Query()] = None,
    days: Annotated[int, Query(ge=2, le=MAX_HISTORY_DAYS)] = 7,
) -> list[DailySummaryResponse]:
    """A run of days side by side, oldest first, so they can be compared.

    Given a start and an end it answers for exactly that span, which is how a
    calendar week is asked for. Otherwise it counts back from today.
    """
    today = local_log_date(utc_now(), user.timezone)
    last = end if end is not None else today
    first = start if start is not None else last - timedelta(days=days - 1)

    if first > last:
        raise ApiError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="VALIDATION_ERROR",
            detail="The span has to start before it ends.",
        )

    span = (last - first).days + 1
    if span > MAX_HISTORY_DAYS:
        raise ApiError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="VALIDATION_ERROR",
            detail=f"A span of at most {MAX_HISTORY_DAYS} days, please.",
        )

    profile = await profiles.get_profile(user)

    return [
        await summarise_day(
            user, first + timedelta(days=offset), service, exercises, activity, profile
        )
        for offset in range(span)
    ]


@router.get("/summary", response_model=DailySummaryResponse)
async def read_daily_summary(
    user: CurrentUserDependency,
    service: MealServiceDependency,
    exercises: ExerciseServiceDependency,
    activity: DailyActivityServiceDependency,
    profiles: ProfileServiceDependency,
    log_date: LogDateQuery = None,
) -> DailySummaryResponse:
    day = log_date if log_date is not None else local_log_date(utc_now(), user.timezone)
    profile = await profiles.get_profile(user)
    return await summarise_day(user, day, service, exercises, activity, profile)


@router.get("/recent", response_model=list[MealResponse])
async def list_recent_meals(
    user: CurrentUserDependency,
    service: MealServiceDependency,
    query: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=25)] = 10,
) -> list[MealResponse]:
    """The meals worth repeating, so a usual dish need not be typed again."""
    meals = await service.recent_meals(user, query, limit)
    return [MealResponse.model_validate(meal) for meal in meals]


@router.post("/describe", response_model=FoodEstimateResponse)
async def describe_meal(
    user: CurrentUserDependency,
    analysis: FoodAnalysisServiceDependency,
    settings: SettingsDependency,
    description: Annotated[str, Form(max_length=600)] = "",
    photo: Annotated[UploadFile | None, File()] = None,
) -> FoodEstimateResponse:
    """Estimate a meal from a description, optionally with a picture of the label.

    Nothing is stored: neither the estimate nor the picture, which is sent to
    the provider to be read and then dropped.
    """
    meal_photo = await _read_photo(photo, settings.max_upload_mb)

    if not description.strip() and meal_photo is None:
        raise ApiError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="VALIDATION_ERROR",
            detail="Describe the meal, attach a picture of it, or both.",
        )

    try:
        estimate = await analysis.describe(user.id, description, user.locale, meal_photo)
    except FoodAnalysisDisabledError as error:
        raise ai_not_configured() from error
    except FoodAnalysisError as error:
        raise ai_failure(
            error.kind,
            "AI_ANALYSIS_FAILED",
            "The meal could not be estimated. Try describing it again.",
        ) from error

    return _to_estimate_response(estimate)


@router.post("", response_model=MealResponse, status_code=status.HTTP_201_CREATED)
async def create_meal(
    payload: MealCreateRequest,
    user: CurrentUserDependency,
    service: MealServiceDependency,
) -> MealResponse:
    meal = await service.create_meal(
        user,
        NewMeal(
            meal_type=payload.meal_type,
            eaten_at=payload.eaten_at,
            items=[_to_new_item(item) for item in payload.items],
            notes=payload.notes,
        ),
    )
    return MealResponse.model_validate(meal)


@router.get("/{meal_id}", response_model=MealResponse)
async def read_meal(
    meal_id: UUID,
    user: CurrentUserDependency,
    service: MealServiceDependency,
) -> MealResponse:
    try:
        meal = await service.get_meal(user, meal_id)
    except MealNotFoundError as error:
        raise _not_found() from error
    return MealResponse.model_validate(meal)


@router.patch("/{meal_id}", response_model=MealResponse)
async def update_meal(
    meal_id: UUID,
    payload: MealUpdateRequest,
    user: CurrentUserDependency,
    service: MealServiceDependency,
) -> MealResponse:
    try:
        stored = _stored_by_name(await service.get_meal(user, meal_id))
    except MealNotFoundError as error:
        raise _not_found() from error

    changes = MealChanges(
        meal_type=payload.meal_type,
        eaten_at=payload.eaten_at,
        notes=payload.notes,
        notes_provided="notes" in payload.model_fields_set,
        items=(
            [_to_new_item(item, stored.get(item.name.strip().casefold())) for item in payload.items]
            if payload.items is not None
            else None
        ),
    )

    try:
        meal = await service.update_meal(user, meal_id, changes)
    except MealNotFoundError as error:
        raise _not_found() from error
    except EmptyMealError as error:
        raise _empty_meal() from error

    return MealResponse.model_validate(meal)


@router.delete("/{meal_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_meal(
    meal_id: UUID,
    user: CurrentUserDependency,
    service: MealServiceDependency,
) -> None:
    try:
        await service.delete_meal(user, meal_id)
    except MealNotFoundError as error:
        raise _not_found() from error


async def _read_photo(photo: UploadFile | None, max_upload_mb: int) -> MealPhoto | None:
    if photo is None or not photo.filename:
        return None

    content = await photo.read()
    try:
        return validate_photo(content, max_upload_mb * 1024 * 1024)
    except ImageTooLargeError as error:
        raise ApiError(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            code="IMAGE_TOO_LARGE",
            detail=f"The picture must be {max_upload_mb} MB or smaller.",
        ) from error
    except InvalidImageError as error:
        raise ApiError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="INVALID_IMAGE",
            detail="The picture must be a JPEG, PNG or WebP image.",
        ) from error


def _to_estimate_response(estimate: FoodEstimate) -> FoodEstimateResponse:
    return FoodEstimateResponse(
        summary=estimate.summary,
        items=[
            EstimatedItemResponse(
                name=item.name,
                quantity=item.quantity,
                unit=item.unit,
                kcal=item.kcal,
                protein_g=item.protein_g,
                fat_g=item.fat_g,
                carbohydrates_g=item.carbohydrates_g,
                alcohol_g=item.alcohol_g,
                confidence=item.confidence,
                assumptions=item.assumptions,
            )
            for item in estimate.items
        ],
        total_kcal=estimate.total_kcal,
        questions=[
            ClarificationQuestionResponse(
                key=question.key, question=question.question, options=question.options
            )
            for question in estimate.questions
        ],
        confidence=estimate.confidence,
        warning=estimate.warning,
        from_cache=estimate.from_cache,
    )


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This meal does not exist.")


def _empty_meal() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail="A meal must contain at least one food item.",
    )
