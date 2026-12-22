"""Write Google Sheets handlers: dynamic Add Row FSM, Edit Cell FSM, Delete Row confirmation."""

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
    BTN_ADD,
    BTN_SKIP,
    AddRowConfirmCB,
    RowDeleteAskCB,
    RowDeleteConfirmCB,
    RowEditColCB,
    RowEditMenuCB,
    add_row_confirm_kb,
    delete_confirm_kb,
    edit_columns_kb,
    field_input_kb,
    main_menu_kb,
    row_detail_kb,
    rows_list_kb,
)
from bot.models.schemas import BotPermissions, UserRecord
from bot.services.sheets import (
    EmptySheetHeadersError,
    RowNotFoundError,
    SheetsService,
    SheetsServiceError,
)
from bot.states.forms import AddRowStates, EditRowStates
from bot.utils.formatting import (
    escape_html,
    format_page_rows,
    format_row_card,
    paginate_items,
)

router = Router(name="sheets_write")


# ------------------------- ADD ROW FLOW -------------------------


@router.message(Command("add"))
@router.message(F.text == BTN_ADD)
async def start_add_row(
    message: Message,
    state: FSMContext,
    db_user: UserRecord,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
    repo: BotRepository,
) -> None:
    if not (is_admin or perms.allow_user_add):
        await message.answer("🚫 Hozirda yangi ma'lumot qo'shish huquqi administrator tomonidan cheklangan.")
        return

    await state.clear()
    try:
        active = await sheets.resolve_worksheet(db_user.active_sheet_id)
        if db_user.active_sheet_id != active.sheet_id:
            await repo.set_active_sheet(db_user.user_id, active.sheet_id)
        data = await sheets.get_sheet_data(active.sheet_id, force_refresh=True)
    except SheetsServiceError as exc:
        await message.answer(f"⚠️ Xatolik: <code>{escape_html(exc)}</code>")
        return

    if not data.headers:
        await message.answer(
            f"⚠️ <b>{escape_html(data.title)}</b> varag'ining 1-qatorida ustun sarlavhalari yo'q.\n"
            "Avval Google Sheets da 1-qatorga ustun nomlarini yozing yoki Admin paneldan yangi varaq yarating."
        )
        return

    await state.set_state(AddRowStates.entering_field)
    await state.update_data(
        sheet_id=data.sheet_id,
        sheet_title=data.title,
        headers=list(data.headers),
        values=[],
        step=0,
    )
    first_col = data.headers[0]
    await message.answer(
        f"➕ <b>{escape_html(data.title)}</b> varag'iga yangi qator qo'shish\n\n"
        f"<b>1/{len(data.headers)} — {escape_html(first_col)}</b> qiymatini kiriting:",
        reply_markup=field_input_kb(),
    )


@router.message(AddRowStates.entering_field, F.text, ~F.text.startswith("/"))
async def process_add_field(
    message: Message,
    state: FSMContext,
    is_admin: bool,
) -> None:
    raw_text = (message.text or "").strip()
    value = "" if raw_text == BTN_SKIP else raw_text

    fsm_data = await state.get_data()
    headers: list[str] = fsm_data["headers"]
    values: list[str] = list(fsm_data["values"])
    step: int = int(fsm_data["step"])
    sheet_title: str = str(fsm_data["sheet_title"])

    values.append(value)
    next_step = step + 1

    if next_step < len(headers):
        await state.update_data(values=values, step=next_step)
        next_col = headers[next_step]
        await message.answer(
            f"<b>{next_step + 1}/{len(headers)} — {escape_html(next_col)}</b> qiymatini kiriting:",
            reply_markup=field_input_kb(),
        )
        return

    # All columns collected — show confirmation summary
    await state.update_data(values=values, step=next_step)
    await state.set_state(AddRowStates.confirming)

    preview_lines = [
        f"📝 <b>{escape_html(sheet_title)}</b> — kiritilgan ma'lumotlarni tasdiqlang:",
        "",
    ]
    for col, val in zip(headers, values, strict=False):
        display = escape_html(val) if val else "<i>(bo'sh)</i>"
        preview_lines.append(f"• <b>{escape_html(col)}:</b> {display}")

    await message.answer(
        "Tekshirib, tasdiqlang:",
        reply_markup=main_menu_kb(is_admin=is_admin),
    )
    await message.answer(
        "\n".join(preview_lines),
        reply_markup=add_row_confirm_kb(),
    )


