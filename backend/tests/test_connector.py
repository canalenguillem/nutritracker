import base64
import hashlib
import json
import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from support import build_settings

from app.connector.server import _decimal
from app.connector.tools import (
    FoodItem,
    NutritionTools,
    ToolInputError,
    resolve_day,
    resolve_moment,
)
from app.main import create_app
from app.models.base import Base, utc_now
from app.models.enums import CaloriesKind, ExerciseIntensity, MealType
from app.models.exercise import Exercise
from app.models.meal import Meal
from app.models.user import User, UserProfile
from app.services.meals import MealService

PUBLIC_URL = "https://nutri.test"
REDIRECT_URI = "https://claude.ai/api/mcp/auth_callback"
MADRID = ZoneInfo("Europe/Madrid")
# 14:30 in Madrid, on a Thursday in November (UTC+1).
NOW = datetime(2026, 11, 12, 13, 30, tzinfo=UTC)

LENTILS = {
    "name": "Lentejas estofadas",
    "quantity": 350,
    "unit": "g",
    "kcal": 420,
    "protein_g": 24,
    "fat_g": 12,
    "carbohydrates_g": 54,
}


# ---------------------------------------------------------------------- times
def test_a_bare_clock_time_is_today() -> None:
    assert resolve_moment("09:15", MADRID, NOW) == datetime(2026, 11, 12, 9, 15, tzinfo=MADRID)


def test_a_clock_time_still_to_come_is_refused_not_moved_to_yesterday() -> None:
    # 19/11 at 09:00 in Madrid: «13:00» used to land on the 18th without a word.
    morning = datetime(2026, 11, 19, 8, 0, tzinfo=UTC)

    with pytest.raises(ToolInputError, match="todavía no han llegado"):
        resolve_moment("13:00", MADRID, morning)


def test_a_planned_meal_keeps_its_time_today() -> None:
    morning = datetime(2026, 11, 19, 8, 0, tzinfo=UTC)

    moment = resolve_moment("13:00", MADRID, morning, planned=True)

    assert moment == datetime(2026, 11, 19, 13, 0, tzinfo=MADRID)
    with pytest.raises(ToolInputError, match="una semana"):
        resolve_moment("2026-12-01T13:00", MADRID, morning, planned=True)


def test_last_nights_dinner_needs_its_date() -> None:
    half_past_midnight = datetime(2026, 11, 12, 23, 30, tzinfo=UTC)  # 00:30 on the 13th

    with pytest.raises(ToolInputError):
        resolve_moment("22:00", MADRID, half_past_midnight)
    moment = resolve_moment("2026-11-12T22:00", MADRID, half_past_midnight)
    assert moment == datetime(2026, 11, 12, 22, 0, tzinfo=MADRID)


def test_today_and_yesterday_are_madrid_days_not_utc_ones() -> None:
    # 00:30 in Madrid on the 13th is still the 12th in UTC.
    half_past_midnight = datetime(2026, 11, 12, 23, 30, tzinfo=UTC)

    assert resolve_day("hoy", MADRID, half_past_midnight).isoformat() == "2026-11-13"
    assert resolve_day("ayer", MADRID, half_past_midnight).isoformat() == "2026-11-12"
    assert resolve_moment("00:10", MADRID, half_past_midnight).date().isoformat() == "2026-11-13"


def test_a_clock_time_on_the_day_the_clocks_go_back_uses_that_days_offset() -> None:
    # 25/10/2026: Madrid goes from UTC+2 to UTC+1 at 03:00.
    evening = datetime(2026, 10, 25, 20, 0, tzinfo=UTC)  # 21:00 in Madrid

    moment = resolve_moment("09:00", MADRID, evening)

    assert moment.utcoffset() == timedelta(hours=1)
    assert moment.astimezone(UTC) == datetime(2026, 10, 25, 8, 0, tzinfo=UTC)


def test_no_time_means_now_on_the_local_clock() -> None:
    assert resolve_moment(None, MADRID, NOW).hour == 14


def test_a_full_date_in_the_future_is_refused() -> None:
    with pytest.raises(ToolInputError):
        resolve_moment("2026-11-13T09:00", MADRID, NOW)


def test_days_are_read_in_words_or_as_dates() -> None:
    assert resolve_day("ayer", MADRID, NOW).isoformat() == "2026-11-11"
    assert resolve_day(None, MADRID, NOW).isoformat() == "2026-11-12"
    with pytest.raises(ToolInputError):
        resolve_day("2026-11-20", MADRID, NOW)


# ---------------------------------------------------------------------- tools
class FixedClockTools(NutritionTools):
    def _now(self) -> datetime:
        return NOW


@pytest.fixture
async def session_factory() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def add_user(factory: async_sessionmaker[AsyncSession], email: str) -> UUID:
    async with factory() as session:
        user = User(email=email, display_name="Persona", timezone="Europe/Madrid")
        session.add(user)
        await session.flush()
        session.add(
            UserProfile(
                user_id=user.id,
                height_cm=180,
                current_weight_kg=80,
                birth_date=datetime(1980, 1, 1).date(),
                biological_sex="male",
                daily_calorie_target=2200,
            )
        )
        await session.commit()
        return user.id


@pytest.fixture
async def tools(session_factory: async_sessionmaker[AsyncSession]) -> NutritionTools:
    return FixedClockTools(build_settings(), lambda: session_factory, None)


def food(**overrides: Any) -> Any:

    values = {**LENTILS, **overrides}
    return FoodItem(
        name=values["name"],
        quantity=_decimal(values["quantity"]),
        unit=values["unit"],
        kcal=_decimal(values["kcal"]),
        protein_g=_decimal(values["protein_g"]),
        fat_g=_decimal(values["fat_g"]),
        carbohydrates_g=_decimal(values["carbohydrates_g"]),
        alcohol_g=_decimal(values.get("alcohol_g", 0)),
    )


