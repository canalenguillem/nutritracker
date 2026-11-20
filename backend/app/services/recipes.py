import unicodedata
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from app.models.enums import FoodSource
from app.models.recipe import Recipe, RecipeIngredient
from app.repositories.recipes import RecipeRepository
from app.services.meals import NewMealItem

TWO_PLACES = Decimal("0.01")
HUNDRED = Decimal("100")


class RecipeNotFoundError(Exception):
    def __init__(self, name: str, candidates: list[str]) -> None:
        super().__init__(name)
        self.name = name
        self.candidates = candidates


class PortionError(Exception):
    pass


@dataclass(frozen=True)
class NewRecipe:
    name: str
    servings: Decimal
    ingredients: list[NewMealItem]
    cooked_weight_g: Decimal | None = None
    notes: str | None = None


@dataclass(frozen=True)
class Nutrients:
    kcal: Decimal
    protein_g: Decimal
    fat_g: Decimal
    carbohydrates_g: Decimal
    alcohol_g: Decimal

    def scaled(self, factor: Decimal) -> "Nutrients":
        return Nutrients(
            kcal=_round(self.kcal * factor),
            protein_g=_round(self.protein_g * factor),
            fat_g=_round(self.fat_g * factor),
            carbohydrates_g=_round(self.carbohydrates_g * factor),
            alcohol_g=_round(self.alcohol_g * factor),
        )


def _round(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def name_key(name: str) -> str:
    """Fold a name so «Pollo al curry» and «pollo al CURRY» are the same dish."""
    decomposed = unicodedata.normalize("NFKD", name.strip().lower())
    without_accents = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(without_accents.split())[:180]


def totals_of(recipe: Recipe) -> Nutrients:
    ingredients = recipe.ingredients
    return Nutrients(
        kcal=_round(sum((i.kcal for i in ingredients), Decimal("0"))),
        protein_g=_round(sum((i.protein_g for i in ingredients), Decimal("0"))),
        fat_g=_round(sum((i.fat_g for i in ingredients), Decimal("0"))),
        carbohydrates_g=_round(sum((i.carbohydrates_g for i in ingredients), Decimal("0"))),
        alcohol_g=_round(sum((i.alcohol_g for i in ingredients), Decimal("0"))),
    )


def portion_of(
    recipe: Recipe, servings: Decimal | None, grams: Decimal | None
) -> tuple[NewMealItem, str]:
    """The share of the dish that was eaten, as one food, and how it was measured."""
    if (servings is None) == (grams is None):
        raise PortionError("Di cuánto se comió en raciones o en gramos, una de las dos.")

    totals = totals_of(recipe)
    if servings is not None:
        if servings <= 0:
            raise PortionError("Las raciones tienen que ser más de cero.")
        factor = servings / recipe.servings
        quantity, unit = servings, "ración" if servings == 1 else "raciones"
    else:
        assert grams is not None
        if recipe.cooked_weight_g is None:
            raise PortionError(
                f"«{recipe.name}» no tiene el peso del plato ya cocinado, y los gramos de los "
                "ingredientes son en crudo. Apúntalo en raciones, o guarda la receta con "
                "cooked_weight_g."
            )
        if grams <= 0:
            raise PortionError("Los gramos tienen que ser más de cero.")
        factor = grams / recipe.cooked_weight_g
        quantity, unit = grams, "g"

    share = totals.scaled(factor)
    item = NewMealItem(
        name=recipe.name,
        quantity=_round(quantity),
        unit=unit,
        kcal=share.kcal,
        protein_g=share.protein_g,
        fat_g=share.fat_g,
        carbohydrates_g=share.carbohydrates_g,
        alcohol_g=share.alcohol_g,
        source=FoodSource.RECIPE,
    )
    return item, unit


class RecipeService:
    def __init__(self, recipes: RecipeRepository) -> None:
        self._recipes = recipes

    async def save(self, user_id: UUID, data: NewRecipe) -> tuple[Recipe, bool]:
        """Create the dish, or replace the one already kept under that name."""
        key = name_key(data.name)
        existing = await self._recipes.get_by_key(user_id, key)
        if existing is not None:
            await self._recipes.remove(existing)

        recipe = Recipe(
            user_id=user_id,
            name=data.name.strip(),
            name_key=key,
            servings=data.servings,
            cooked_weight_g=data.cooked_weight_g,
            notes=(data.notes or "").strip() or None,
            ingredients=[
                RecipeIngredient(
                    position=position,
                    name=item.name,
                    quantity=item.quantity,
                    unit=item.unit,
                    kcal=item.kcal,
                    protein_g=item.protein_g,
                    fat_g=item.fat_g,
                    carbohydrates_g=item.carbohydrates_g,
                    alcohol_g=item.alcohol_g,
                )
                for position, item in enumerate(data.ingredients)
            ],
        )
        return await self._recipes.add(recipe), existing is not None

    async def list(self, user_id: UUID, query: str | None = None) -> list[Recipe]:
        recipes = await self._recipes.list_for_user(user_id)
        if not query or not query.strip():
            return recipes
        words = name_key(query).split()
        return [r for r in recipes if all(word in r.name_key for word in words)]

    async def find(self, user_id: UUID, name: str) -> Recipe:
        """The dish by its name, or by a part of it when only one dish matches."""
        exact = await self._recipes.get_by_key(user_id, name_key(name))
        if exact is not None:
            return exact

        matches = await self.list(user_id, name)
        if len(matches) == 1:
            return matches[0]

        candidates = matches or await self.list(user_id)
        raise RecipeNotFoundError(name, [r.name for r in candidates])

    async def delete(self, user_id: UUID, name: str) -> str:
        recipe = await self.find(user_id, name)
        await self._recipes.remove(recipe)
        return recipe.name


def per_hundred_grams(recipe: Recipe) -> Nutrients | None:
    if recipe.cooked_weight_g is None or recipe.cooked_weight_g <= 0:
        return None
    return totals_of(recipe).scaled(HUNDRED / recipe.cooked_weight_g)
