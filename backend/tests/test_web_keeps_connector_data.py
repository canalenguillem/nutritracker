"""Editing from the web must not wipe what the connector saved.

The connector records far more than the web forms show (the watch's
figures, where each food's numbers came from). Saving a form keeps all of it.
"""

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool
from support import build_settings

from app.connector.tools import FoodItem, NutritionTools
from app.main import create_app
from app.models.base import Base
from app.models.enums import CaloriesKind, ExerciseIntensity, FoodSource
from app.services.exercises import ExerciseDetails


@pytest.fixture
async def application() -> AsyncIterator[FastAPI]:
    application = create_app(build_settings())
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    application.state.session_factory = async_sessionmaker(engine, expire_on_commit=False)
    yield application
    await engine.dispose()


@pytest.fixture
async def client(application: FastAPI) -> AsyncIterator[AsyncClient]:
    async with AsyncClient(
        transport=ASGITransport(app=application), base_url="http://testserver"
    ) as client:
        yield client


async def sign_up(client: AsyncClient) -> tuple[dict[str, str], UUID]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "me@example.com", "display_name": "Yo", "password": "secret-password"},
    )
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    me = await client.get("/api/v1/auth/me", headers=headers)
    return headers, UUID(me.json()["id"])


def connector(application: FastAPI) -> NutritionTools:
    return NutritionTools(build_settings(), lambda: application.state.session_factory, None)


WATCH = ExerciseDetails(
    hr_avg=126,
    hr_max=168,
    zone_light_s=300,
    zone_intensive_s=600,
    zone_aerobic_s=900,
    zone_anaerobic_s=480,
    zone_vo2max_s=698,
    aerobic_te=Decimal("3.9"),
    anaerobic_te=Decimal("2.1"),
    training_load=118,
    recovery_hours=30,
    device_duration_s=3284,
    device_kcal_active=546,
    device_kcal_total=641,
    adjusted=True,
    adjust_reason="reloj parado 7 min tarde",
)


async def test_saving_the_exercise_form_keeps_the_watch_figures(
    client: AsyncClient, application: FastAPI
) -> None:
    headers, user_id = await sign_up(client)
    saved = await connector(application).log_exercise(
        user_id,
        "Fitboxing",
        47,
        ExerciseIntensity.HIGH,
        calories=546,
        calories_kind=CaloriesKind.ACTIVE,
        when="2026-11-18T08:30",
        from_device=True,
        steps=2000,
        details=WATCH,
        device_start="08:35",
    )
    exercise_id = saved["saved"]["id"]

    # Exactly what the web form sends on «Guardar cambios».
    edited = await client.patch(
        f"/api/v1/exercises/{exercise_id}",
        json={
            "activity_name": "Fitboxing",
            "duration_minutes": 48,
            "intensity": "high",
            "performed_at": "2026-11-18T07:30:00Z",
            "confirmed_calories": "546.00",
            "notes": "clase de las 8:30",
        },
        headers=headers,
    )

    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["duration_minutes"] == 48
    assert body["steps"] == 2000
    assert body["calories_kind"] == "active"
    assert body["hr_avg"] == 126 and body["hr_max"] == 168
    assert body["zone_vo2max_s"] == 698
    assert body["aerobic_te"] == "3.9"
    assert body["training_load"] == 118
    assert body["device_duration_s"] == 3284
    assert body["device_kcal_total"] == 641
    assert body["device_start"].startswith("2026-11-18T07:35:00")
    assert body["adjusted"] is True
    assert body["adjust_reason"] == "reloj parado 7 min tarde"


async def test_the_watch_figures_can_be_edited_one_by_one(
    client: AsyncClient, application: FastAPI
) -> None:
    headers, user_id = await sign_up(client)
    saved = await connector(application).log_exercise(
        user_id, "Fitboxing", 47, ExerciseIntensity.HIGH, when="2026-11-18T08:30", details=WATCH
    )
    exercise_id = saved["saved"]["id"]

    edited = await client.patch(
        f"/api/v1/exercises/{exercise_id}",
        json={"hr_max": 170, "adjusted": False, "adjust_reason": None, "calories_kind": "total"},
        headers=headers,
    )

    body = edited.json()
    assert (body["hr_max"], body["hr_avg"]) == (170, 126)
    assert (body["adjusted"], body["adjust_reason"]) == (False, None)
    assert body["calories_kind"] == "total"
    assert body["training_load"] == 118


