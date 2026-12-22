"""Read-only Google Sheets handlers: worksheet selection, pagination, detail view, search."""

from __future__ import annotations

from contextlib import suppress

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import Settings
from bot.db.repository import BotRepository
from bot.keyboards import (
    BTN_SEARCH,
    BTN_SHEETS,
    BTN_VIEW,
    RowsPageCB,
    RowViewCB,
    SheetSelectCB,
    cancel_kb,
    main_menu_kb,
    row_detail_kb,
    rows_list_kb,
    sheets_selector_kb,
)
from bot.models.schemas import BotPermissions, UserRecord
from bot.services.sheets import RowNotFoundError, SheetsService, SheetsServiceError
from bot.states.forms import SearchStates
from bot.utils.formatting import (
    escape_html,
    format_page_rows,
    format_row_card,
    paginate_items,
)

router = Router(name="sheets_read")


async def _resolve_active_sheet_id(
    db_user: UserRecord,
    sheets: SheetsService,
    repo: BotRepository,
) -> int:
    active = await sheets.resolve_worksheet(db_user.active_sheet_id)
    if db_user.active_sheet_id != active.sheet_id:
        await repo.set_active_sheet(db_user.user_id, active.sheet_id)
    return active.sheet_id


async def _render_rows_page(
    sheets: SheetsService,
    sheet_id: int,
    page: int,
    page_size: int,
    *,
    force_refresh: bool = False,
) -> tuple[str, object]:
    data = await sheets.get_sheet_data(sheet_id, force_refresh=force_refresh)
    page_rows, clamped_page, total_pages = paginate_items(data.rows, page, page_size)
    text = format_page_rows(
        sheet_title=data.title,
        rows=page_rows,
        page=clamped_page,
        total_pages=total_pages,
        total_rows=len(data.rows),
    )
    markup = rows_list_kb(
        sheet_id=data.sheet_id,
        rows=page_rows,
        page=clamped_page,
        total_pages=total_pages,
        show_pagination=True,
    )
    return text, markup


@router.message(Command("sheets"))
@router.message(F.text == BTN_SHEETS)
async def show_worksheets(
    message: Message,
    state: FSMContext,
    db_user: UserRecord,
    sheets: SheetsService,
) -> None:
    await state.clear()
    try:
        ws_list = await sheets.list_worksheets(force_refresh=True)
        doc_title = await sheets.get_spreadsheet_title()
    except SheetsServiceError as exc:
        await message.answer(f"⚠️ Varaqlar ro'yxatini yuklab bo'lmadi:\n<code>{escape_html(exc)}</code>")
        return

    if not ws_list:
        await message.answer("Jadvalda birorta ham varaq topilmadi.")
        return

    active_id = db_user.active_sheet_id
    if active_id is None or not any(w.sheet_id == active_id for w in ws_list):
        active_id = ws_list[0].sheet_id

    await message.answer(
        f"📗 <b>{escape_html(doc_title)}</b>\n\n"
        "Ishlash uchun varaqni tanlang:",
        reply_markup=sheets_selector_kb(ws_list, active_id),
    )


@router.callback_query(SheetSelectCB.filter())
async def select_worksheet(
    callback: CallbackQuery,
    callback_data: SheetSelectCB,
    db_user: UserRecord,
    sheets: SheetsService,
    repo: BotRepository,
) -> None:
    try:
        ws_list = await sheets.list_worksheets()
        selected = next((w for w in ws_list if w.sheet_id == callback_data.sheet_id), None)
        if selected is None:
            await callback.answer("Bu varaq topilmadi.", show_alert=True)
            return

        await repo.set_active_sheet(db_user.user_id, selected.sheet_id)
        data = await sheets.get_sheet_data(selected.sheet_id)
    except SheetsServiceError as exc:
        await callback.answer(str(exc)[:180], show_alert=True)
        return

    if callback.message:
        with suppress(TelegramBadRequest):
            await callback.message.edit_text(
                f"✅ Faol varaq tanlandi: <b>{escape_html(data.title)}</b>\n"
                f"Ustunlar: <b>{len(data.headers)}</b> ta | Yozuvlar: <b>{len(data.rows)}</b> ta",
                reply_markup=sheets_selector_kb(ws_list, selected.sheet_id),
            )
    await callback.answer(f"Tanlandi: {selected.title}")


