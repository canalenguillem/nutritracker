"""The packets read off a label, which the web lists, corrects and deletes.

The connector fills the table in; these functions belong to the web alone.
"""

from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.deps import CurrentUserDependency, SessionDependency
from app.models.product import Product
from app.services.recipes import name_key

router = APIRouter(prefix="/products", tags=["products"])

PerHundred = Field(default=None, ge=Decimal("0"), le=Decimal("900"), decimal_places=2)


class ProductResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    brand: str | None
    #: "g" or "ml": what the figures are per 100 of.
    unit: str
    kcal: Decimal
    protein_g: Decimal
    fat_g: Decimal
    carbohydrates_g: Decimal
    alcohol_g: Decimal


class ProductUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=180)
    brand: str | None = Field(default=None, max_length=120)
    unit: str | None = Field(default=None, pattern="^(g|ml)$")
    kcal: Decimal | None = PerHundred
    protein_g: Decimal | None = PerHundred
    fat_g: Decimal | None = PerHundred
    carbohydrates_g: Decimal | None = PerHundred
    alcohol_g: Decimal | None = PerHundred


@router.get("", response_model=list[ProductResponse])
async def list_products(
    user: CurrentUserDependency,
    session: SessionDependency,
    q: Annotated[str | None, Query(max_length=120)] = None,
) -> list[ProductResponse]:
    """Every packet, or those whose name or brand holds every word searched."""
    products = list(
        await session.scalars(
            select(Product).where(Product.user_id == user.id).order_by(Product.name_key)
        )
    )
    words = name_key(q or "").split()
    return [
        ProductResponse.model_validate(product)
        for product in products
        if all(word in f"{product.name_key} {product.brand_key}" for word in words)
    ]


@router.patch("/{product_id}", response_model=ProductResponse)
async def update_product(
    product_id: UUID,
    payload: ProductUpdateRequest,
    user: CurrentUserDependency,
    session: SessionDependency,
) -> ProductResponse:
    product = await _owned(session, user.id, product_id)
    sent = payload.model_fields_set
    name = payload.name.strip() if "name" in sent and payload.name else product.name
    brand = (payload.brand or "").strip() or None if "brand" in sent else product.brand

    # Checked before anything changes, so the unique index never trips mid-way.
    clash = await session.scalar(
        select(Product).where(
            Product.user_id == user.id,
            Product.name_key == name_key(name),
            Product.brand_key == name_key(brand or ""),
            Product.id != product.id,
        )
    )
    if clash is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="There is already a product with that name and brand.",
        )

    product.name, product.name_key = name, name_key(name)
    product.brand, product.brand_key = brand, name_key(brand or "")
    for field in ("unit", "kcal", "protein_g", "fat_g", "carbohydrates_g", "alcohol_g"):
        value = getattr(payload, field)
        if field in sent and value is not None:
            # Two places, as the column keeps it, so the answer matches a later read.
            setattr(
                product,
                field,
                value.quantize(Decimal("0.01")) if isinstance(value, Decimal) else value,
            )
    await session.flush()
    return ProductResponse.model_validate(product)


@router.delete("/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_product(
    product_id: UUID, user: CurrentUserDependency, session: SessionDependency
) -> None:
    await session.delete(await _owned(session, user.id, product_id))
    await session.flush()


async def _owned(session: SessionDependency, user_id: UUID, product_id: UUID) -> Product:
    product: Product | None = await session.scalar(
        select(Product).where(Product.id == product_id, Product.user_id == user_id)
    )
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="This product does not exist."
        )
    return product
