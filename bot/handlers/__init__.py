"""Router registration helper preserving exact handler priority."""

from __future__ import annotations

from aiogram import Dispatcher

from bot.handlers import admin, ai_analyze, common, export, sheets_read, sheets_write


def register_routers(dp: Dispatcher) -> None:
    """Attach all domain routers in deterministic priority order."""
    # Common (/start, /help, /cancel) first so cancel works from any FSM state
    dp.include_router(common.router)
    dp.include_router(admin.router)
    dp.include_router(sheets_write.router)
    dp.include_router(sheets_read.router)
    dp.include_router(export.router)
    # AI router last so its private-chat smart fallback never intercepts menu buttons or FSM flows
    dp.include_router(ai_analyze.router)