@router.message(Command("view"))
@router.message(F.text == BTN_VIEW)
async def view_rows(
    message: Message,
    state: FSMContext,
    db_user: UserRecord,
    sheets: SheetsService,
    repo: BotRepository,
    settings: Settings,
) -> None:
    await state.clear()
    try:
        sheet_id = await _resolve_active_sheet_id(db_user, sheets, repo)
        text, markup = await _render_rows_page(
            sheets, sheet_id, page=1, page_size=settings.page_size
        )
    except SheetsServiceError as exc:
        await message.answer(f"⚠️ Ma'lumotlarni yuklab bo'lmadi:\n<code>{escape_html(exc)}</code>")
        return

    await message.answer(text, reply_markup=markup)  # type: ignore[arg-type]


@router.callback_query(RowsPageCB.filter())
async def paginate_rows(
    callback: CallbackQuery,
    callback_data: RowsPageCB,
    sheets: SheetsService,
    settings: Settings,
) -> None:
    force = bool(callback_data.refresh)
    try:
        text, markup = await _render_rows_page(
            sheets,
            sheet_id=callback_data.sheet_id,
            page=callback_data.page,
            page_size=settings.page_size,
            force_refresh=force,
        )
    except SheetsServiceError as exc:
        await callback.answer(str(exc)[:180], show_alert=True)
        return

    if callback.message:
        try:
            await callback.message.edit_text(text, reply_markup=markup)  # type: ignore[arg-type]
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                await callback.answer("✅ Ma'lumotlar dolzarb")
                return
            raise
    await callback.answer("🔄 Yangilandi" if force else None)


@router.callback_query(RowViewCB.filter())
async def view_row_detail(
    callback: CallbackQuery,
    callback_data: RowViewCB,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
) -> None:
    try:
        data, record = await sheets.get_row(callback_data.sheet_id, callback_data.row)
    except RowNotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except SheetsServiceError as exc:
        await callback.answer(str(exc)[:180], show_alert=True)
        return

    text = format_row_card(data.title, record, data.headers)
    markup = row_detail_kb(
        sheet_id=data.sheet_id,
        row_number=record.row_number,
        page=callback_data.page,
        can_edit=is_admin or perms.allow_user_edit,
        can_delete=is_admin or perms.allow_user_delete,
    )
    if callback.message:
        with suppress(TelegramBadRequest):
            await callback.message.edit_text(text, reply_markup=markup)
    await callback.answer()


@router.message(Command("search"))
@router.message(F.text == BTN_SEARCH)
async def start_search(
    message: Message,
    state: FSMContext,
    db_user: UserRecord,
    sheets: SheetsService,
    repo: BotRepository,
) -> None:
    await state.clear()
    try:
        sheet_id = await _resolve_active_sheet_id(db_user, sheets, repo)
        data = await sheets.get_sheet_data(sheet_id)
    except SheetsServiceError as exc:
        await message.answer(f"⚠️ Xatolik: <code>{escape_html(exc)}</code>")
        return

    await state.set_state(SearchStates.entering_query)
    await state.update_data(sheet_id=sheet_id, sheet_title=data.title)
    await message.answer(
        f"🔍 <b>{escape_html(data.title)}</b> varag'ida qidirish.\n\n"
        "Qidirilayotgan so'z, raqam yoki ismni kiriting:",
        reply_markup=cancel_kb(),
    )


@router.message(SearchStates.entering_query, F.text, ~F.text.startswith("/"))
async def execute_search(
    message: Message,
    state: FSMContext,
    is_admin: bool,
    sheets: SheetsService,
) -> None:
    query = (message.text or "").strip()
    if not query:
        await message.answer("Iltimos, qidirish uchun matn kiriting.")
        return

    fsm_data = await state.get_data()
    sheet_id = int(fsm_data["sheet_id"])
    await state.clear()

    try:
        data, matches = await sheets.search_rows(sheet_id, query)
    except SheetsServiceError as exc:
        await message.answer(
            f"⚠️ Qidiruvda xatolik: <code>{escape_html(exc)}</code>",
            reply_markup=main_menu_kb(is_admin=is_admin),
        )
        return

    max_shown = 15
    shown = matches[:max_shown]
    text = format_page_rows(
        sheet_title=data.title,
        rows=shown,
        page=1,
        total_pages=1,
        total_rows=len(matches),
        query=query,
    )
    if len(matches) > max_shown:
        text += f"\n\n<i>Birinchi {max_shown} ta natija ko'rsatildi. Aniqroq so'rov kiriting.</i>"

    await message.answer(
        "🔍 Qidiruv yakunlandi:",
        reply_markup=main_menu_kb(is_admin=is_admin),
    )
    if shown:
        await message.answer(
            text,
            reply_markup=rows_list_kb(
                sheet_id=data.sheet_id,
                rows=shown,
                page=1,
                total_pages=1,
                show_pagination=False,
            ),
        )
    else:
        await message.answer(text)
