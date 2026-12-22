"""Export handlers: download active worksheet as styled Excel (.xlsx) or CSV (.csv)."""

from __future__ import annotations

import asyncio

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from bot.db.repository import BotRepository
from bot.keyboards import BTN_EXPORT, ExportCB, export_format_kb
from bot.models.schemas import BotPermissions, UserRecord
from bot.services.exporter import export_to_csv, export_to_xlsx
from bot.services.sheets import SheetsService, SheetsServiceError
from bot.utils.formatting import escape_html

router = Router(name="export")


@router.message(Command("export"))
@router.message(F.text == BTN_EXPORT)
async def open_export_menu(
    message: Message,
    state: FSMContext,
    db_user: UserRecord,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
    repo: BotRepository,
) -> None:
    if not (is_admin or perms.allow_user_export):
        await message.answer("🚫 Eksport qilish huquqi administrator tomonidan cheklangan.")
        return

    await state.clear()
    try:
        active = await sheets.resolve_worksheet(db_user.active_sheet_id)
        if db_user.active_sheet_id != active.sheet_id:
            await repo.set_active_sheet(db_user.user_id, active.sheet_id)
    except SheetsServiceError as exc:
        await message.answer(f"⚠️ Xatolik: <code>{escape_html(exc)}</code>")
        return

    await message.answer(
        f"📥 <b>{escape_html(active.title)}</b> varag'ini eksport qilish.\n\n"
        "Kerakli fayl formatini tanlang:",
        reply_markup=export_format_kb(active.sheet_id),
    )


@router.callback_query(ExportCB.filter())
async def generate_and_send_export(
    callback: CallbackQuery,
    callback_data: ExportCB,
    db_user: UserRecord,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
    repo: BotRepository,
) -> None:
    if not (is_admin or perms.allow_user_export):
        await callback.answer("🚫 Eksport qilish huquqi yo'q.", show_alert=True)
        return

    await callback.answer("⏳ Fayl tayyorlanmoqda...")

    try:
        data = await sheets.get_sheet_data(callback_data.sheet_id, force_refresh=True)
    except SheetsServiceError as exc:
        if callback.message:
            await callback.message.answer(f"⚠️ Yuklab olishda xatolik: <code>{escape_html(exc)}</code>")
        return

    if callback_data.fmt == "xlsx":
        exported = await asyncio.to_thread(export_to_xlsx, data)
    else:
        exported = await asyncio.to_thread(export_to_csv, data)

    doc = BufferedInputFile(file=exported.content, filename=exported.filename)
    if callback.message:
        await callback.message.answer_document(
            document=doc,
            caption=(
                f"📥 <b>{escape_html(data.title)}</b> eksporti\n"
                f"Format: <code>{callback_data.fmt.upper()}</code> | "
                f"Qatorlar: <b>{exported.row_count}</b> ta"
            ),
        )

    await repo.log_action(
        user_id=db_user.user_id,
        username=db_user.username,
        action="export",
        sheet_title=data.title,
        details=f"{callback_data.fmt.upper()} ({exported.row_count} qator)",
    )
