"""MCP connector: an assistant such as Claude records food, training and steps.

The assistant does the looking — the plate in a photo, the numbers in a
fitness app screenshot — and this server only files what it sends.
"""

from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.applications import Starlette

from app.connector.oauth import NutriTrackOAuthProvider
from app.connector.tools import FoodItem, NutritionTools, ToolInputError
from app.core.config import Settings
from app.models.enums import (
    CaloriesKind,
    EventType,
    ExerciseIntensity,
    FoodSource,
    MealType,
    ScaleMode,
    SleepQuality,
)
from app.services.exercises import ExerciseDetails
from app.services.sleep import SleepDetails
from app.services.weights import BodyComposition

INSTRUCTIONS = """\
Conector de NutriTrack, el diario de comida, ejercicio, pasos y sueño de la persona, con sus
recetas habituales.

COMIDA (foto del plato, de la etiqueta o una descripción):
1. Identifica cada alimento y estima la cantidad comparándola con lo que haya en el encuadre
   (plato, cubiertos, mano). Las medidas de aquí: caña 200 ml, tercio 330, copa de vino 150.
2. Calcula kcal, proteínas, grasas, hidratos y alcohol de cada alimento. Las kcal tienen que
   cuadrar con 4/4/9 y 7 por gramo de alcohol: si no cuadran, la herramienta no guarda nada.
3. Llama a `log_meal` SIN preguntar antes. Si no te dicen la hora, no la pongas: se usa la de
   ahora. «HH:MM» es siempre hoy; para otro día pon «AAAA-MM-DDTHH:MM» («la cena de anoche»
   → la fecha de ayer). Una hora que aún no ha llegado da error, salvo que sea una comida
   planificada: entonces planned=true. Si no te dicen qué comida es, no pongas meal_type: se
   deduce de la hora (desayuno hasta 11:30, comida hasta 15:30, tentempié hasta 19:30, cena
   después, y tentempié de 00:00 a 05:00).
   En cada alimento pon source: label si lo lees de la etiqueta (con brand y kcal_per_100g),
   weighed si está pesado y las kcal son de tabla, estimated si es a ojo o por la foto. Los de
   etiqueta se guardan como producto: antes de leer otra vez una etiqueta conocida, busca con
   `find_product`. get_day da kcal_by_source, el % de kcal de cada origen.
4. Contesta en una o dos líneas: qué has guardado, sus kcal y lo que queda del día. Menciona solo
   los supuestos que cambien mucho la cifra (el aceite, la salsa, el tamaño de la ración).

EJERCICIO Y PASOS (captura de Google Fit, del reloj, o una descripción):
- `log_daily_activity` con los pasos del día (y distancia y kcal de la app si salen). Sustituye
  lo que hubiera ese día, así que una captura posterior corrige la anterior.
- `log_exercise` por cada entrenamiento (gimnasio, bici, correr, nadar, pádel…), con
  from_device=true si sale de la app. Las cifras del reloj van en watch (FC, zonas, efecto,
  carga, recuperación, hora de inicio, duración grabada y kcal activas y totales).
  duration_minutes y calories son lo que cuenta: si se arrancó o paró el reloj tarde, pon la
  duración real, adjusted=true y adjust_reason. Para corregir uno ya guardado,
  `update_exercise`; no lo borres. Si la app
  muestra dos cifras, pasa la total con calories_kind="total" o la activa con
  calories_kind="active"; no confundas una con otra. Si el reloj da los pasos de la sesión,
  pásalos en steps; la app los descuenta de los del día. En log_daily_activity pon siempre el
  total del reloj tal cual, sin restar nada.
- NO registres los paseos como ejercicio cuando hay pasos: los pasos ya los cuentan.
- Antes de registrar desde una captura, mira con `get_day` lo que ya hay ese día para no
  duplicar un entrenamiento.

SUEÑO (captura del reloj o «me acosté a las…»):
- `log_sleep` con la hora a la que se durmió y a la que despertó. La noche cuenta para el día en
  que termina y sustituye a la que hubiera para esa mañana. quality solo si la persona la dice.
- Lo que dé el reloj va en sus campos, no en notes: asleep_minutes (el tiempo dormido, «Hora»
  en Mi Fitness), light/deep/rem_minutes (rem null si dice «Sin datos»), awake_count,
  awake_minutes, hr_avg, regularity_offset_min (negativo = se durmió antes de lo habitual),
  device_label («Buena», «Regular»…) y source («Redmi Watch 5»). En notes, solo lo demás.

PESO (foto de la báscula o «peso 107,2»):
- `log_weight` con los kilos. Uno por día: otro el mismo día sustituye al anterior. Si no dicen
  la hora, no la pongas. Si es la báscula de bioimpedancia (Healthkeep), pasa también grasa,
  músculo, agua, grasa visceral, basal y source; no las pongas en notes.
- Si es la báscula Fitdays, pasa todos los campos que salgan en la captura; no pongas en notes
  lo que tenga campo. Pon siempre scale_mode («Modo atleta» = athlete, si no normal): la grasa
  y el músculo de un modo no se comparan con los del otro.
- Comenta la tendencia (trend_kg, change_7_days_kg), no la cifra suelta: el peso de un día
  sube y baja con el agua, y la grasa de bioimpedancia todavía más.

AGUA: `log_water` con los ml de cada vaso o botella (vaso 250, botella pequeña 500). Solo el
agua; lo demás que se beba va en log_meal.

INCIDENCIAS (un calambre, despertarse de noche, un dolor, un síntoma):
- `log_event` con type, la hora si la dice (o el día) y lo que cuente en notes. Si se despertó
  por algo, la incidencia va en log_event, no en las notas del sueño.

RECETAS (platos que se repiten: «guarda mi pollo al curry»):
- `save_recipe` con los ingredientes EN CRUDO, sus kcal y macros, y cuántas raciones salen.
  Si la persona pesa el plato ya hecho, pon cooked_weight_g: solo así se puede apuntar en gramos.
  Guardar con el mismo nombre sustituye la receta.
- Al comer un plato guardado, `log_recipe` con el nombre y servings o grams. No recalcules nada:
  la app reparte las cifras. Lo que se coma aparte (pan, postre) va en extra_items.
- Antes de estimar un plato desde cero, si te suena a algo habitual, mira `list_recipes`.
- Un hábito fijo en varios días (el café de las 7 y las 10 de lunes a viernes) va en UNA
  llamada a `log_recipe_batch`, no en una por comida. Guarda antes el hábito como receta.

REINTENTOS Y REPETICIONES: en `log_meal`, `log_recipe` y `log_exercise` pasa siempre un
request_id nuevo y único por registro (un UUID, por ejemplo). Si una llamada da error de red o
de servidor («Bad Gateway», timeout), puede que sí se guardara: repítela con el MISMO
request_id y no se duplicará. Repetir plato es normal: cada plato es un registro, con su propio
request_id. Si la respuesta trae already_saved=true, esa llamada NO ha guardado nada: lee note
y, si era otro de verdad, repítela con un request_id nuevo (o con allow_duplicate=true si no
usas request_id).

CORREGIR: `get_day` da los ids. Para cambiar la hora, el tipo, la nota o los alimentos de una
comida usa `update_meal`, y para un entrenamiento `update_exercise` (las dos conservan la id).

VARIOS DÍAS: para comparar semanas o ver una tendencia usa `get_range` (una fila por día, con
totales y medias), no un `get_day` por día.

DÍAS INCOMPLETOS: un día pasado sin comida y cena apuntadas, o con menos de 3 comidas, cuenta
como incompleto y no tiene balance (balance_kcal null): es un hueco, no un déficit. Si la
persona dice que un día está completo o que le faltan cosas, márcalo con `set_day_status`.
Las medias de comida y balance de `get_range` solo usan los días completos.

El balance es una estimación. Un día que no ha terminado no tiene déficit todavía: habla de lo
que queda por comer (remaining_kcal), no de déficit. No des consejos médicos ni dietas.
"""


