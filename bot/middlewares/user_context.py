"""Middleware injecting user record, admin flag, and runtime permissions."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from bot.config import Settings
from bot.db.repository import BotRepository


class UserContextMiddleware(BaseMiddleware):
    """Registers users, enforces ban and maintenance mode, and injects domain context."""

    def __init__(self, repo: BotRepository, settings: Settings) -> None:
        self._repo = repo
        self._settings = settings

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = getattr(event, "from_user", None)
        if tg_user is None:
            return await handler(event, data)

        db_user = await self._repo.upsert_user(
            user_id=tg_user.id,
            username=tg_user.username,
            full_name=tg_user.full_name or "Foydalanuvchi",
        )
        is_admin = tg_user.id in self._settings.admin_ids
        perms = await self._repo.get_permissions()

        if db_user.is_banned and not is_admin:
            if isinstance(event, CallbackQuery):
                await event.answer("🚫 Siz botdan foydalanishdan cheklangansiz.", show_alert=True)
            elif isinstance(event, Message):
                await event.answer("🚫 Siz botdan foydalanishdan cheklangansiz.")
            return None

        if perms.maintenance_mode and not is_admin:
            if isinstance(event, CallbackQuery):
                await event.answer(
                    "🛠 Botda texnik ishlar olib borilmoqda. Birozdan so'ng urinib ko'ring.",
                    show_alert=True,
                )
            elif isinstance(event, Message):
                await event.answer(
                    "🛠 Botda texnik ishlar olib borilmoqda. Birozdan so'ng qayta urinib ko'ring."
                )
            return None

        data["db_user"] = db_user
        data["is_admin"] = is_admin
        data["perms"] = perms
        return await handler(event, data)