async def test_a_meal_without_a_type_takes_it_from_the_hour(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    result = await tools.log_meal(user_id, [food()])

    assert result["saved"]["type"] == "comida"
    assert result["saved"]["time"] == "14:30"
    assert result["type_chosen_by"] == "time of day"
    assert result["day"]["eaten"]["kcal"] == 420
    # 2200 target, nothing trained, 420 eaten.
    assert result["day"]["remaining_kcal"] == 1780


async def test_a_type_that_was_said_wins_over_the_hour(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    result = await tools.log_meal(user_id, [food()], when="07:45", meal_type=MealType.SNACK)

    assert result["saved"]["type"] == "tentempié"
    assert result["saved"]["time"] == "07:45"


async def test_calories_that_contradict_the_macros_save_nothing(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    with pytest.raises(ToolInputError, match="Lentejas"):
        await tools.log_meal(user_id, [food(), food(name="Lentejas mal", kcal=150)])

    assert (await tools.read_day(user_id))["meals"] == []


async def test_steps_replace_the_previous_reading_and_drive_daily_living(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    await tools.log_daily_activity(user_id, 4_000)
    result = await tools.log_daily_activity(user_id, 10_000, distance_km=7.4, device_kcal=2600)

    day = result["day"]
    assert day["steps"] == 10_000
    assert day["distance_km"] == 7.4
    assert day["spent"]["daily_living_from"] == "steps"
    assert day["spent"]["daily_living_kcal"] == 2280


async def test_a_day_still_running_reports_no_deficit(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    day = await tools.read_day(user_id)
    yesterday = await tools.read_day(user_id, "ayer")

    assert "balance_kcal" not in day
    assert "balance_kcal" in yesterday


async def test_exercise_read_off_a_device_keeps_its_calories(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    result = await tools.log_exercise(
        user_id, "correr", 35, ExerciseIntensity.HIGH, calories=410, when="08:00", from_device=True
    )

    assert result["saved"]["kcal"] == 410
    assert result["saved"]["kcal_from"] == "you"
    assert len(result["day"]["exercises"]) == 1


async def test_a_night_lands_on_the_morning_it_ends_and_a_second_reading_replaces_it(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    await tools.log_sleep(user_id, "23:00", "06:00")
    result = await tools.log_sleep(user_id, "23:28", "05:43", notes="6 h 10 min dormido")

    assert result["replaced_previous"] is True
    night = result["day"]["night_before"]
    assert (night["fell_asleep"], night["woke_up"], night["hours"]) == ("23:28", "05:43", 6.25)
    assert result["day"]["date"] == "2026-11-12"


async def test_nobody_can_delete_someone_elses_meal(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    owner = await add_user(session_factory, "owner@example.com")
    stranger = await add_user(session_factory, "stranger@example.com")
    meal_id = (await tools.log_meal(owner, [food()]))["saved"]["id"]

    with pytest.raises(ToolInputError):
        await tools.delete_meal(stranger, meal_id)

    result = await tools.delete_meal(owner, meal_id)
    assert result["day"]["meals"] == []


# ---------------------------------------------------------------------- end to end
@pytest.fixture
async def application(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[FastAPI]:
    application = create_app(build_settings(public_url=PUBLIC_URL))
    application.state.session_factory = session_factory
    yield application


async def test_claude_connects_and_records_a_meal(application: FastAPI) -> None:
    # Entered here, not in a fixture: anyio wants it left from the task that entered it.
    transport = ASGITransport(app=application)
    async with (
        application.state.connector.session_manager.run(),
        AsyncClient(transport=transport, base_url=PUBLIC_URL) as client,
    ):
        await _connect_and_record(client)


async def _connect_and_record(client: AsyncClient) -> None:
    registered = await client.post(
        "/register",
        json={
            "client_name": "Claude",
            "redirect_uris": [REDIRECT_URI],
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
        },
    )
    assert registered.status_code == 201, registered.text
    client_id = registered.json()["client_id"]

    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    )
    authorize = await client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": REDIRECT_URI,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "abc",
        },
    )
    assert authorize.status_code == 302, authorize.text
    page = urlparse(authorize.headers["location"])
    assert page.path == "/conectar-claude"
    request = parse_qs(page.query)["req"][0]

    signed_up = await client.post(
        "/api/v1/auth/register",
        json={"email": "me@example.com", "display_name": "Yo", "password": "secret-password"},
    )
    headers = {"Authorization": f"Bearer {signed_up.json()['access_token']}"}

    described = await client.get(
        "/api/v1/connector/request", params={"req": request}, headers=headers
    )
    assert described.json()["client_name"] == "Claude"

    answered = await client.post(
        "/api/v1/connector/answer", json={"request": request, "allow": True}, headers=headers
    )
    back = urlparse(answered.json()["redirect_url"])
    assert back.netloc == "claude.ai"
    query = parse_qs(back.query)
    assert query["state"] == ["abc"]

    token = await client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": query["code"][0],
            "redirect_uri": REDIRECT_URI,
            "client_id": client_id,
            "code_verifier": verifier,
        },
    )
    assert token.status_code == 200, token.text
    bearer = {
        "Authorization": f"Bearer {token.json()['access_token']}",
        "Accept": "application/json, text/event-stream",
    }

    unauthorised = await client.post("/mcp", json=_rpc("tools/list"), headers={"Accept": "*/*"})
    assert unauthorised.status_code == 401

    await client.post("/mcp", json=_rpc("initialize", _INIT), headers=bearer)
    listed = await client.post("/mcp", json=_rpc("tools/list"), headers=bearer)
    names = {tool["name"] for tool in listed.json()["result"]["tools"]}
    assert names == {
        "log_meal",
        "log_exercise",
        "log_daily_activity",
        "log_sleep",
        "save_recipe",
        "list_recipes",
        "log_recipe",
        "delete_recipe",
        "get_day",
        "delete_meal",
        "delete_exercise",
        "update_meal",
        "set_day_status",
        "get_range",
        "log_recipe_batch",
        "log_weight",
        "update_exercise",
        "find_product",
        "log_event",
        "delete_event",
        "log_water",
        "delete_water",
    }

    called = await client.post(
        "/mcp",
        json=_rpc("tools/call", {"name": "log_meal", "arguments": {"items": [LENTILS]}}),
        headers=bearer,
    )
    result = called.json()["result"]
    assert not result.get("isError"), result
    saved = json.loads(result["content"][0]["text"])["saved"]
    assert saved["kcal"] == 420

    by_name = {tool["name"]: tool["inputSchema"] for tool in listed.json()["result"]["tools"]}
    for name in ("log_meal", "log_recipe", "log_exercise"):
        assert {"request_id", "allow_duplicate"} <= by_name[name]["properties"].keys()
        assert "request_id" not in by_name[name]["required"]
    for discarded in (False, True):
        arguments = {"items": [LENTILS], "request_id": "lentejas-1"}
        called = await client.post(
            "/mcp",
            json=_rpc("tools/call", {"name": "log_meal", "arguments": arguments}),
            headers=bearer,
        )
        answer = json.loads(called.json()["result"]["content"][0]["text"])
        assert answer.get("already_saved", False) is discarded

    weight_tool = next(
        tool for tool in listed.json()["result"]["tools"] if tool["name"] == "log_weight"
    )
    properties = weight_tool["inputSchema"]["properties"]
    assert "«Músculo esquelético»" in properties["skeletal_muscle_pct"]["description"]
    assert "«Peso objetivo recomendado»" in properties["recommended_weight_kg"]["description"]
    weighed = await client.post(
        "/mcp",
        json=_rpc(
            "tools/call",
            {
                "name": "log_weight",
                "arguments": {
                    "weight_kg": 105.9,
                    "source": "Fitdays",
                    "scale_mode": "athlete",
                    "bmi": 34.6,
                    "fat_mass_kg": 38.2,
                    "skeletal_muscle_pct": 43.9,
                    "body_age": 57,
                },
            },
        ),
        headers=bearer,
    )
    result = weighed.json()["result"]
    assert not result.get("isError"), result
    saved = json.loads(result["content"][0]["text"])["saved"]
    assert saved["scale_mode"] == "athlete"
    assert saved["fat_mass_kg"] == 38.2
    assert saved["bmi"] == 34.6


_INIT = {
    "protocolVersion": "2025-06-18",
    "capabilities": {},
    "clientInfo": {"name": "test", "version": "1"},
}


def _rpc(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}


# ---------------------------------------------------------------------- recipes
CURRY = [
    food(
        name="Pechuga de pollo", quantity=600, kcal=720, protein_g=138, fat_g=18, carbohydrates_g=0
    ),
    food(name="Arroz basmati", quantity=300, kcal=1050, protein_g=24, fat_g=3, carbohydrates_g=234),
    food(
        name="Leche de coco",
        quantity=400,
        unit="ml",
        kcal=720,
        protein_g=8,
        fat_g=72,
        carbohydrates_g=12,
    ),
]


async def test_a_kept_dish_is_shared_out_by_servings(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    saved = await tools.save_recipe(user_id, "Pollo al curry", Decimal("4"), CURRY)
    assert saved["saved"]["per_serving"]["kcal"] == 623  # 2490 / 4

    result = await tools.log_recipe(user_id, "pollo al CURRY", servings=Decimal("1.25"))

    assert result["saved"]["kcal"] == 778  # 2490 * 1.25 / 4 = 778.125
    assert result["saved"]["items"] == ["Pollo al curry (1.25 raciones, 778 kcal; receta)"]


async def test_grams_need_the_cooked_weight(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    await tools.save_recipe(user_id, "Pollo al curry", Decimal("4"), CURRY)

    with pytest.raises(ToolInputError, match="cocinado"):
        await tools.log_recipe(user_id, "Pollo al curry", grams=Decimal("320"))

    await tools.save_recipe(
        user_id, "Pollo al curry", Decimal("4"), CURRY, cooked_weight_g=Decimal("1660")
    )
    result = await tools.log_recipe(
        user_id,
        "curry",
        grams=Decimal("332"),
        extra_items=[
            food(name="Pan", quantity=40, kcal=100, protein_g=3, fat_g=1, carbohydrates_g=20)
        ],
    )

    assert result["saved"]["kcal"] == 598  # 2490 * 332 / 1660 = 498, plus 100 of bread
    assert len((await tools.list_recipes(user_id))["recipes"]) == 1


async def test_a_vague_name_lists_the_dishes_to_choose_from(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    await tools.save_recipe(user_id, "Pollo al curry", Decimal("4"), CURRY)
    await tools.save_recipe(user_id, "Pollo asado", Decimal("4"), CURRY[:1])

    with pytest.raises(ToolInputError, match="Pollo asado"):
        await tools.log_recipe(user_id, "pollo", servings=Decimal("1"))


async def test_nobody_else_can_use_or_delete_my_dishes(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    owner = await add_user(session_factory, "owner@example.com")
    stranger = await add_user(session_factory, "stranger@example.com")
    await tools.save_recipe(owner, "Pollo al curry", Decimal("4"), CURRY)

    with pytest.raises(ToolInputError):
        await tools.delete_recipe(stranger, "Pollo al curry")
    with pytest.raises(ToolInputError):
        await tools.log_recipe(stranger, "Pollo al curry", servings=Decimal("1"))


# ---------------------------------------------------------------- update_meal
def _four_foods() -> list[FoodItem]:
    return [
        food(name="Arroz", kcal=200, protein_g=4, fat_g=1, carbohydrates_g=44),
        food(name="Pollo", kcal=165, protein_g=31, fat_g=4, carbohydrates_g=0),
        food(name="Ensalada", kcal=20, protein_g=1, fat_g=0, carbohydrates_g=4),
        food(name="Aceite", kcal=90, protein_g=0, fat_g=10, carbohydrates_g=0),
    ]


async def test_a_meal_moves_to_a_new_time_keeping_its_id_and_foods(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    saved = (await tools.log_meal(user_id, _four_foods(), when="12:29"))["saved"]

    result = await tools.update_meal(user_id, saved["id"], when="12:50")

    assert result["saved"]["id"] == saved["id"]
    assert result["saved"]["time"] == "12:50"
    assert result["saved"]["items"] == saved["items"]
    assert "previous_day" not in result


async def test_foods_are_added_and_removed_by_name(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    saved = (await tools.log_meal(user_id, _four_foods(), notes="con prisa"))["saved"]

    result = await tools.update_meal(
        user_id,
        saved["id"],
        add_items=[food(name="Pan", kcal=130, protein_g=4, fat_g=1, carbohydrates_g=26)],
        remove_item_names=["aceite"],
        notes="",
        meal_type=MealType.DINNER,
    )

    names = [item.split(" (")[0] for item in result["saved"]["items"]]
    assert names == ["Arroz", "Pollo", "Ensalada", "Pan"]
    assert result["saved"]["kcal"] == 515
    assert result["saved"]["type"] == "cena"
    assert result["day"]["eaten"]["kcal"] == 515


async def test_a_meal_moved_to_another_day_reports_both(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    saved = (await tools.log_meal(user_id, [food()]))["saved"]

    result = await tools.update_meal(user_id, saved["id"], when="2026-11-11T21:30")

    assert result["day"]["date"] == "2026-11-11"
    assert result["day"]["eaten"]["kcal"] == 420
    assert result["previous_day"]["date"] == "2026-11-12"
    assert result["previous_day"]["meals"] == []


async def test_a_bad_change_to_a_meal_changes_nothing(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    saved = (await tools.log_meal(user_id, [food()], when="13:00"))["saved"]

    with pytest.raises(ToolInputError, match="no los dos"):
        await tools.update_meal(user_id, saved["id"], items=[food()], add_items=[food()])
    with pytest.raises(ToolInputError, match="cuadran"):
        await tools.update_meal(user_id, saved["id"], when="13:45", add_items=[food(kcal=10)])
    with pytest.raises(ToolInputError, match="No hay «Tortilla»"):
        await tools.update_meal(user_id, saved["id"], remove_item_names=["Tortilla"])
    with pytest.raises(ToolInputError, match="ninguna comida"):
        await tools.update_meal(user_id, "00000000-0000-0000-0000-000000000000", when="13:10")

    day = await tools.read_day(user_id)
    assert day["meals"] == [saved]


# -------------------------------------------------------------- calories kind
async def test_active_and_total_calories_add_the_same_to_the_day(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    active_user = await add_user(session_factory, "active@example.com")
    total_user = await add_user(session_factory, "total@example.com")

    # A Redmi Watch 5 session: 51 minutes, 546 active and 625 total.
    active = await tools.log_exercise(
        active_user,
        "Fuerza",
        51,
        ExerciseIntensity.HIGH,
        calories=546,
        from_device=True,
        calories_kind=CaloriesKind.ACTIVE,
    )
    total = await tools.log_exercise(
        total_user, "Fuerza", 51, ExerciseIntensity.HIGH, calories=625, from_device=True
    )

    assert active["saved"]["kcal_kind"] == "active"
    assert total["saved"]["kcal_kind"] == "total"
    added_active = active["day"]["spent"]["training_above_resting_kcal"]
    added_total = total["day"]["spent"]["training_above_resting_kcal"]
    assert added_active == 546
    assert abs(added_active - added_total) <= 20


# ------------------------------------------------------------ incomplete days
COFFEE = {"name": "Café con leche", "kcal": 60, "protein_g": 3, "fat_g": 3, "carbohydrates_g": 5}


async def test_a_past_day_with_only_coffee_has_no_balance(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    await tools.log_meal(user_id, [food(**COFFEE)], when="2026-11-03T07:30")
    await tools.log_meal(user_id, [food(**COFFEE)], when="2026-11-03T10:00")

    day = await tools.read_day(user_id, "2026-11-03")

    assert day["complete"] is False
    assert day["complete_source"] == "auto"
    assert day["balance_kcal"] is None
    assert day["balance_hint"] == "día incompleto"


async def test_a_past_day_with_lunch_and_dinner_is_complete(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    for when in ("07:30", "10:30", "14:00", "17:30", "21:00", "23:00"):
        await tools.log_meal(user_id, [food()], when=f"2026-11-11T{when}")

    day = await tools.read_day(user_id, "ayer")
    today = await tools.read_day(user_id)

    assert day["complete"] is True
    assert day["balance_kcal"] == 2520 - day["spent"]["total_kcal"]
    assert today["complete"] is None


async def test_the_persons_word_on_a_day_wins(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    await tools.log_meal(user_id, [food(**COFFEE)], when="2026-11-03T07:30")

    marked = await tools.set_day_status(
        user_id, "2026-11-03", complete=True, note="ayuno el resto del día"
    )

    day = marked["day"]
    assert day["complete"] is True
    assert day["complete_source"] == "user"
    assert day["note"] == "ayuno el resto del día"
    assert day["balance_kcal"] == 60 - day["spent"]["total_kcal"]


# ------------------------------------------------------------------ get_range
async def test_last_week_comes_back_a_row_a_day_with_totals(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    for day in ("2026-11-02", "2026-11-03"):
        for when in ("08:00", "14:00", "21:00"):
            await tools.log_meal(user_id, [food()], when=f"{day}T{when}")
    await tools.log_meal(user_id, [food(**COFFEE)], when="2026-11-04T08:00")
    await tools.log_daily_activity(user_id, 10_000, day="2026-11-02")
    await tools.log_daily_activity(user_id, 6_000, day="2026-11-05")
    await tools.log_exercise(
        user_id, "Correr", 40, ExerciseIntensity.HIGH, calories=500, when="2026-11-03T19:00"
    )
    # Outside the week, so left out.
    await tools.log_meal(user_id, [food()], when="2026-11-09T14:00")

    result = await tools.read_range(user_id, week="pasada")

    assert (result["from"], result["to"]) == ("2026-11-02", "2026-11-08")
    assert [row["date"] for row in result["days"]][0] == "2026-11-02"
    assert len(result["days"]) == 7
    assert result["totals"]["steps"] == 16_000
    assert result["totals"]["eaten_kcal"] == 6 * 420 + 60
    assert result["counts"] == {"days": 7, "complete_days": 2, "training_days": 1}
    # Food averages only over the two complete days; steps over the two days with steps.
    assert result["averages"]["eaten_kcal"] == 1260
    assert result["averages"]["steps"] == 8_000
    assert result["days"][2]["balance_kcal"] is None


async def test_a_range_is_checked_before_reading(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    with pytest.raises(ToolInputError, match="31"):
        await tools.read_range(user_id, "2026-09-01", "2026-11-01")
    with pytest.raises(ToolInputError, match="después"):
        await tools.read_range(user_id, "2026-11-05", "2026-11-01")
    with pytest.raises(ToolInputError, match="no los dos"):
        await tools.read_range(user_id, "2026-11-01", week="esta")

    this_week = await tools.read_range(user_id, week="esta")
    assert (this_week["from"], this_week["to"]) == ("2026-11-09", "2026-11-12")


# ----------------------------------------------------------- log_recipe_batch
CREAM_COFFEE = [
    food(name="Café", quantity=150, unit="ml", kcal=3, protein_g=0.3, fat_g=0, carbohydrates_g=0.4),
    food(
        name="Nata 35 %",
        quantity=70,
        unit="g",
        kcal=252,
        protein_g=1.5,
        fat_g=25.5,
        carbohydrates_g=2.2,
    ),
]


async def test_a_habit_is_logged_over_a_week_in_one_call(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    await tools.save_recipe(user_id, "Café con nata", Decimal("1"), CREAM_COFFEE)

    first = await tools.log_recipe_batch(
        user_id,
        "café con nata",
        ["07:00", "10:00"],
        start="2026-11-02",
        end="2026-11-06",
        weekdays=[1, 2, 3, 4, 5],
    )
    again = await tools.log_recipe_batch(
        user_id,
        "café con nata",
        ["07:10", "10:00"],
        start="2026-11-02",
        end="2026-11-06",
        weekdays=[1, 2, 3, 4, 5],
    )

    assert first["created_count"] == 10
    assert first["kcal_added"] == 2550
    assert first["created"][0]["day"] == "2026-11-02"
    assert again["created_count"] == 0
    assert again["skipped_count"] == 10
    day = await tools.read_day(user_id, "2026-11-04")
    assert [meal["time"] for meal in day["meals"]] == ["07:00", "10:00"]
    assert day["meals"][0]["type"] == "desayuno"


async def test_a_batch_that_cannot_all_be_saved_saves_nothing(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    await tools.save_recipe(user_id, "Café con nata", Decimal("1"), CREAM_COFFEE)

    with pytest.raises(ToolInputError, match="todavía no ha llegado"):
        await tools.log_recipe_batch(
            user_id, "Café con nata", ["07:00", "20:00"], days=["2026-11-11", "hoy"]
        )
    with pytest.raises(ToolInputError, match="62"):
        await tools.log_recipe_batch(
            user_id, "Café con nata", ["07:00", "10:00", "17:00"], start="2026-10-13", end="hoy"
        )
    with pytest.raises(ToolInputError, match="ningún día"):
        await tools.log_recipe_batch(
            user_id,
            "Café con nata",
            ["07:00"],
            start="2026-11-07",
            end="2026-11-08",
            weekdays=[1],
        )

    assert (await tools.read_day(user_id, "ayer"))["meals"] == []


# ------------------------------------------------------------ training steps
async def _fitboxing(tools: NutritionTools, user_id: UUID, steps: int | None) -> dict[str, Any]:
    return await tools.log_exercise(
        user_id,
        "Fitboxing",
        50,
        ExerciseIntensity.HIGH,
        calories=480,
        when="11:00",
        from_device=True,
        steps=steps,
    )


async def test_the_steps_of_a_workout_are_not_counted_twice(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    reference_id = await add_user(session_factory, "b@example.com")

    await tools.log_daily_activity(user_id, 13_536)
    day = (await _fitboxing(tools, user_id, 2_100))["day"]
    # The same day with the training steps taken off by hand, as it used to be done.
    await tools.log_daily_activity(reference_id, 11_436)
    reference = (await _fitboxing(tools, reference_id, None))["day"]

    assert day["steps"] == 13_536
    assert day["steps_in_training"] == 2_100
    assert day["steps_for_daily_living"] == 11_436
    assert day["exercises"][0]["steps"] == 2_100
    assert "steps_warning" not in day
    assert day["spent"] == reference["spent"]


async def test_the_order_of_steps_and_workout_does_not_matter(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    first_steps = await add_user(session_factory, "a@example.com")
    first_workout = await add_user(session_factory, "b@example.com")

    await tools.log_daily_activity(first_steps, 13_536)
    one = (await _fitboxing(tools, first_steps, 2_100))["day"]
    await _fitboxing(tools, first_workout, 2_100)
    other = (await tools.log_daily_activity(first_workout, 13_536))["day"]

    assert other["steps_for_daily_living"] == 11_436
    assert other["spent"] == one["spent"]


async def test_deleting_the_workout_gives_its_steps_back(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    alone_id = await add_user(session_factory, "b@example.com")
    await tools.log_daily_activity(user_id, 13_536)
    saved = (await _fitboxing(tools, user_id, 2_100))["saved"]

    day = (await tools.delete_exercise(user_id, saved["id"]))["day"]
    alone = (await tools.log_daily_activity(alone_id, 13_536))["day"]

    assert day["steps_in_training"] == 0
    assert day["steps_for_daily_living"] == 13_536
    assert day["spent"] == alone["spent"]


async def test_more_training_steps_than_the_day_leaves_daily_living_at_zero(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    await tools.log_daily_activity(user_id, 1_500)

    day = (await _fitboxing(tools, user_id, 2_100))["day"]

    assert day["steps_for_daily_living"] == 0
    assert "2100" in day["steps_warning"]
    # No steps beyond the base, so daily living is the sedentary 1.2 × 1700.
    assert day["spent"]["daily_living_kcal"] == 2040


# ------------------------------------------------- update_meal: swap a food
async def test_a_food_is_swapped_for_a_new_one_with_the_same_name(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    chicken = {
        "name": "Carne de kebab de pollo",
        "protein_g": 25,
        "fat_g": 10,
        "carbohydrates_g": 2,
    }
    saved = (
        await tools.log_meal(
            user_id,
            [
                food(**chicken, quantity=180, kcal=198),
                food(name="Pan de pita", kcal=165, protein_g=5, fat_g=1, carbohydrates_g=33),
            ],
        )
    )["saved"]

    result = await tools.update_meal(
        user_id,
        saved["id"],
        remove_item_names=["Carne de kebab de pollo"],
        add_items=[
            food(
                name="Carne de kebab de pollo",
                quantity=90,
                kcal=99,
                protein_g=12.5,
                fat_g=5,
                carbohydrates_g=1,
            ),
            food(
                name="Carne de kebab de ternera",
                quantity=90,
                kcal=200,
                protein_g=14,
                fat_g=16,
                carbohydrates_g=0,
            ),
        ],
    )

    assert result["saved"]["items"] == [
        "Pan de pita (350.0 g, 165 kcal)",
        "Carne de kebab de pollo (90.0 g, 99 kcal)",
        "Carne de kebab de ternera (90.0 g, 200 kcal)",
    ]


# --------------------------------------------------------------------- oauth
async def test_a_refresh_token_used_up_by_a_parallel_refresh_is_a_clean_invalid_grant(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    # Two refreshes at once: both load the token, the first rotates it away and
    # the second must hear invalid_grant, not a server error.
    from mcp.server.auth.provider import RefreshToken, TokenError
    from mcp.shared.auth import OAuthClientInformationFull

    from app.connector.oauth import NutriTrackOAuthProvider

    provider = NutriTrackOAuthProvider(
        build_settings(public_url=PUBLIC_URL), lambda: session_factory
    )
    client = OAuthClientInformationFull(client_id="claude", redirect_uris=[REDIRECT_URI])
    gone = RefreshToken(token="already-rotated", client_id="claude", scopes=[])

    with pytest.raises(TokenError) as raised:
        await provider.exchange_refresh_token(client, gone, [])

    assert raised.value.error == "invalid_grant"


# --------------------------------------------------------------------- retries
SOUP = [food(name="Caldo", kcal=420), food(name="Pollo", quantity=200)]


async def _age(
    factory: async_sessionmaker[AsyncSession], model: type[Meal] | type[Exercise], age: timedelta
) -> None:
    """Make everything saved so far look saved that long ago."""
    async with factory() as session:
        await session.execute(update(model).values(created_at=utc_now() - age))
        await session.commit()


async def _soup(tools: NutritionTools, user_id: UUID, when: str, **extra: Any) -> dict[str, Any]:
    return await tools.log_recipe(
        user_id, "Sopa de pollo", grams=Decimal("317"), when=when, **extra
    )


@pytest.fixture
async def soup_eater(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> UUID:
    user_id = await add_user(session_factory, "sopa@example.com")
    # 1.300 g so that 317 g gives figures with more decimals than are stored.
    await tools.save_recipe(
        user_id, "Sopa de pollo", Decimal("4"), SOUP, cooked_weight_g=Decimal("1300")
    )
    return user_id


async def test_two_equal_plates_a_minute_apart_are_both_saved(
    tools: NutritionTools, soup_eater: UUID
) -> None:
    # The real case: three plates, the last two noted one right after the other.
    await _soup(tools, soup_eater, "13:51")
    second = await _soup(tools, soup_eater, "14:05")
    third = await _soup(tools, soup_eater, "14:06")

    assert "already_saved" not in second
    assert "already_saved" not in third
    assert len(third["day"]["meals"]) == 3


async def test_the_same_plate_sent_again_a_minute_later_is_saved(
    tools: NutritionTools,
    session_factory: async_sessionmaker[AsyncSession],
    soup_eater: UUID,
) -> None:
    await _soup(tools, soup_eater, "14:05")
    await _age(session_factory, Meal, timedelta(minutes=1))
    again = await _soup(tools, soup_eater, "14:05")

    assert "already_saved" not in again
    assert len(again["day"]["meals"]) == 2


async def test_a_repeated_request_id_saves_one_recipe_however_late(
    tools: NutritionTools,
    session_factory: async_sessionmaker[AsyncSession],
    soup_eater: UUID,
) -> None:
    first = await _soup(tools, soup_eater, "14:05", request_id="plato-1")
    await _age(session_factory, Meal, timedelta(hours=2))
    # allow_duplicate is for the guess by content; the key is not a guess.
    again = await _soup(tools, soup_eater, "14:05", request_id="plato-1", allow_duplicate=True)

    assert "already_saved" not in first
    assert again["already_saved"] is True
    assert again["discarded_because"] == "same_request_id"
    assert "NO se ha guardado" in again["note"]
    assert again["saved"]["id"] == first["saved"]["id"]
    assert len(again["day"]["meals"]) == 1


async def test_different_request_ids_are_never_taken_for_a_retry(
    tools: NutritionTools, soup_eater: UUID
) -> None:
    await _soup(tools, soup_eater, "14:05", request_id="plato-1")
    second = await _soup(tools, soup_eater, "14:05", request_id="plato-2")

    assert "already_saved" not in second
    assert len(second["day"]["meals"]) == 2


async def test_a_request_id_reused_for_something_else_is_an_error(
    tools: NutritionTools, soup_eater: UUID
) -> None:
    await _soup(tools, soup_eater, "14:05", request_id="plato-1")

    with pytest.raises(ToolInputError, match="ya se usó"):
        await tools.log_meal(soup_eater, [food()], when="14:05", request_id="plato-1")
    with pytest.raises(ToolInputError, match="ya se usó"):
        await _soup(tools, soup_eater, "2026-11-11T14:05", request_id="plato-1")


async def test_two_people_can_use_the_same_request_id(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    for email in ("a@example.com", "b@example.com"):
        user_id = await add_user(session_factory, email)
        saved = await tools.log_meal(user_id, [food()], when="13:00", request_id="uno")
        assert "already_saved" not in saved


async def test_a_meal_repeated_within_seconds_is_dropped_out_loud_and_can_be_forced(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    first = await tools.log_meal(user_id, [food()], when="13:00")
    again = await tools.log_meal(user_id, [food()], when="13:00")

    assert "already_saved" not in first
    assert again["already_saved"] is True
    assert again["discarded_because"] == "same_content_seconds_ago"
    assert "allow_duplicate=true" in again["note"]
    assert again["saved"]["id"] == first["saved"]["id"]
    assert len(again["day"]["meals"]) == 1

    forced = await tools.log_meal(user_id, [food()], when="13:00", allow_duplicate=True)
    assert "already_saved" not in forced
    assert len(forced["day"]["meals"]) == 2


async def test_the_same_food_at_another_time_is_a_second_meal(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    await tools.log_meal(user_id, [food(**COFFEE)], when="07:00")
    later = await tools.log_meal(user_id, [food(**COFFEE)], when="07:01")
    other = await tools.log_meal(user_id, [food(**COFFEE, quantity=200)], when="07:01")

    assert "already_saved" not in later
    assert "already_saved" not in other
    assert len(other["day"]["meals"]) == 3


async def test_workouts_follow_the_same_rules(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    async def row(**extra: Any) -> dict[str, Any]:
        return await tools.log_exercise(
            user_id, "Remo", 10, ExerciseIntensity.HIGH, calories=100, when="11:00", **extra
        )

    await row(request_id="serie-1")
    retried = await row(request_id="serie-1")
    assert retried["discarded_because"] == "same_request_id"
    assert len(retried["day"]["exercises"]) == 1
    with pytest.raises(ToolInputError, match="ya se usó"):
        await tools.log_exercise(
            user_id, "Pesas", 30, ExerciseIntensity.HIGH, when="11:00", request_id="serie-1"
        )

    assert len((await row(request_id="serie-2"))["day"]["exercises"]) == 2
    assert (await row())["discarded_because"] == "same_content_seconds_ago"
    assert len((await row(allow_duplicate=True))["day"]["exercises"]) == 3
    await _age(session_factory, Exercise, timedelta(minutes=1))
    assert len((await row())["day"]["exercises"]) == 4


async def test_a_retry_that_arrives_with_the_first_call_still_saves_one(
    tools: NutritionTools,
    session_factory: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Both calls look before either has saved: the second finds nothing, hits the
    # unique index and has to start over.
    user_id = await add_user(session_factory, "a@example.com")
    first = await tools.log_meal(user_id, [food()], when="13:00", request_id="uno")
    look = MealService.find_by_request
    looks = 0

    async def too_early(self: MealService, user: User, request_id: str) -> Meal | None:
        nonlocal looks
        looks += 1
        return None if looks == 1 else await look(self, user, request_id)

    monkeypatch.setattr(MealService, "find_by_request", too_early)
    again = await tools.log_meal(user_id, [food()], when="13:00", request_id="uno")

    assert looks == 2
    assert again["saved"]["id"] == first["saved"]["id"]
    assert len(again["day"]["meals"]) == 1


# ---------------------------------------------------------------------- weight
async def test_a_weigh_in_replaces_that_mornings_and_shows_in_the_day_and_week(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    await tools.log_weight(user_id, Decimal("108.10"), when="2026-11-09T07:00")
    await tools.log_weight(user_id, Decimal("107.90"), when="07:00")
    result = await tools.log_weight(user_id, Decimal("107.20"), when="07:10", notes="en ayunas")

    assert result["saved"] == {
        "id": result["saved"]["id"],
        "date": "2026-11-12",
        "time": "07:10",
        "weight_kg": 107.2,
    }
    assert result["replaced_previous"] is True
    assert result["trend"]["readings"] == 2
    assert (await tools.read_day(user_id))["weight_kg"] == 107.2
    week = await tools.read_range(user_id, week="esta")
    assert week["weight"] == {"first_kg": 108.1, "last_kg": 107.2, "change_kg": -0.9}
    assert week["days"][0]["weight_kg"] == 108.1


async def test_an_impossible_weight_is_refused(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    with pytest.raises(ToolInputError, match="peso"):
        await tools.log_weight(user_id, Decimal("1072"))


# ------------------------------------------------------------ times in tools
async def test_a_meal_at_an_hour_still_to_come_is_refused_unless_planned(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    with pytest.raises(ToolInputError, match="planned=true"):
        await tools.log_meal(user_id, [food()], when="21:00")
    planned = await tools.log_meal(user_id, [food()], when="21:00", planned=True)

    assert planned["day"]["date"] == "2026-11-12"
    assert planned["saved"]["type"] == "cena"
    assert (await tools.read_day(user_id, "ayer"))["meals"] == []


async def test_other_tools_refuse_an_hour_still_to_come(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    await tools.save_recipe(user_id, "Café con nata", Decimal("1"), CREAM_COFFEE)

    with pytest.raises(ToolInputError, match="todavía no han llegado"):
        await tools.log_recipe(user_id, "Café con nata", servings=Decimal("1"), when="20:00")
    with pytest.raises(ToolInputError, match="todavía no han llegado"):
        await tools.log_exercise(user_id, "Correr", 30, ExerciseIntensity.HIGH, when="19:00")
    with pytest.raises(ToolInputError, match="todavía no han llegado"):
        await tools.log_weight(user_id, Decimal("107"), when="20:00")
    with pytest.raises(ToolInputError, match="todavía no han llegado"):
        await tools.log_sleep(user_id, "23:00", "20:00")

    day = await tools.read_day(user_id, "ayer")
    assert day["meals"] == [] and day["exercises"] == [] and day["weight_kg"] is None


async def test_a_coffee_at_four_is_a_snack(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    saved = await tools.log_meal(user_id, [food(**COFFEE)], when="2026-11-11T16:00")

    assert saved["saved"]["type"] == "tentempié"


# ---------------------------------------------------------------- sleep detail
# Mi Fitness on 20/11, moved to a night that ends on the test's day.
WATCH_NIGHT = {
    "asleep_minutes": 425,
    "light_minutes": 338,
    "deep_minutes": 87,
    "rem_minutes": None,
    "awake_count": 1,
    "awake_minutes": 13,
    "hr_avg": 70,
    "regularity_offset_min": -5,
    "device_label": "Regular",
    "source": "Redmi Watch 5",
}


async def test_what_the_watch_measured_is_kept_in_its_own_fields(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.services.sleep import SleepDetails

    user_id = await add_user(session_factory, "a@example.com")

    result = await tools.log_sleep(user_id, "23:20", "06:58", details=SleepDetails(**WATCH_NIGHT))

    night = result["day"]["night_before"]
    assert night["hours_in_bed"] == 7.63
    assert night["hours_asleep"] == 7.08
    assert night["deep_minutes"] == 87
    assert night["regularity_offset_min"] == -5
    assert night["device_label"] == "Regular"
    assert "rem_minutes" not in night  # «Sin datos» stays empty
    assert night["notes"] is None


async def test_the_week_averages_sleep_asleep_and_adds_the_awakenings(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.services.sleep import SleepDetails

    user_id = await add_user(session_factory, "a@example.com")
    await tools.log_sleep(
        user_id, "2026-11-09T23:20", "2026-11-10T06:58", details=SleepDetails(**WATCH_NIGHT)
    )
    # A night without the watch: only the time in bed is known.
    await tools.log_sleep(user_id, "2026-11-10T23:00", "2026-11-11T07:00")
    await tools.log_sleep(
        user_id,
        "2026-11-11T23:30",
        "2026-11-12T07:00",
        details=SleepDetails(asleep_minutes=400, deep_minutes=93, awake_count=2, hr_avg=66),
    )

    week = await tools.read_range(user_id, week="esta")

    rows = {row["date"]: row for row in week["days"]}
    assert rows["2026-11-10"]["sleep_hours"] == 7.08
    assert rows["2026-11-10"]["sleep_hours_in_bed"] == 7.63
    assert rows["2026-11-11"]["sleep_hours"] == 8.0
    assert week["averages"]["deep_minutes"] == 90
    assert week["averages"]["sleep_hr_avg"] == 68
    assert week["totals"]["awake_count"] == 3


async def test_a_night_that_does_not_add_up_is_refused(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.services.sleep import SleepDetails

    user_id = await add_user(session_factory, "a@example.com")

    with pytest.raises(ToolInputError, match="hr_avg"):
        await tools.log_sleep(user_id, "23:20", "06:58", details=SleepDetails(hr_avg=12))
    with pytest.raises(ToolInputError, match="tiempo en la cama"):
        await tools.log_sleep(user_id, "23:20", "06:58", details=SleepDetails(asleep_minutes=600))
    with pytest.raises(ToolInputError, match="fases"):
        await tools.log_sleep(
            user_id,
            "23:20",
            "06:58",
            details=SleepDetails(asleep_minutes=300, light_minutes=300, deep_minutes=90),
        )

    assert (await tools.read_day(user_id))["night_before"] is None


# -------------------------------------------------------------- workout detail
def _watch_19_11(**overrides: Any) -> Any:
    from app.services.exercises import ExerciseDetails

    values: dict[str, Any] = {
        "hr_avg": 129,
        "hr_max": 169,
        "zone_light_s": 482,
        "zone_intensive_s": 540,
        "zone_aerobic_s": 730,
        "zone_anaerobic_s": 402,
        "zone_vo2max_s": 900,
        "aerobic_te": Decimal("4.1"),
        "anaerobic_te": Decimal("1.7"),
        "training_load": 133,
        "recovery_hours": 35,
        "device_duration_s": 3240,
        "device_kcal_active": 563,
        "device_kcal_total": 647,
        **overrides,
    }
    return ExerciseDetails(**values)


async def test_what_the_watch_recorded_is_kept_apart_from_what_counts(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    result = await tools.log_exercise(
        user_id,
        "Fitboxing",
        49,
        ExerciseIntensity.HIGH,
        when="08:05",
        from_device=True,
        details=_watch_19_11(adjusted=True, adjust_reason="reloj parado 5 min tarde"),
        device_start="08:00",
    )

    saved = result["saved"]
    assert saved["minutes"] == 49
    # No calories passed: the watch's total counts, as a total.
    assert (saved["kcal"], saved["kcal_kind"]) == (647, "total")
    assert saved["device_duration_s"] == 3240
    assert saved["device_start"] == "08:00"
    assert saved["aerobic_te"] == 4.1
    assert saved["adjust_reason"] == "reloj parado 5 min tarde"


async def test_only_the_active_figure_counts_as_active(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    result = await tools.log_exercise(
        user_id,
        "Fitboxing",
        54,
        ExerciseIntensity.HIGH,
        when="08:00",
        details=_watch_19_11(device_kcal_total=None),
    )

    assert (result["saved"]["kcal"], result["saved"]["kcal_kind"]) == (563, "active")


async def test_a_workout_is_corrected_in_place(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.services.exercises import ExerciseDetails

    user_id = await add_user(session_factory, "a@example.com")
    saved = (
        await tools.log_exercise(
            user_id,
            "Fitboxing",
            54,
            ExerciseIntensity.HIGH,
            calories=647,
            when="08:00",
            details=_watch_19_11(),
        )
    )["saved"]

    result = await tools.update_exercise(
        user_id,
        saved["id"],
        duration_minutes=49,
        calories=600,
        details=ExerciseDetails(adjusted=True, adjust_reason="reloj parado 5 min tarde"),
        notes="clase de las 8",
    )

    updated = result["saved"]
    assert updated["id"] == saved["id"]
    assert (updated["minutes"], updated["kcal"]) == (49, 600)
    assert updated["training_load"] == 133  # untouched
    assert updated["adjusted"] is True
    assert len(result["day"]["exercises"]) == 1


async def test_a_workout_that_cannot_be_is_refused(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.services.exercises import ExerciseDetails

    user_id = await add_user(session_factory, "a@example.com")

    with pytest.raises(ToolInputError, match="hr_max"):
        await tools.log_exercise(
            user_id,
            "Correr",
            30,
            ExerciseIntensity.HIGH,
            when="08:00",
            details=ExerciseDetails(hr_avg=150, hr_max=140),
        )
    with pytest.raises(ToolInputError, match="zonas"):
        await tools.log_exercise(
            user_id,
            "Correr",
            10,
            ExerciseIntensity.HIGH,
            when="08:00",
            details=ExerciseDetails(zone_aerobic_s=3600),
        )
    with pytest.raises(ToolInputError, match="anaerobic_te"):
        await tools.log_exercise(
            user_id,
            "Correr",
            30,
            ExerciseIntensity.HIGH,
            when="08:00",
            details=ExerciseDetails(anaerobic_te=Decimal("7")),
        )
    saved = (await _fitboxing(tools, user_id, None))["saved"]
    with pytest.raises(ToolInputError, match="hr_max"):
        await tools.update_exercise(
            user_id, saved["id"], details=ExerciseDetails(hr_avg=180, hr_max=170)
        )

    exercises = (await tools.read_day(user_id))["exercises"]
    assert [e["id"] for e in exercises] == [saved["id"]]
    assert "hr_avg" not in exercises[0]


async def test_the_week_adds_hard_minutes_and_training_load(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")
    for day in ("2026-11-03", "2026-11-05", "2026-11-10"):
        await tools.log_exercise(
            user_id,
            "Fitboxing",
            54,
            ExerciseIntensity.HIGH,
            when=f"{day}T08:00",
            details=_watch_19_11(),
        )

    result = await tools.read_range(user_id, "2026-11-02", "2026-11-12")

    # Anaerobic 402 s and VO2 max 900 s: 21.7 minutes a session.
    assert result["days"][1]["high_zone_minutes"] == 22
    assert result["totals"]["training_load"] == 399
    assert result["by_week"] == [
        {"week_of": "2026-11-02", "training_load": 266, "high_zone_minutes": 44, "days": 7},
        {"week_of": "2026-11-09", "training_load": 133, "high_zone_minutes": 22, "days": 4},
    ]


# ---------------------------------------------------------------- food source
CREAM = {
    "name": "Nata líquida 38 %",
    "quantity": 40,
    "unit": "g",
    "kcal": 145,
    "protein_g": 0.8,
    "fat_g": 15.2,
    "carbohydrates_g": 1.2,
}


async def test_each_food_says_where_its_figures_came_from(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.models.enums import FoodSource

    user_id = await add_user(session_factory, "a@example.com")
    await tools.save_recipe(user_id, "Café con nata", Decimal("1"), CREAM_COFFEE)

    await tools.log_meal(
        user_id,
        [
            FoodItem(
                **{
                    **food(**CREAM).__dict__,
                    "source": FoodSource.LABEL,
                    "brand": "Central Lechera Asturiana",
                }
            ),
            FoodItem(
                **{
                    **food(
                        name="Pan", kcal=255, protein_g=8, fat_g=2, carbohydrates_g=50, quantity=100
                    ).__dict__,
                    "source": FoodSource.ESTIMATED,
                }
            ),
        ],
        when="08:00",
    )
    day = (await tools.log_recipe(user_id, "Café con nata", servings=Decimal("1"), when="10:00"))[
        "day"
    ]
    # A food logged before anyone asked where it came from.
    day = (await tools.log_meal(user_id, [food(**COFFEE)], when="11:00"))["day"]

    # 145 + 255 + 255 + 60 = 715 kcal.
    assert day["kcal_by_source"] == {
        "estimated": 35.7,
        "recipe": 35.7,
        "label": 20.3,
        "unknown": 8.4,
    }
    assert day["meals"][0]["items"][0] == (
        "Nata líquida 38 % (40.0 g, 145 kcal; Central Lechera Asturiana, etiqueta)"
    )
    week = await tools.read_range(user_id, week="esta")
    assert week["kcal_by_source"] == day["kcal_by_source"]


async def test_a_packet_read_once_is_found_again_per_hundred_grams(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.models.enums import FoodSource

    user_id = await add_user(session_factory, "a@example.com")
    other_id = await add_user(session_factory, "b@example.com")
    label = FoodItem(
        **{**food(**CREAM).__dict__, "source": FoodSource.LABEL, "brand": "Central Lechera"}
    )
    await tools.log_meal(user_id, [label], when="07:00")
    # The same packet again, read with a slightly different figure: the latest wins.
    again = FoodItem(**{**label.__dict__, "kcal": Decimal("146"), "kcal_per_100g": Decimal("365")})
    await tools.log_meal(user_id, [again], when="10:00")
    # Weighed foods are not packets.
    await tools.log_meal(
        user_id, [FoodItem(**{**food().__dict__, "source": FoodSource.WEIGHED})], when="13:00"
    )

    found = (await tools.find_product(user_id, "nata central"))["products"]

    assert found == [
        {
            "name": "Nata líquida 38 %",
            "brand": "Central Lechera",
            "per_100": "g",
            "kcal": 365.0,
            "protein_g": 2.0,
            "fat_g": 38.0,
            "carbohydrates_g": 3.0,
            "alcohol_g": None,
        }
    ]
    assert (await tools.find_product(user_id, "lentejas"))["products"] == []
    assert (await tools.find_product(other_id, "nata"))["products"] == []


async def test_a_swapped_food_keeps_its_source_on_update(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.models.enums import FoodSource

    user_id = await add_user(session_factory, "a@example.com")
    labelled = FoodItem(**{**food(**CREAM).__dict__, "source": FoodSource.LABEL})
    saved = (await tools.log_meal(user_id, [labelled, food()], when="08:00"))["saved"]

    result = await tools.update_meal(user_id, saved["id"], when="08:10")

    assert result["day"]["kcal_by_source"] == {"unknown": 74.3, "label": 25.7}


# -------------------------------------------------------------------- events
async def test_an_incident_lands_on_the_day_it_happened(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.models.enums import EventType

    user_id = await add_user(session_factory, "a@example.com")

    cramp = await tools.log_event(
        user_id,
        EventType.CALAMBRE,
        when="2026-11-10T04:36",
        body_part="gemelo",
        notes="me despertó y no volví a dormirme",
        severity=4,
    )
    waking = await tools.log_event(
        user_id,
        EventType.DESPERTAR_NOCTURNO,
        when="03:30",
        day="2026-11-11",
        notes="al baño; me costó volver a dormirme",
    )
    undated = await tools.log_event(user_id, EventType.DOLOR, day="ayer", body_part="rodilla")

    assert cramp["day"]["date"] == "2026-11-10"
    assert cramp["saved"]["time"] == "04:36"
    assert cramp["saved"]["type"] == "calambre"
    assert waking["day"]["date"] == "2026-11-11"
    assert undated["saved"]["time"] is None
    assert [e["type"] for e in undated["day"]["events"]] == ["despertar_nocturno", "dolor"]

    week = await tools.read_range(user_id, week="esta")
    assert week["events_by_type"] == {"calambre": 1, "despertar_nocturno": 1, "dolor": 1}

    gone = await tools.delete_event(user_id, cramp["saved"]["id"])
    assert gone["day"]["events"] == []


async def test_an_incident_that_cannot_be_is_refused(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.models.enums import EventType

    user_id = await add_user(session_factory, "a@example.com")
    other_id = await add_user(session_factory, "b@example.com")

    with pytest.raises(ToolInputError, match="severity"):
        await tools.log_event(user_id, EventType.DOLOR, severity=9)
    with pytest.raises(ToolInputError, match="todavía no han llegado"):
        await tools.log_event(user_id, EventType.CALAMBRE, when="23:00")
    saved = await tools.log_event(user_id, EventType.OTRO, notes="mareo")
    with pytest.raises(ToolInputError, match="ninguna incidencia"):
        await tools.delete_event(other_id, saved["saved"]["id"])


# ---------------------------------------------------------- body composition
async def test_what_the_scale_says_beside_the_weight_is_kept(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.services.weights import BodyComposition

    user_id = await add_user(session_factory, "a@example.com")
    await tools.log_weight(
        user_id,
        Decimal("108.10"),
        when="2026-11-09T07:00",
        composition=BodyComposition(body_fat_pct=Decimal("34.0"), muscle_kg=Decimal("67.20")),
    )
    # A morning on the old scale: weight only.
    await tools.log_weight(user_id, Decimal("107.80"), when="2026-11-10T07:00")

    result = await tools.log_weight(
        user_id,
        Decimal("107.20"),
        when="07:05",
        composition=BodyComposition(
            body_fat_pct=Decimal("33.4"),
            muscle_kg=Decimal("67.50"),
            water_pct=Decimal("48.9"),
            visceral_fat=Decimal("15"),
            bmr_kcal=2030,
            source="Healthkeep",
        ),
    )

    assert result["saved"]["body_fat_pct"] == 33.4
    assert result["saved"]["source"] == "Healthkeep"
    day = await tools.read_day(user_id)
    assert day["body_composition"]["bmr_kcal"] == 2030
    assert (await tools.read_day(user_id, "2026-11-10"))["body_composition"] == {}
    week = await tools.read_range(user_id, week="esta")
    assert week["body_fat_pct"] == {"first": 34.0, "last": 33.4, "change": -0.6}
    assert week["muscle_kg"] == {"first": 67.2, "last": 67.5, "change": 0.3}


async def test_a_body_composition_that_cannot_be_is_refused(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.services.weights import BodyComposition

    user_id = await add_user(session_factory, "a@example.com")

    with pytest.raises(ToolInputError, match="body_fat_pct"):
        await tools.log_weight(
            user_id, Decimal("107"), composition=BodyComposition(body_fat_pct=Decimal("90"))
        )
    with pytest.raises(ToolInputError, match="muscle_kg"):
        await tools.log_weight(
            user_id, Decimal("70"), composition=BodyComposition(muscle_kg=Decimal("80"))
        )
    assert (await tools.read_day(user_id))["weight_kg"] is None


FITDAYS = {
    "source": "Fitdays",
    "bmi": Decimal("34.6"),
    "body_fat_pct": Decimal("36.1"),
    "fat_mass_kg": Decimal("38.20"),
    "fat_free_mass_kg": Decimal("67.70"),
    "muscle_kg": Decimal("63.40"),
    "muscle_pct": Decimal("59.9"),
    "skeletal_muscle_pct": Decimal("43.9"),
    "bone_mass_kg": Decimal("3.50"),
    "protein_pct": Decimal("14.6"),
    "protein_mass_kg": Decimal("15.50"),
    "water_pct": Decimal("46.0"),
    "water_mass_kg": Decimal("48.70"),
    "subcutaneous_fat_pct": Decimal("23.4"),
    "visceral_fat": Decimal("18.4"),
    "bmr_kcal": 1967,
    "body_age": 57,
    "recommended_weight_kg": Decimal("77.80"),
}


async def test_everything_fitdays_shows_is_kept_and_read_back(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.models.enums import ScaleMode
    from app.services.weights import BodyComposition

    user_id = await add_user(session_factory, "a@example.com")
    result = await tools.log_weight(
        user_id,
        Decimal("105.90"),
        when="06:31",
        composition=BodyComposition(**FITDAYS, scale_mode=ScaleMode.NORMAL),  # type: ignore[arg-type]
    )

    expected = {
        name: (float(value) if isinstance(value, Decimal) else value)
        for name, value in FITDAYS.items()
    } | {"scale_mode": "normal"}
    assert {name: result["saved"][name] for name in expected} == expected
    day = await tools.read_day(user_id)
    assert day["body_composition"] == expected
    row = (await tools.read_range(user_id, week="esta"))["days"][-1]
    assert row["date"] == "2026-11-12"
    assert {name: row[name] for name in expected if name != "source"} == {
        name: value for name, value in expected.items() if name != "source"
    }


async def test_fat_and_muscle_change_only_within_one_scale_mode(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.models.enums import ScaleMode
    from app.services.weights import BodyComposition

    user_id = await add_user(session_factory, "a@example.com")

    async def weigh(day: str, fat: str, mass: str, muscle: str, mode: ScaleMode) -> None:
        await tools.log_weight(
            user_id,
            Decimal("105"),
            when=f"{day}T07:00",
            composition=BodyComposition(
                body_fat_pct=Decimal(fat),
                fat_mass_kg=Decimal(mass),
                muscle_kg=Decimal(muscle),
                scale_mode=mode,
            ),
        )

    await weigh("2026-11-09", "23.9", "25.10", "74.90", ScaleMode.ATHLETE)
    await weigh("2026-11-11", "36.0", "37.90", "63.20", ScaleMode.NORMAL)

    mixed = await tools.read_range(user_id, week="esta")
    for name in ("body_fat_pct", "fat_mass_kg", "muscle_kg"):
        assert mixed[name]["change"] is None
        assert "athlete" in mixed[name]["change_note"]
    assert mixed["fat_mass_kg"]["first"] == 25.1
    assert mixed["fat_mass_kg"]["last"] == 37.9

    await weigh("2026-11-09", "36.4", "38.30", "63.00", ScaleMode.NORMAL)
    same = await tools.read_range(user_id, week="esta")
    assert same["fat_mass_kg"] == {"first": 38.3, "last": 37.9, "change": -0.4}
    assert same["muscle_kg"]["change"] == 0.2


async def test_fitdays_figures_that_cannot_be_are_refused(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    from app.services.weights import BodyComposition

    user_id = await add_user(session_factory, "a@example.com")
    for wrong in (
        BodyComposition(bmi=Decimal("9.9")),
        BodyComposition(bmi=Decimal("80.1")),
        BodyComposition(muscle_pct=Decimal("0.5")),
        BodyComposition(subcutaneous_fat_pct=Decimal("91")),
        BodyComposition(bone_mass_kg=Decimal("0.4")),
        BodyComposition(recommended_weight_kg=Decimal("251")),
        BodyComposition(body_age=9),
        BodyComposition(body_age=101),
    ):
        name = next(key for key, value in vars(wrong).items() if value is not None)
        with pytest.raises(ToolInputError, match=name):
            await tools.log_weight(user_id, Decimal("105"), composition=wrong)
    assert (await tools.read_day(user_id))["weight_kg"] is None


# --------------------------------------------------------------------- water
async def test_water_adds_up_by_madrid_day(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    await tools.log_water(user_id, 500, when="2026-11-11T09:00")
    # 00:30 in Madrid on the 12th is still the 11th in UTC: it belongs to the 12th.
    await tools.log_water(user_id, 250, when="2026-11-12T00:30")
    day = (await tools.log_water(user_id, 330, when="11:00"))["day"]

    assert day["water_ml"] == 580
    assert [entry["time"] for entry in day["water"]] == ["00:30", "11:00"]
    week = await tools.read_range(user_id, week="esta")
    assert week["totals"]["water_ml"] == 1080
    assert week["averages"]["water_ml"] == 540

    gone = await tools.delete_water(user_id, day["water"][0]["id"])
    assert gone["day"]["water_ml"] == 330


async def test_an_impossible_amount_of_water_is_refused(
    tools: NutritionTools, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    user_id = await add_user(session_factory, "a@example.com")

    with pytest.raises(ToolInputError, match="ml"):
        await tools.log_water(user_id, 0)
    with pytest.raises(ToolInputError, match="todavía no han llegado"):
        await tools.log_water(user_id, 250, when="22:00")
    assert (await tools.read_day(user_id))["water_ml"] is None