class Food(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=180, description="En español")]
    quantity: Annotated[float, Field(gt=0, le=100_000)]
    unit: Annotated[str, Field(min_length=1, max_length=32, description="g, ml, unidad…")]
    kcal: Annotated[float, Field(ge=0, le=20_000)]
    protein_g: Annotated[float, Field(ge=0, le=5_000)]
    fat_g: Annotated[float, Field(ge=0, le=5_000)]
    carbohydrates_g: Annotated[float, Field(ge=0, le=5_000)]
    alcohol_g: Annotated[float, Field(ge=0, le=5_000)] = 0
    source: Annotated[
        Literal["label", "weighed", "estimated"] | None,
        Field(
            description=(
                "De dónde salen las cifras: label (etiqueta), weighed (pesado, kcal de tabla) "
                "o estimated (a ojo o por foto)."
            )
        ),
    ] = None
    brand: Annotated[str | None, Field(max_length=120, description="Marca, si la hay.")] = None
    kcal_per_100g: Annotated[
        float | None, Field(ge=0, le=900, description="De la etiqueta, si sale.")
    ] = None


class Watch(BaseModel):
    """Lo que grabó el reloj en la sesión, tal cual (nombres de Mi Fitness)."""

    hr_avg: Annotated[int | None, Field(description="FC media (30–230).")] = None
    hr_max: int | None = None
    zone_light_s: Annotated[int | None, Field(description="Segundos en «Ligero».")] = None
    zone_intensive_s: Annotated[int | None, Field(description="Segundos en «Intensivo».")] = None
    zone_aerobic_s: Annotated[int | None, Field(description="Segundos en «Aeróbico».")] = None
    zone_anaerobic_s: Annotated[int | None, Field(description="Segundos en «Anaeróbico».")] = None
    zone_vo2max_s: Annotated[int | None, Field(description="Segundos en «VO2 max».")] = None
    aerobic_te: Annotated[float | None, Field(description="Efecto aeróbico (0–5).")] = None
    anaerobic_te: Annotated[float | None, Field(description="Efecto anaeróbico (0–5).")] = None
    training_load: Annotated[int | None, Field(description="Carga (TL).")] = None
    recovery_hours: int | None = None
    device_start: Annotated[
        str | None, Field(description="Hora a la que arrancó el reloj, «HH:MM».")
    ] = None
    device_duration_s: Annotated[int | None, Field(description="Lo que grabó, en s.")] = None
    device_kcal_active: Annotated[int | None, Field(description="Kcal activas del reloj.")] = None
    device_kcal_total: Annotated[int | None, Field(description="Kcal totales del reloj.")] = None