def _label_food(**overrides: Any) -> FoodItem:
    values: dict[str, Any] = {
        "name": "Nata líquida 38 %",
        "quantity": Decimal("40"),
        "unit": "g",
        "kcal": Decimal("145"),
        "protein_g": Decimal("0.8"),
        "fat_g": Decimal("15.2"),
        "carbohydrates_g": Decimal("1.2"),
        "source": FoodSource.LABEL,
        "brand": "Central Lechera Asturiana",
        "kcal_per_100g": Decimal("362"),
        **overrides,
    }
    return FoodItem(**values)


async def test_saving_the_meal_form_keeps_where_each_food_came_from(
    client: AsyncClient, application: FastAPI
) -> None:
    headers, user_id = await sign_up(client)
    saved = await connector(application).log_meal(
        user_id,
        [
            _label_food(),
            FoodItem(
                name="Café solo",
                quantity=Decimal("1"),
                unit="unidad",
                kcal=Decimal("2"),
                protein_g=Decimal("0.3"),
                fat_g=Decimal("0"),
                carbohydrates_g=Decimal("0"),
                source=FoodSource.ESTIMATED,
            ),
        ],
        when="2026-11-18T07:00",
    )
    meal_id = saved["saved"]["id"]

    # An older page sends the items without their origin: it must not be lost.
    edited = await client.patch(
        f"/api/v1/meals/{meal_id}",
        json={
            "items": [
                {
                    "name": "Nata líquida 38 %",
                    "quantity": "45",
                    "unit": "g",
                    "kcal": "163",
                    "protein_g": "0.9",
                    "fat_g": "17.1",
                    "carbohydrates_g": "1.4",
                },
                {
                    "name": "Café solo",
                    "quantity": "1",
                    "unit": "unidad",
                    "kcal": "2",
                    "protein_g": "0.3",
                    "fat_g": "0",
                    "carbohydrates_g": "0",
                    "source": "weighed",
                },
            ]
        },
        headers=headers,
    )

    assert edited.status_code == 200, edited.text
    cream, coffee = edited.json()["items"]
    assert cream["quantity"] == "45.00"
    assert cream["source"] == "label"
    assert cream["brand"] == "Central Lechera Asturiana"
    assert cream["kcal_per_100g"] == "362.00"
    # What the form did send wins.
    assert coffee["source"] == "weighed"


# ------------------------------------------------- what the web now reads
async def test_the_web_reads_the_night_the_incidents_and_the_water(
    client: AsyncClient, application: FastAPI
) -> None:
    from app.models.enums import EventType
    from app.services.sleep import SleepDetails

    headers, user_id = await sign_up(client)
    tools = connector(application)
    await tools.log_sleep(
        user_id,
        "2026-11-17T23:20",
        "2026-11-18T06:58",
        details=SleepDetails(
            asleep_minutes=425,
            light_minutes=338,
            deep_minutes=87,
            awake_count=1,
            awake_minutes=13,
            hr_avg=70,
            regularity_offset_min=-5,
            device_label="Regular",
            source="Redmi Watch 5",
        ),
    )
    cramp = await tools.log_event(
        user_id, EventType.CALAMBRE, when="2026-11-18T04:36", body_part="gemelo", severity=3
    )
    await tools.log_water(user_id, 500, when="2026-11-18T10:00")
    await tools.log_water(user_id, 250, when="2026-11-18T12:00")

    night = await client.get("/api/v1/sleep", params={"date": "2026-11-18"}, headers=headers)
    events = await client.get("/api/v1/events", params={"date": "2026-11-18"}, headers=headers)
    water = await client.get("/api/v1/water", params={"date": "2026-11-18"}, headers=headers)

    assert night.json()["asleep_minutes"] == 425
    assert night.json()["rem_minutes"] is None
    assert night.json()["device_label"] == "Regular"
    assert [(e["type"], e["body_part"], e["severity"]) for e in events.json()] == [
        ("calambre", "gemelo", 3)
    ]
    assert water.json()["total_ml"] == 750

    deleted = await client.delete(f"/api/v1/events/{cramp['saved']['id']}", headers=headers)
    assert deleted.status_code == 204
    after = await client.get("/api/v1/events", params={"date": "2026-11-18"}, headers=headers)
    assert after.json() == []


