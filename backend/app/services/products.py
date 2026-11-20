"""Packets read once and found again.

A food read off a label leaves its figures per 100 g behind, so the next
time the same packet turns up nobody has to read the label again.
"""

from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from app.models.enums import FoodSource
from app.models.product import Product
from app.repositories.products import ProductRepository
from app.services.meals import NewMealItem
from app.services.recipes import name_key

HUNDRED = Decimal("100")
TWO_PLACES = Decimal("0.01")
#: Units whose quantity can be scaled to 100 directly.
MEASURED_UNITS = {"g": "g", "gr": "g", "gramos": "g", "ml": "ml"}


def _round(value: Decimal) -> Decimal:
    return value.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def per_hundred_factor(item: NewMealItem) -> tuple[Decimal, str] | None:
    """What to multiply the item's figures by to get them per 100 g or ml, if anything.

    Grams and millilitres scale directly. Anything else (a unit, a slice) can
    only be scaled when the label's kcal per 100 g came along with it.
    """
    unit = MEASURED_UNITS.get(item.unit.strip().lower())
    if unit is not None and item.quantity > 0:
        return HUNDRED / item.quantity, unit
    if item.kcal_per_100g is not None and item.kcal > 0:
        return item.kcal_per_100g / item.kcal, "g"
    return None


class ProductService:
    def __init__(self, products: ProductRepository) -> None:
        self._products = products

    async def remember(self, user_id: UUID, items: list[NewMealItem]) -> list[str]:
        """Keep or refresh the packets among these foods; the names of those kept."""
        kept: list[str] = []
        for item in items:
            if item.source is not FoodSource.LABEL:
                continue
            scaling = per_hundred_factor(item)
            if scaling is None:
                continue
            factor, unit = scaling
            brand = (item.brand or "").strip() or None
            key, brand_key = name_key(item.name), name_key(brand or "")
            product = await self._products.get_by_key(user_id, key, brand_key)
            if product is None:
                product = await self._products.add(
                    Product(
                        user_id=user_id,
                        name=item.name.strip(),
                        name_key=key,
                        brand=brand,
                        brand_key=brand_key,
                        unit=unit,
                        kcal=Decimal("0"),
                        protein_g=Decimal("0"),
                        fat_g=Decimal("0"),
                        carbohydrates_g=Decimal("0"),
                    )
                )
            # The latest label wins: recipes and packets change.
            product.unit = unit
            product.kcal = (
                _round(item.kcal_per_100g)
                if item.kcal_per_100g is not None
                else _round(item.kcal * factor)
            )
            product.protein_g = _round(item.protein_g * factor)
            product.fat_g = _round(item.fat_g * factor)
            product.carbohydrates_g = _round(item.carbohydrates_g * factor)
            product.alcohol_g = _round(item.alcohol_g * factor)
            kept.append(product.name)
        return kept

    async def find(self, user_id: UUID, query: str) -> list[Product]:
        """Packets whose name or brand holds every word of the query."""
        words = name_key(query).split()
        return [
            product
            for product in await self._products.list_for_user(user_id)
            if all(word in f"{product.name_key} {product.brand_key}" for word in words)
        ]