def _workout_details(
    watch: Watch | None,
    distance_km: float | None,
    adjusted: bool | None,
    adjust_reason: str | None,
) -> ExerciseDetails:
    data = watch.model_dump(exclude={"device_start"}) if watch is not None else {}
    for name in ("aerobic_te", "anaerobic_te"):
        if data.get(name) is not None:
            data[name] = Decimal(str(data[name])).quantize(Decimal("0.1"))
    return ExerciseDetails(
        **data,
        distance_km=_decimal(distance_km) if distance_km is not None else None,
        adjusted=adjusted,
        adjust_reason=(adjust_reason or "").strip() or None,
    )


WatchField = Annotated[Watch | None, Field(description="Cifras del reloj tal cual, si las hay.")]
DistanceKm = Annotated[float | None, Field(description="Bici, correr… en km.")]
Adjusted = Annotated[
    bool | None,
    Field(description="True si la duración o las kcal que pasas no son las del reloj."),
]
AdjustReason = Annotated[
    str | None, Field(max_length=200, description="Por qué: «reloj parado 5 min tarde».")
]


MealKind = Literal["breakfast", "lunch", "dinner", "snack"]
Intensity = Literal["low", "moderate", "high", "very_high"]
When = Annotated[
    str | None,
    Field(
        description=(
            "Hora local: «HH:MM» (siempre hoy) o «AAAA-MM-DDTHH:MM» (otro día). "
            "Omítela si fue ahora. Una hora que aún no ha llegado da error."
        )
    ),
]
Day = Annotated[str | None, Field(description="«AAAA-MM-DD», «hoy» o «ayer». Por defecto hoy.")]
Planned = Annotated[
    bool,
    Field(description="True solo para una comida planificada, con hora que aún no ha llegado."),
]
RequestId = Annotated[
    str | None,
    Field(
        max_length=100,
        description=(
            "Clave única de este registro (un UUID). Al reintentar tras un error, repite la "
            "misma: solo se guarda una vez. Otro plato u otra sesión lleva otra clave."
        ),
    ),
]
AllowDuplicate = Annotated[
    bool,
    Field(
        description=(
            "Sin request_id, guarda aunque haya uno igual de hace unos segundos. No anula un "
            "request_id repetido."
        )
    ),
]


def _decimal(value: float) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def _food_item(food: Food) -> FoodItem:
    return FoodItem(
        name=food.name.strip(),
        quantity=_decimal(food.quantity),
        unit=food.unit.strip(),
        kcal=_decimal(food.kcal),
        protein_g=_decimal(food.protein_g),
        fat_g=_decimal(food.fat_g),
        carbohydrates_g=_decimal(food.carbohydrates_g),
        alcohol_g=_decimal(food.alcohol_g),
        source=FoodSource(food.source) if food.source else None,
        brand=(food.brand or "").strip() or None,
        kcal_per_100g=_decimal(food.kcal_per_100g) if food.kcal_per_100g is not None else None,
    )


def _user_id() -> UUID:
    token = get_access_token()
    if token is None or token.subject is None:
        raise ToolError("No autorizado: vuelve a conectar NutriTrack en Claude.")
    return UUID(token.subject)


async def _run[T](call: Awaitable[T]) -> T:
    try:
        return await call
    except ToolInputError as error:
        raise ToolError(str(error)) from None


