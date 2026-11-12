from typing import Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.recipe import Recipe


class RecipeRepository(Protocol):
    async def add(self, recipe: Recipe) -> Recipe: ...

    async def get_by_key(self, user_id: UUID, name_key: str) -> Recipe | None: ...

    async def list_for_user(self, user_id: UUID) -> list[Recipe]: ...

    async def remove(self, recipe: Recipe) -> None: ...


class SQLAlchemyRecipeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, recipe: Recipe) -> Recipe:
        self._session.add(recipe)
        await self._session.flush()
        return recipe

    async def get_by_key(self, user_id: UUID, name_key: str) -> Recipe | None:
        # Scoped by user, so another person's dish is indistinguishable from none.
        recipe: Recipe | None = await self._session.scalar(
            select(Recipe).where(Recipe.user_id == user_id, Recipe.name_key == name_key)
        )
        return recipe

    async def list_for_user(self, user_id: UUID) -> list[Recipe]:
        statement = select(Recipe).where(Recipe.user_id == user_id).order_by(Recipe.name_key)
        return list(await self._session.scalars(statement))

    async def remove(self, recipe: Recipe) -> None:
        await self._session.delete(recipe)
        await self._session.flush()
