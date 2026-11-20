from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.product import Product


class ProductRepository(Protocol):
    async def get_by_key(self, user_id: UUID, name_key: str, brand_key: str) -> Product | None: ...

    async def add(self, product: Product) -> Product: ...

    async def list_for_user(self, user_id: UUID) -> list[Product]: ...


class SQLAlchemyProductRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_key(self, user_id: UUID, name_key: str, brand_key: str) -> Product | None:
        statement = select(Product).where(
            Product.user_id == user_id,
            Product.name_key == name_key,
            Product.brand_key == brand_key,
        )
        product: Product | None = await self._session.scalar(statement)
        return product

    async def add(self, product: Product) -> Product:
        self._session.add(product)
        await self._session.flush()
        return product

    async def list_for_user(self, user_id: UUID) -> list[Product]:
        statement = (
            select(Product).where(Product.user_id == user_id).order_by(Product.updated_at.desc())
        )
        return list(await self._session.scalars(statement))