@router.callback_query(AddRowStates.confirming, AddRowConfirmCB.filter())
async def confirm_add_row(
    callback: CallbackQuery,
    callback_data: AddRowConfirmCB,
    state: FSMContext,
    db_user: UserRecord,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
    repo: BotRepository,
) -> None:
    if callback_data.action == "cancel":
        await state.clear()
        if callback.message:
            await callback.message.edit_text("❌ Yangi qator qo'shish bekor qilindi.")
        await callback.answer("Bekor qilindi")
        return

    if not (is_admin or perms.allow_user_add):
        await state.clear()
        await callback.answer("Qo'shish ruxsati o'chirilgan.", show_alert=True)
        return

    fsm_data = await state.get_data()
    sheet_id = int(fsm_data["sheet_id"])
    sheet_title = str(fsm_data["sheet_title"])
    values: list[str] = list(fsm_data["values"])
    await state.clear()

    try:
        updated_data = await sheets.append_row(
            sheet_id,
            values,
            allow_formulas=is_admin,
        )
    except (EmptySheetHeadersError, SheetsServiceError) as exc:
        if callback.message:
            await callback.message.edit_text(f"⚠️ Saqlashda xatolik:\n<code>{escape_html(exc)}</code>")
        await callback.answer("Xatolik yuz berdi", show_alert=True)
        return

    preview = ", ".join(v for v in values[:2] if v)[:80] or "(bo'sh)"
    await repo.log_action(
        user_id=db_user.user_id,
        username=db_user.username,
        action="add_row",
        sheet_title=sheet_title,
        details=preview,
    )

    if callback.message:
        await callback.message.edit_text(
            f"✅ Yangi qator <b>{escape_html(updated_data.title)}</b> varag'iga muvaffaqiyatli qo'shildi!\n"
            f"Jami yozuvlar soni: <b>{len(updated_data.rows)}</b> ta."
        )
    await callback.answer("Saqlandi!")


# ------------------------- EDIT CELL FLOW -------------------------


@router.callback_query(RowEditMenuCB.filter())
async def open_edit_column_picker(
    callback: CallbackQuery,
    callback_data: RowEditMenuCB,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
) -> None:
    if not (is_admin or perms.allow_user_edit):
        await callback.answer("🚫 Tahrirlash huquqi administrator tomonidan cheklangan.", show_alert=True)
        return

    try:
        data, record = await sheets.get_row(callback_data.sheet_id, callback_data.row)
    except RowNotFoundError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    except SheetsServiceError as exc:
        await callback.answer(str(exc)[:180], show_alert=True)
        return

    card = format_row_card(data.title, record, data.headers)
    if callback.message:
        with suppress(TelegramBadRequest):
            await callback.message.edit_text(
                f"{card}\n\n✏️ <b>Qaysi ustunni o'zgartirmoqchisiz?</b>",
                reply_markup=edit_columns_kb(
                    sheet_id=data.sheet_id,
                    row_number=record.row_number,
                    headers=data.headers,
                    page=callback_data.page,
                ),
            )
    await callback.answer()


@router.callback_query(RowEditColCB.filter())
async def prompt_edit_value(
    callback: CallbackQuery,
    callback_data: RowEditColCB,
    state: FSMContext,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
) -> None:
    if not (is_admin or perms.allow_user_edit):
        await callback.answer("🚫 Tahrirlash huquqi yo'q.", show_alert=True)
        return

    try:
        data, record = await sheets.get_row(callback_data.sheet_id, callback_data.row)
    except SheetsServiceError as exc:
        await callback.answer(str(exc)[:180], show_alert=True)
        return

    if callback_data.col < 1 or callback_data.col > len(data.headers):
        await callback.answer("Ustun topilmadi.", show_alert=True)
        return

    col_name = data.headers[callback_data.col - 1]
    current_val = record.values.get(col_name, "")

    await state.set_state(EditRowStates.entering_value)
    await state.update_data(
        sheet_id=data.sheet_id,
        sheet_title=data.title,
        row_number=record.row_number,
        col_index=callback_data.col,
        col_name=col_name,
        page=callback_data.page,
    )

    if callback.message:
        await callback.message.answer(
            f"✏️ <b>{escape_html(data.title)}</b> — <code>#{record.row_number}</code>-qator\n"
            f"Ustun: <b>{escape_html(col_name)}</b>\n"
            f"Hozirgi qiymat: <code>{escape_html(current_val) if current_val else '(bo`sh)'}</code>\n\n"
            "Yangi qiymatni kiriting (yoki bo'sh qoldirish uchun «O'tkazib yuborish» ni bosing):",
            reply_markup=field_input_kb(),
        )
    await callback.answer()


