"""Application entrypoint: dependency wiring, bot commands, and polling lifecycle."""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault

from bot.config import Settings, load_settings
from bot.db.repository import BotRepository
from bot.handlers import register_routers
from bot.logging_config import setup_logging
from bot.middlewares import ThrottlingMiddleware, UserContextMiddleware
from bot.services.ai_analyzer import AIAnalyzerService
from bot.services.sheets import SheetsService, SheetsServiceError

logger = logging.getLogger(__name__)


async def _configure_bot_commands(bot: Bot, settings: Settings) -> None:
    """Register slash commands menu in Telegram UI for users and admins."""
    user_commands = [
        BotCommand(command="start", description="Bosh menyu"),
        BotCommand(command="ai", description="AI tahlil (matn, rasm, ovoz, hujjat)"),
        BotCommand(command="report", description="Jadval bo'yicha AI hisobot"),
        BotCommand(command="sheets", description="Varaq tanlash"),
        BotCommand(command="view", description="Ma'lumotlarni ko'rish"),
        BotCommand(command="add", description="Yangi qator qo'shish"),
        BotCommand(command="search", description="Jadvaldan qidirish"),
        BotCommand(command="export", description="CSV / Excel eksport"),
        BotCommand(command="cancel", description="Joriy amalni bekor qilish"),
        BotCommand(command="help", description="Yordam"),
    ]
    await bot.set_my_commands(user_commands, scope=BotCommandScopeDefault())

    admin_commands = [
        *user_commands,
        BotCommand(command="admin", description="Administrator paneli"),
    ]
    for admin_id in settings.admin_ids:
        try:
            await bot.set_my_commands(
                admin_commands,
                scope=BotCommandScopeChat(chat_id=admin_id),
            )
        except Exception as exc:
            logger.debug("Admin (%s) uchun buyruqlar o'rnatilmadi: %s", admin_id, exc)


async def run_bot() -> None:
    """Initialize all services and start long-polling."""
    settings = load_settings()
    setup_logging(settings.log_level)

    logger.info("Bot ishga tushirilmoqda...")
    credentials_info = settings.load_google_credentials_info()

    repo = BotRepository(settings.database_path)
    await repo.init()

    sheets = SheetsService(
        spreadsheet_id=settings.spreadsheet_id,
        credentials_info=credentials_info,
        cache_ttl=settings.sheets_cache_ttl,
    )

    ai = AIAnalyzerService(
        provider=settings.ai_provider,
        openai_api_key=(
            settings.openai_api_key.get_secret_value()
            if settings.openai_api_key is not None
            else None
        ),
        openai_model=settings.openai_model,
        openai_transcribe_model=settings.openai_transcribe_model,
        gemini_api_key=(
            settings.gemini_api_key.get_secret_value()
            if settings.gemini_api_key is not None
            else None
        ),
        gemini_model=settings.gemini_model,
    )
    if ai.is_configured:
        logger.info("AI Tahlilchi tayyor: %s", ai.provider_label)
    else:
        logger.warning(
            "OPENAI_API_KEY yoki GEMINI_API_KEY topilmadi — AI funksiyalari kalit kiritilgach ishlaydi."
        )

    # Verify Google Sheets connectivity early so misconfigurations surface immediately
    try:
        doc_title = await sheets.get_spreadsheet_title(force_refresh=True)
        ws_list = await sheets.list_worksheets(force_refresh=True)
        logger.info(
            "Google Sheets ulandi: «%s» (%d ta varaq)",
            doc_title,
            len(ws_list),
        )
    except SheetsServiceError as exc:
        logger.error("Google Sheets tekshiruvi muvaffaqiyatsiz: %s", exc)
        await repo.close()
        raise

    bot = Bot(
        token=settings.bot_token.get_secret_value(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )

    dp = Dispatcher(storage=MemoryStorage())
    dp["settings"] = settings
    dp["repo"] = repo
    dp["sheets"] = sheets
    dp["ai"] = ai

    # Register middlewares on both messages and callback queries
    throttle = ThrottlingMiddleware(rate_limit=settings.throttle_rate)
    user_ctx = UserContextMiddleware(repo=repo, settings=settings)
    dp.message.middleware(throttle)
    dp.callback_query.middleware(throttle)
    dp.message.middleware(user_ctx)
    dp.callback_query.middleware(user_ctx)

    register_routers(dp)

    try:
        await _configure_bot_commands(bot, settings)
        await bot.delete_webhook(drop_pending_updates=True)
        logger.info("Polling boshlandi. Adminlar soni: %d", len(settings.admin_ids))
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        logger.info("Resurslar yopilmoqda...")
        await repo.close()
        await bot.session.close()


def main() -> None:
    try:
        asyncio.run(run_bot())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot to'xtatildi.")
    except Exception as exc:
        logger.critical("Bot ishga tushishida jiddiy xato: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
