import base64
import hashlib
import json
import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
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
from app.models.base import Base
from app.models.enums import ExerciseIntensity, MealType
from app.models.user import User, UserProfile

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


def test_a_clock_time_still_to_come_was_yesterday() -> None:
    half_past_midnight = datetime(2026, 11, 12, 23, 30, tzinfo=UTC)  # 00:30 on the 13th

    moment = resolve_moment("22:00", MADRID, half_past_midnight)

    assert moment == datetime(2026, 11, 12, 22, 0, tzinfo=MADRID)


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
    assert result["saved"]["items"] == ["Pollo al curry (1.25 raciones, 778 kcal)"]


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