@router.message(EditRowStates.entering_value, F.text, ~F.text.startswith("/"))
async def save_edited_value(
    message: Message,
    state: FSMContext,
    db_user: UserRecord,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
    repo: BotRepository,
) -> None:
    if not (is_admin or perms.allow_user_edit):
        await state.clear()
        await message.answer(
            "🚫 Tahrirlash huquqi o'chirilgan.",
            reply_markup=main_menu_kb(is_admin=is_admin),
        )
        return

    raw = (message.text or "").strip()
    new_value = "" if raw == BTN_SKIP else raw

    fsm_data = await state.get_data()
    sheet_id = int(fsm_data["sheet_id"])
    sheet_title = str(fsm_data["sheet_title"])
    row_number = int(fsm_data["row_number"])
    col_index = int(fsm_data["col_index"])
    col_name = str(fsm_data["col_name"])
    page = int(fsm_data["page"])
    await state.clear()

    try:
        data, updated_record = await sheets.update_cell(
            sheet_id=sheet_id,
            row_number=row_number,
            col_index=col_index,
            new_value=new_value,
            allow_formulas=is_admin,
        )
    except SheetsServiceError as exc:
        await message.answer(
            f"⚠️ Tahrirlashda xatolik: <code>{escape_html(exc)}</code>",
            reply_markup=main_menu_kb(is_admin=is_admin),
        )
        return

    await repo.log_action(
        user_id=db_user.user_id,
        username=db_user.username,
        action="edit_row",
        sheet_title=sheet_title,
        details=f"#{row_number} [{col_name}] -> {new_value[:60]}",
    )

    await message.answer(
        f"✅ <code>#{row_number}</code>-qatordagi <b>{escape_html(col_name)}</b> yangilandi!",
        reply_markup=main_menu_kb(is_admin=is_admin),
    )
    await message.answer(
        format_row_card(data.title, updated_record, data.headers),
        reply_markup=row_detail_kb(
            sheet_id=data.sheet_id,
            row_number=updated_record.row_number,
            page=page,
            can_edit=is_admin or perms.allow_user_edit,
            can_delete=is_admin or perms.allow_user_delete,
        ),
    )


# ------------------------- DELETE ROW FLOW -------------------------


@router.callback_query(RowDeleteAskCB.filter())
async def ask_delete_row(
    callback: CallbackQuery,
    callback_data: RowDeleteAskCB,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
) -> None:
    if not (is_admin or perms.allow_user_delete):
        await callback.answer("🚫 O'chirish huquqi faqat administratorga berilgan.", show_alert=True)
        return

    try:
        data, record = await sheets.get_row(callback_data.sheet_id, callback_data.row)
    except SheetsServiceError as exc:
        await callback.answer(str(exc)[:180], show_alert=True)
        return

    card = format_row_card(data.title, record, data.headers)
    if callback.message:
        with suppress(TelegramBadRequest):
            await callback.message.edit_text(
                f"{card}\n\n⚠️ <b>Ushbu qatorni o'chirishni tasdiqlaysizmi?</b>\n"
                "Bu amalni ortga qaytarib bo'lmaydi.",
                reply_markup=delete_confirm_kb(
                    sheet_id=data.sheet_id,
                    row_number=record.row_number,
                    page=callback_data.page,
                ),
            )
    await callback.answer()


@router.callback_query(RowDeleteConfirmCB.filter())
async def confirm_delete_row(
    callback: CallbackQuery,
    callback_data: RowDeleteConfirmCB,
    db_user: UserRecord,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
    repo: BotRepository,
    settings: Settings,
) -> None:
    if not (is_admin or perms.allow_user_delete):
        await callback.answer("🚫 O'chirish huquqi yo'q.", show_alert=True)
        return

    try:
        sheet_title = await sheets.delete_row(callback_data.sheet_id, callback_data.row)
    except SheetsServiceError as exc:
        await callback.answer(str(exc)[:180], show_alert=True)
        return

    await repo.log_action(
        user_id=db_user.user_id,
        username=db_user.username,
        action="delete_row",
        sheet_title=sheet_title,
        details=f"#{callback_data.row}-qator o'chirildi",
    )

    try:
        data = await sheets.get_sheet_data(callback_data.sheet_id)
        page_rows, clamped_page, total_pages = paginate_items(
            data.rows, callback_data.page, settings.page_size
        )
        text = (
            f"🗑 <code>#{callback_data.row}</code>-qator o'chirildi.\n\n"
            + format_page_rows(
                sheet_title=data.title,
                rows=page_rows,
                page=clamped_page,
                total_pages=total_pages,
                total_rows=len(data.rows),
            )
        )
        markup = rows_list_kb(
            sheet_id=data.sheet_id,
            rows=page_rows,
            page=clamped_page,
            total_pages=total_pages,
        )
        if callback.message:
            await callback.message.edit_text(text, reply_markup=markup)
    except SheetsServiceError:
        if callback.message:
            await callback.message.edit_text(f"🗑 <code>#{callback_data.row}</code>-qator o'chirildi.")

    await callback.answer("O'chirildi!")