async def test_products_are_listed_searched_corrected_and_deleted(
    client: AsyncClient, application: FastAPI
) -> None:
    headers, user_id = await sign_up(client)
    tools = connector(application)
    mustard = {
        "quantity": Decimal("15"),
        "kcal": Decimal("21.9"),
        "protein_g": Decimal("1.05"),
        "fat_g": Decimal("1.5"),
        "carbohydrates_g": Decimal("0.6"),
        "brand": "Auchan",
        "kcal_per_100g": None,
    }
    await tools.log_meal(
        user_id,
        [
            _label_food(name="Mostaza a la antigua Auchan", **mustard),
            _label_food(name="Mostaza a la antigua Auchan (1 cucharada)", **mustard),
            _label_food(),
        ],
        when="2026-11-18T13:00",
    )

    everything = await client.get("/api/v1/products", headers=headers)
    mustards = await client.get("/api/v1/products", params={"q": "mostaza"}, headers=headers)
    duplicate = next(p for p in mustards.json() if "cucharada" in p["name"])
    renamed = await client.patch(
        f"/api/v1/products/{duplicate['id']}",
        json={"name": "Mostaza a la antigua Auchan"},
        headers=headers,
    )
    deleted = await client.delete(f"/api/v1/products/{duplicate['id']}", headers=headers)
    corrected = await client.patch(
        f"/api/v1/products/{mustards.json()[0]['id']}", json={"kcal": "150"}, headers=headers
    )
    _, other_user = await sign_up_other(client)

    assert len(everything.json()) == 3
    assert mustards.json()[0]["kcal"] == "146.00"
    assert renamed.status_code == 409
    assert deleted.status_code == 204
    assert corrected.json()["kcal"] == "150.00"
    assert (await client.get("/api/v1/products", headers=other_user)).json() == []


async def sign_up_other(client: AsyncClient) -> tuple[UUID, dict[str, str]]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": "other@example.com", "display_name": "Otra", "password": "secret-password"},
    )
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    return UUID(int=0), headers


async def test_editing_a_weigh_in_on_the_web_keeps_the_scale_figures(
    client: AsyncClient, application: FastAPI
) -> None:
    from app.models.enums import ScaleMode
    from app.services.weights import BodyComposition

    headers, user_id = await sign_up(client)
    saved = await connector(application).log_weight(
        user_id,
        Decimal("105.90"),
        when="2026-11-27T06:31",
        notes="en ayunas",
        composition=BodyComposition(
            body_fat_pct=Decimal("36.1"),
            fat_mass_kg=Decimal("38.20"),
            skeletal_muscle_pct=Decimal("43.9"),
            body_age=57,
            scale_mode=ScaleMode.NORMAL,
            source="Fitdays",
        ),
    )
    entry_id = saved["saved"]["id"]

    edited = await client.patch(
        f"/api/v1/weights/{entry_id}",
        json={"weight_kg": "105.80", "bone_mass_kg": "3.50", "scale_mode": "athlete"},
        headers=headers,
    )

    assert edited.status_code == 200, edited.text
    body = edited.json()
    assert body["weight_kg"] == "105.80"
    assert body["bone_mass_kg"] == "3.50"
    assert body["scale_mode"] == "athlete"
    assert body["fat_mass_kg"] == "38.20"
    assert body["skeletal_muscle_pct"] == "43.9"
    assert body["body_age"] == 57
    assert body["source"] == "Fitdays"
    assert body["notes"] == "en ayunas"
    assert body["measured_at"].startswith("2026-11-27T05:31:00")

    cleared = await client.patch(
        f"/api/v1/weights/{entry_id}", json={"body_age": None, "notes": " "}, headers=headers
    )
    assert (cleared.json()["body_age"], cleared.json()["notes"]) == (None, None)
    assert cleared.json()["fat_mass_kg"] == "38.20"

    refused = await client.patch(
        f"/api/v1/weights/{entry_id}", json={"muscle_pct": "95"}, headers=headers
    )
    assert refused.status_code == 422
    assert (
        await client.patch(f"/api/v1/weights/{entry_id}", json={"weight_kg": None}, headers=headers)
    ).status_code == 422