def build_connector(
    settings: Settings,
    session_factory: Callable[[], async_sessionmaker[AsyncSession]],
    redis_client: Redis | None,
) -> tuple[MCPServer[Any], Starlette, NutriTrackOAuthProvider]:
    base = settings.public_url.rstrip("/")
    provider = NutriTrackOAuthProvider(settings, session_factory)
    tools = NutritionTools(settings, session_factory, redis_client)

    server: MCPServer[Any] = MCPServer(
        name="NutriTrack",
        instructions=INSTRUCTIONS,
        auth_server_provider=provider,
        auth=AuthSettings(
            issuer_url=base,
            resource_server_url=f"{base}/mcp",
            client_registration_options=ClientRegistrationOptions(enabled=True),
            revocation_options=RevocationOptions(enabled=True),
            validate_token_resource=False,
        ),
    )

    @server.tool(annotations=ToolAnnotations(destructiveHint=False))
    async def log_meal(
        items: Annotated[list[Food], Field(min_length=1, max_length=40)],
        when: When = None,
        meal_type: Annotated[
            MealKind | None,
            Field(description="Solo si la persona lo dice; si no, se deduce de la hora."),
        ] = None,
        notes: Annotated[str | None, Field(max_length=2000)] = None,
        planned: Planned = False,
        request_id: RequestId = None,
        allow_duplicate: AllowDuplicate = False,
    ) -> dict[str, Any]:
        """Guarda una comida con sus alimentos y devuelve cómo va el día.

        Cada alimento lleva su cantidad, kcal y macros, que tienen que cuadrar entre sí.
        """
        return await _run(
            tools.log_meal(
                _user_id(),
                [_food_item(food) for food in items],
                when=when,
                meal_type=MealType(meal_type) if meal_type else None,
                notes=notes,
                planned=planned,
                request_id=request_id,
                allow_duplicate=allow_duplicate,
            )
        )

    @server.tool(annotations=ToolAnnotations(destructiveHint=False))
    async def log_exercise(
        activity: Annotated[
            str, Field(min_length=1, max_length=120, description="En español: correr, pesas…")
        ],
        duration_minutes: Annotated[
            int, Field(gt=0, le=1440, description="Lo que duró de verdad la sesión.")
        ],
        intensity: Intensity,
        calories: Annotated[
            float | None,
            Field(description="Las kcal que cuentan. Sin ellas se usan las del reloj (watch)."),
        ] = None,
        when: When = None,
        from_device: Annotated[
            bool, Field(description="True si lo lees de una app o reloj.")
        ] = False,
        notes: Annotated[str | None, Field(max_length=2000)] = None,
        calories_kind: Annotated[
            Literal["total", "active"] | None,
            Field(
                description=(
                    "Qué cifra es calories: «total» (con el reposo de esos minutos) o «active» "
                    "(solo lo que sumó el esfuerzo). Por defecto total."
                )
            ),
        ] = None,
        steps: Annotated[
            int | None,
            Field(
                ge=0,
                le=200_000,
                description="Pasos durante la sesión, si el reloj los da. Se descuentan del día.",
            ),
        ] = None,
        watch: WatchField = None,
        distance_km: DistanceKm = None,
        adjusted: Adjusted = None,
        adjust_reason: AdjustReason = None,
        request_id: RequestId = None,
        allow_duplicate: AllowDuplicate = False,
    ) -> dict[str, Any]:
        """Guarda un entrenamiento. Sin calories ni reloj, el gasto se estima por METs y el peso.

        duration_minutes y calories son lo que cuenta; watch guarda lo que grabó el reloj. Si
        se arrancó o paró tarde, pon la duración real, adjusted=true y el motivo. Sin calories
        se usa watch.device_kcal_total (o la activa). Los pasos de la sesión van en steps; la
        app los descuenta de los del día.
        Ejemplo (19/11, reloj parado 5 min tarde): activity="Fitboxing", duration_minutes=49,
        intensity="high", from_device=true, steps=2100, adjusted=true,
        adjust_reason="reloj parado 5 min tarde", watch={"hr_avg": 129, "hr_max": 169,
        "zone_light_s": 482, "zone_intensive_s": 540, "zone_aerobic_s": 730,
        "zone_anaerobic_s": 402, "zone_vo2max_s": 900, "aerobic_te": 4.1, "anaerobic_te": 1.7,
        "training_load": 133, "recovery_hours": 35, "device_start": "08:00",
        "device_duration_s": 3240, "device_kcal_active": 563, "device_kcal_total": 647}.
        """
        return await _run(
            tools.log_exercise(
                _user_id(),
                activity.strip(),
                duration_minutes,
                ExerciseIntensity(intensity),
                calories=calories,
                when=when,
                notes=notes,
                from_device=from_device,
                calories_kind=CaloriesKind(calories_kind) if calories_kind else None,
                steps=steps,
                details=_workout_details(watch, distance_km, adjusted, adjust_reason),
                device_start=watch.device_start if watch is not None else None,
                request_id=request_id,
                allow_duplicate=allow_duplicate,
            )
        )

    @server.tool(annotations=ToolAnnotations(destructiveHint=False, idempotentHint=True))
    async def update_exercise(
        exercise_id: Annotated[str, Field(description="La id, sale de get_day.")],
        activity: Annotated[str | None, Field(max_length=120)] = None,
        duration_minutes: Annotated[int | None, Field(gt=0, le=1440)] = None,
        intensity: Intensity | None = None,
        calories: float | None = None,
        calories_kind: Literal["total", "active"] | None = None,
        when: Annotated[
            str | None,
            Field(description="«HH:MM» la deja en el mismo día; «AAAA-MM-DDTHH:MM» la mueve."),
        ] = None,
        notes: Annotated[
            str | None, Field(max_length=2000, description="Nueva nota; «» la borra.")
        ] = None,
        steps: Annotated[int | None, Field(ge=0, le=200_000)] = None,
        watch: Annotated[
            Watch | None, Field(description="Solo los campos del reloj que cambian.")
        ] = None,
        distance_km: DistanceKm = None,
        adjusted: Adjusted = None,
        adjust_reason: AdjustReason = None,
    ) -> dict[str, Any]:
        """Cambia un entrenamiento ya guardado sin borrarlo: misma id, solo cambia lo que pases.

        Si algo no cuadra no cambia nada. Si cambia de día, devuelve también el anterior.
        Ejemplo: update_exercise(exercise_id="…", duration_minutes=50, adjusted=true,
        adjust_reason="arranqué el reloj 4 min tarde").
        """
        return await _run(
            tools.update_exercise(
                _user_id(),
                exercise_id,
                activity=activity,
                duration_minutes=duration_minutes,
                intensity=ExerciseIntensity(intensity) if intensity else None,
                calories=calories,
                calories_kind=CaloriesKind(calories_kind) if calories_kind else None,
                when=when,
                notes=notes,
                steps=steps,
                details=_workout_details(watch, distance_km, adjusted, adjust_reason),
                device_start=watch.device_start if watch is not None else None,
            )
        )

    @server.tool(annotations=ToolAnnotations(destructiveHint=False, idempotentHint=True))
    async def log_daily_activity(
        steps: Annotated[int, Field(ge=0, le=200_000)],
        day: Day = None,
        distance_km: Annotated[float | None, Field(ge=0, le=500)] = None,
        device_kcal: Annotated[
            float | None,
            Field(ge=0, le=20_000, description="Las kcal que dé la app, solo como referencia."),
        ] = None,
    ) -> dict[str, Any]:
        """Guarda los pasos de un día, sustituyendo los que hubiera.

        Pasa el total del reloj tal cual, entrenos incluidos: los pasos que un ejercicio
        trae en steps se descuentan solos. Con pasos, el gasto de la vida diaria se calcula con
        ellos en lugar del nivel de actividad del perfil.
        Ejemplo: log_daily_activity(steps=13536, day="hoy", distance_km=9.8).
        """
        return await _run(
            tools.log_daily_activity(
                _user_id(), steps, day=day, distance_km=distance_km, device_kcal=device_kcal
            )
        )

    @server.tool(annotations=ToolAnnotations(destructiveHint=False, idempotentHint=True))
    async def log_sleep(
        fell_asleep: Annotated[
            str, Field(description="Hora local a la que se durmió: «HH:MM» o «AAAA-MM-DDTHH:MM».")
        ],
        woke_up: Annotated[
            str,
            Field(description="Hora local a la que despertó: «HH:MM» (hoy) o completa."),
        ],
        quality: Annotated[
            Literal["poor", "fair", "good", "very_good"] | None,
            Field(description="Solo si la persona dice qué tal durmió."),
        ] = None,
        notes: Annotated[str | None, Field(max_length=2000)] = None,
        asleep_minutes: Annotated[
            int | None, Field(description="Tiempo dormido según el reloj, en minutos.")
        ] = None,
        light_minutes: int | None = None,
        deep_minutes: int | None = None,
        rem_minutes: Annotated[
            int | None, Field(description="null si el reloj dice «Sin datos».")
        ] = None,
        awake_count: Annotated[int | None, Field(description="Veces despierto.")] = None,
        awake_minutes: int | None = None,
        hr_avg: Annotated[int | None, Field(description="FC media durmiendo (30–230).")] = None,
        regularity_offset_min: Annotated[
            int | None,
            Field(description="Minutos respecto a la hora media de dormirse; negativo = antes."),
        ] = None,
        device_label: Annotated[
            str | None, Field(max_length=40, description="Valoración del reloj: «Buena»…")
        ] = None,
        source: Annotated[str | None, Field(max_length=60, description="«Redmi Watch 5»")] = None,
    ) -> dict[str, Any]:
        """Guarda una noche de sueño, sustituyendo la que hubiera para esa mañana.

        Las horas dan el tiempo en la cama; asleep_minutes, el tiempo dormido.
        Ejemplo (Mi Fitness, 20/11): fell_asleep="23:20", woke_up="06:58", asleep_minutes=425,
        light_minutes=338, deep_minutes=87, rem_minutes=null, awake_count=1, awake_minutes=13,
        hr_avg=70, regularity_offset_min=-5, device_label="Regular", source="Redmi Watch 5".
        """
        return await _run(
            tools.log_sleep(
                _user_id(),
                fell_asleep,
                woke_up,
                quality=SleepQuality(quality) if quality else None,
                notes=notes,
                details=SleepDetails(
                    asleep_minutes=asleep_minutes,
                    light_minutes=light_minutes,
                    deep_minutes=deep_minutes,
                    rem_minutes=rem_minutes,
                    awake_count=awake_count,
                    awake_minutes=awake_minutes,
                    hr_avg=hr_avg,
                    regularity_offset_min=regularity_offset_min,
                    device_label=(device_label or "").strip() or None,
                    source=(source or "").strip() or None,
                ),
            )
        )

    @server.tool(annotations=ToolAnnotations(destructiveHint=False))
    async def log_event(
        type: Literal["calambre", "despertar_nocturno", "dolor", "sintoma", "otro"],
        when: Annotated[
            str | None,
            Field(description="«HH:MM» (hoy, o del día que pases en day) o «AAAA-MM-DDTHH:MM»."),
        ] = None,
        notes: Annotated[str | None, Field(max_length=2000)] = None,
        severity: Annotated[int | None, Field(description="De 1 (leve) a 5 (fuerte).")] = None,
        body_part: Annotated[
            str | None, Field(max_length=80, description="«gemelo izquierdo»…")
        ] = None,
        day: Annotated[
            str | None, Field(description="«AAAA-MM-DD», «hoy» o «ayer», si no hay hora.")
        ] = None,
    ) -> dict[str, Any]:
        """Apunta una incidencia del día: calambre, despertar nocturno, dolor, síntoma u otro.

        get_day las lista y get_range las cuenta por tipo.
        Ejemplo: log_event(type="calambre", when="2026-11-17T04:36", body_part="gemelo",
        notes="me despertó y no volví a dormirme").
        """
        return await _run(
            tools.log_event(
                _user_id(),
                EventType(type),
                when=when,
                notes=notes,
                severity=severity,
                body_part=body_part,
                day=day,
            )
        )

    @server.tool(annotations=ToolAnnotations(destructiveHint=False))
    async def log_water(
        ml: Annotated[int, Field(description="Mililitros: vaso 250, botella pequeña 500.")],
        when: When = None,
    ) -> dict[str, Any]:
        """Apunta agua bebida. get_day da el total del día y get_range la media.

        Ejemplo: log_water(ml=500) o log_water(ml=250, when="11:30").
        """
        return await _run(tools.log_water(_user_id(), ml, when=when))

    @server.tool(annotations=ToolAnnotations(destructiveHint=True))
    async def delete_water(water_id: str) -> dict[str, Any]:
        """Borra un agua apuntada por error (el id sale de get_day)."""
        return await _run(tools.delete_water(_user_id(), water_id))

    @server.tool(annotations=ToolAnnotations(destructiveHint=True))
    async def delete_event(event_id: str) -> dict[str, Any]:
        """Borra una incidencia (el id sale de get_day)."""
        return await _run(tools.delete_event(_user_id(), event_id))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    async def find_product(
        query: Annotated[str, Field(min_length=1, max_length=120, description="Nombre o marca.")],
    ) -> dict[str, Any]:
        """Busca productos ya leídos de una etiqueta, con kcal y macros por 100 g (o ml).

        Se guardan solos al registrar un alimento con source="label". Para apuntar uno,
        escala sus cifras a la cantidad comida y pásalo con source="label".
        Ejemplo: find_product(query="nata central lechera").
        """
        return await _run(tools.find_product(_user_id(), query))

    @server.tool(annotations=ToolAnnotations(destructiveHint=False, idempotentHint=True))
    async def log_weight(
        weight_kg: Annotated[float, Field(ge=25, le=350, description="Kilos de la báscula.")],
        when: When = None,
        notes: Annotated[str | None, Field(max_length=500)] = None,
        body_fat_pct: Annotated[float | None, Field(description="% de grasa.")] = None,
        muscle_kg: Annotated[float | None, Field(description="Masa muscular, kg.")] = None,
        water_pct: Annotated[float | None, Field(description="% de agua.")] = None,
        visceral_fat: Annotated[float | None, Field(description="Grasa visceral (nivel).")] = None,
        bmr_kcal: Annotated[int | None, Field(description="Metabolismo basal de la báscula.")] = (
            None
        ),
        source: Annotated[
            str | None, Field(max_length=60, description="«Fitdays», «Healthkeep»")
        ] = None,
        bmi: Annotated[float | None, Field(description="«IMC».")] = None,
        fat_mass_kg: Annotated[float | None, Field(description="«Masa grasa», kg.")] = None,
        fat_free_mass_kg: Annotated[
            float | None,
            Field(
                description="«Peso corporal sin grasa» (en la versión antigua, «Pérdida de "
                "grasa»), kg."
            ),
        ] = None,
        muscle_pct: Annotated[
            float | None, Field(description="«Ritmo muscular» o «Frecuencia muscular», %.")
        ] = None,
        skeletal_muscle_pct: Annotated[
            float | None, Field(description="«Músculo esquelético», %.")
        ] = None,
        bone_mass_kg: Annotated[
            float | None, Field(description="«Masa ósea» o «Masa esquelética», kg.")
        ] = None,
        protein_pct: Annotated[float | None, Field(description="«Proteína», %.")] = None,
        protein_mass_kg: Annotated[float | None, Field(description="«Masa proteica», kg.")] = (
            None
        ),
        water_mass_kg: Annotated[float | None, Field(description="«Peso del agua», kg.")] = None,
        subcutaneous_fat_pct: Annotated[
            float | None, Field(description="«Grasa subcutánea», %.")
        ] = None,
        body_age: Annotated[
            int | None, Field(description="«Edad del cuerpo» o «Edad corporal», años.")
        ] = None,
        recommended_weight_kg: Annotated[
            float | None, Field(description="«Peso objetivo recomendado», kg.")
        ] = None,
        scale_mode: Annotated[
            Literal["normal", "athlete"] | None,
            Field(description="«Modo atleta» = athlete; si no, normal."),
        ] = None,
    ) -> dict[str, Any]:
        """Guarda un pesaje y devuelve la tendencia. Uno por día: otro ese día lo sustituye.

        Si la báscula da composición corporal, pásala; solo se guarda lo que venga.
        Con la báscula Fitdays, pasa todos los campos que salgan en la captura (cada uno
        lleva en su descripción el nombre que usa Fitdays) y scale_mode; en notes, solo lo
        que no tenga campo.
        get_day y get_range muestran el peso y la composición de cada día.
        Ejemplo: log_weight(weight_kg=105.9, when="06:31", source="Fitdays",
        scale_mode="normal", bmi=34.6, body_fat_pct=36.1, fat_mass_kg=38.2,
        fat_free_mass_kg=67.7, muscle_kg=63.4, muscle_pct=59.9, skeletal_muscle_pct=43.9,
        bone_mass_kg=3.5, protein_pct=14.6, protein_mass_kg=15.5, water_pct=46.0,
        water_mass_kg=48.7, subcutaneous_fat_pct=23.4, visceral_fat=18.4, bmr_kcal=1967,
        body_age=57, recommended_weight_kg=77.8).
        """

        def tenth(value: float | None) -> Decimal | None:
            return Decimal(str(value)).quantize(Decimal("0.1")) if value is not None else None

        def hundredth(value: float | None) -> Decimal | None:
            return Decimal(str(value)).quantize(Decimal("0.01")) if value is not None else None

        return await _run(
            tools.log_weight(
                _user_id(),
                _decimal(weight_kg),
                when=when,
                notes=notes,
                composition=BodyComposition(
                    body_fat_pct=tenth(body_fat_pct),
                    muscle_kg=_decimal(muscle_kg) if muscle_kg is not None else None,
                    water_pct=tenth(water_pct),
                    visceral_fat=tenth(visceral_fat),
                    bmr_kcal=bmr_kcal,
                    source=(source or "").strip() or None,
                    bmi=tenth(bmi),
                    fat_mass_kg=hundredth(fat_mass_kg),
                    fat_free_mass_kg=hundredth(fat_free_mass_kg),
                    muscle_pct=tenth(muscle_pct),
                    skeletal_muscle_pct=tenth(skeletal_muscle_pct),
                    bone_mass_kg=hundredth(bone_mass_kg),
                    protein_pct=tenth(protein_pct),
                    protein_mass_kg=hundredth(protein_mass_kg),
                    water_mass_kg=hundredth(water_mass_kg),
                    subcutaneous_fat_pct=tenth(subcutaneous_fat_pct),
                    body_age=body_age,
                    recommended_weight_kg=hundredth(recommended_weight_kg),
                    scale_mode=ScaleMode(scale_mode) if scale_mode else None,
                ),
            )
        )

    @server.tool(annotations=ToolAnnotations(destructiveHint=False, idempotentHint=True))
    async def save_recipe(
        name: Annotated[str, Field(min_length=1, max_length=180)],
        servings: Annotated[float, Field(gt=0, le=100, description="Raciones que salen.")],
        ingredients: Annotated[
            list[Food],
            Field(min_length=1, max_length=60, description="En crudo, con sus kcal y macros."),
        ],
        cooked_weight_g: Annotated[
            float | None,
            Field(gt=0, le=100_000, description="Peso del plato ya hecho, si se ha pesado."),
        ] = None,
        notes: Annotated[str | None, Field(max_length=2000)] = None,
    ) -> dict[str, Any]:
        """Guarda un plato habitual (sustituye el del mismo nombre) y da sus cifras por ración."""
        return await _run(
            tools.save_recipe(
                _user_id(),
                name,
                _decimal(servings),
                [_food_item(food) for food in ingredients],
                cooked_weight_g=_decimal(cooked_weight_g) if cooked_weight_g else None,
                notes=notes,
            )
        )

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    async def list_recipes(
        query: Annotated[str | None, Field(description="Parte del nombre, opcional.")] = None,
    ) -> dict[str, Any]:
        """Los platos guardados, con cifras por ración, por 100 g y sus ingredientes."""
        return await _run(tools.list_recipes(_user_id(), query))

    @server.tool(annotations=ToolAnnotations(destructiveHint=False))
    async def log_recipe(
        name: Annotated[str, Field(min_length=1, max_length=180, description="Nombre o parte.")],
        servings: Annotated[float | None, Field(gt=0, le=100)] = None,
        grams: Annotated[
            float | None, Field(gt=0, le=10_000, description="Solo si la receta tiene peso.")
        ] = None,
        extra_items: Annotated[
            list[Food] | None, Field(max_length=40, description="Lo comido aparte del plato.")
        ] = None,
        when: When = None,
        meal_type: Annotated[
            MealKind | None,
            Field(description="Solo si la persona lo dice; si no, se deduce de la hora."),
        ] = None,
        notes: Annotated[str | None, Field(max_length=2000)] = None,
        planned: Planned = False,
        request_id: RequestId = None,
        allow_duplicate: AllowDuplicate = False,
    ) -> dict[str, Any]:
        """Apunta una comida con una parte de un plato guardado (raciones o gramos)."""
        return await _run(
            tools.log_recipe(
                _user_id(),
                name,
                servings=_decimal(servings) if servings is not None else None,
                grams=_decimal(grams) if grams is not None else None,
                extra_items=[_food_item(food) for food in extra_items or []],
                when=when,
                meal_type=MealType(meal_type) if meal_type else None,
                notes=notes,
                planned=planned,
                request_id=request_id,
                allow_duplicate=allow_duplicate,
            )
        )

    @server.tool(annotations=ToolAnnotations(destructiveHint=True))
    async def delete_recipe(name: str) -> dict[str, Any]:
        """Borra un plato guardado. Las comidas ya apuntadas con él no cambian."""
        return await _run(tools.delete_recipe(_user_id(), name))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    async def get_day(day: Day = None) -> dict[str, Any]:
        """Lo registrado un día: comidas, ejercicios (con ids), noche anterior, pasos y balance."""
        return await _run(tools.read_day(_user_id(), day))

    @server.tool(annotations=ToolAnnotations(destructiveHint=False, idempotentHint=True))
    async def update_meal(
        meal_id: Annotated[str, Field(description="La id, sale de get_day.")],
        when: Annotated[
            str | None,
            Field(
                description=(
                    "Nueva hora: «HH:MM» la deja en el mismo día; «AAAA-MM-DDTHH:MM» la mueve "
                    "de día."
                )
            ),
        ] = None,
        meal_type: MealKind | None = None,
        notes: Annotated[
            str | None, Field(max_length=2000, description="Nueva nota; «» la borra.")
        ] = None,
        items: Annotated[
            list[Food] | None,
            Field(max_length=40, description="Sustituye la lista entera de alimentos."),
        ] = None,
        add_items: Annotated[
            list[Food] | None,
            Field(max_length=40, description="Añade alimentos sin tocar los que hay."),
        ] = None,
        remove_item_names: Annotated[
            list[str] | None,
            Field(
                max_length=40,
                description=(
                    "Quita alimentos de los que ya había, por su nombre. Se aplica antes de "
                    "add_items, así que sirve para cambiar un alimento por otro del mismo nombre."
                ),
            ),
        ] = None,
        planned: Planned = False,
    ) -> dict[str, Any]:
        """Cambia una comida ya guardada sin borrarla: misma id, solo cambia lo que pases.

        items no va con add_items ni con remove_item_names. Los alimentos nuevos tienen que
        cuadrar como en log_meal; si algo falla no cambia nada. Si cambia de día, devuelve
        también el anterior.
        Ejemplos: update_meal(meal_id="…", when="12:50") mueve la comida a las 12:50.
        update_meal(meal_id="…", remove_item_names=["Carne de kebab de pollo"],
        add_items=[{"name": "Carne de kebab de pollo", "quantity": 90, …}, …]) cambia el
        alimento por el nuevo.
        """
        return await _run(
            tools.update_meal(
                _user_id(),
                meal_id,
                when=when,
                meal_type=MealType(meal_type) if meal_type else None,
                notes=notes,
                items=[_food_item(food) for food in items] if items is not None else None,
                add_items=(
                    [_food_item(food) for food in add_items] if add_items is not None else None
                ),
                remove_item_names=remove_item_names,
                planned=planned,
            )
        )

    @server.tool(annotations=ToolAnnotations(destructiveHint=False, idempotentHint=True))
    async def set_day_status(
        day: Annotated[str, Field(description="«AAAA-MM-DD», «hoy» o «ayer».")],
        complete: Annotated[
            bool, Field(description="true si está apuntado todo lo que se comió ese día.")
        ],
        note: Annotated[
            str | None, Field(max_length=500, description="P. ej. «reconstruido de memoria».")
        ] = None,
    ) -> dict[str, Any]:
        """Marca un día como completo o incompleto. Manda sobre lo que se deduce de las comidas.

        Un día incompleto no tiene balance ni entra en las medias de comida de get_range.
        Ejemplo: set_day_status(day="2026-11-03", complete=false, note="solo los cafés").
        """
        return await _run(tools.set_day_status(_user_id(), day, complete, note))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True))
    async def get_range(
        from_day: Annotated[
            str | None, Field(description="Primer día: «AAAA-MM-DD», «hoy» o «ayer».")
        ] = None,
        to_day: Annotated[
            str | None, Field(description="Último día; por defecto hoy. Hasta 31 días.")
        ] = None,
        week: Annotated[
            str | None,
            Field(
                description=(
                    "En lugar de from_day/to_day: «esta», «pasada» o un día cualquiera de la "
                    "semana (de lunes a domingo)."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Resumen de varios días: una fila por día, totales, medias y recuentos.

        Sin el detalle de cada comida (para eso, get_day). training_kcal es lo que el entreno
        sumó al gasto. Las medias de comida y balance usan solo los días completos.
        Ejemplo: get_range(week="pasada").
        """
        return await _run(tools.read_range(_user_id(), from_day, to_day, week))

    @server.tool(annotations=ToolAnnotations(destructiveHint=False, idempotentHint=True))
    async def log_recipe_batch(
        recipe: Annotated[str, Field(min_length=1, max_length=180, description="Receta guardada.")],
        times: Annotated[
            list[str], Field(min_length=1, max_length=12, description="Horas «HH:MM».")
        ],
        servings: Annotated[float, Field(gt=0, le=100)] = 1,
        days: Annotated[
            list[str] | None, Field(max_length=62, description="Días sueltos, «AAAA-MM-DD».")
        ] = None,
        from_day: Annotated[str | None, Field(description="O un rango: primer día.")] = None,
        to_day: Annotated[str | None, Field(description="Último día; por defecto hoy.")] = None,
        weekdays: Annotated[
            list[int] | None,
            Field(max_length=7, description="Filtra los días: 1 = lunes … 7 = domingo."),
        ] = None,
        skip_if_exists: Annotated[
            bool,
            Field(description="No duplica si ya está esa receta ese día a esa hora (±30 min)."),
        ] = True,
        planned: Planned = False,
    ) -> dict[str, Any]:
        """Apunta una receta guardada a las mismas horas en varios días, en una sola llamada.

        Una comida por cada hora y día, hasta 62. Si algo falla no se guarda nada. Ejemplo:
        recipe="Café con nata", from_day="2026-11-02", to_day="2026-11-06",
        weekdays=[1,2,3,4,5], times=["07:00","10:00"] → 10 comidas.
        """
        return await _run(
            tools.log_recipe_batch(
                _user_id(),
                recipe,
                times,
                servings=_decimal(servings),
                days=days,
                start=from_day,
                end=to_day,
                weekdays=weekdays,
                skip_if_exists=skip_if_exists,
                planned=planned,
            )
        )

    @server.tool(annotations=ToolAnnotations(destructiveHint=True))
    async def delete_meal(meal_id: str) -> dict[str, Any]:
        """Borra una comida (el id sale de get_day)."""
        return await _run(tools.delete_meal(_user_id(), meal_id))

    @server.tool(annotations=ToolAnnotations(destructiveHint=True))
    async def delete_exercise(exercise_id: str) -> dict[str, Any]:
        """Borra un entrenamiento (el id sale de get_day)."""
        return await _run(tools.delete_exercise(_user_id(), exercise_id))

    host = base.split("//", 1)[1]
    app = server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[host, "localhost", "localhost:*", "127.0.0.1:*", "backend:*"],
            allowed_origins=[base, "https://claude.ai", "https://www.claude.ai"],
        ),
    )
    return server, app, provider
