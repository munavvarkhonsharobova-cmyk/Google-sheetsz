"""Lightweight per-user rate-limiting middleware."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from bot.config import Settings


class ThrottlingMiddleware(BaseMiddleware):
    """Prevents rapid spam clicks that could exhaust Telegram or Google Sheets quotas."""

    def __init__(self, rate_limit: float = 0.6, max_entries: int = 5000) -> None:
        self._rate_limit = max(0.0, rate_limit)
        self._max_entries = max_entries
        self._last_seen: dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if self._rate_limit <= 0:
            return await handler(event, data)

        user = getattr(event, "from_user", None)
        if user is None:
            return await handler(event, data)

        settings: Settings | None = data.get("settings")
        if settings is not None and user.id in settings.admin_ids:
            return await handler(event, data)

        now = time.monotonic()
        prev = self._last_seen.get(user.id)
        if prev is not None and (now - prev) < self._rate_limit:
            if isinstance(event, CallbackQuery):
                await event.answer("⏳ Biroz sekinroq bosing...", show_alert=False)
            elif isinstance(event, Message):
                await event.answer("⏳ Juda tez so'rov yuboryapsiz, bir soniya kuting.")
            return None

        self._last_seen[user.id] = now
        if len(self._last_seen) > self._max_entries:
            cutoff = now - max(60.0, self._rate_limit * 10)
            self._last_seen = {uid: ts for uid, ts in self._last_seen.items() if ts >= cutoff}

        return await handler(event, data)
