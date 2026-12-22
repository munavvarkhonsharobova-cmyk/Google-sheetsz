"""Filter restricting handlers to configured Telegram admin IDs."""

from __future__ import annotations

from aiogram.filters import BaseFilter
from aiogram.types import CallbackQuery, Message

from bot.config import Settings


class AdminFilter(BaseFilter):
    """Matches only if the sender's Telegram user ID is in settings.admin_ids."""

    async def __call__(
        self,
        event: Message | CallbackQuery,
        settings: Settings,
    ) -> bool:
        user = event.from_user
        return user is not None and user.id in settings.admin_ids
