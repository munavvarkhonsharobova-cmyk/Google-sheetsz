"""Admin-only panel handlers protected by router-level AdminFilter."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.config import Settings
from bot.db.repository import BotRepository
from bot.filters.admin import AdminFilter
from bot.keyboards import (
    BTN_ADMIN,
    AdminBanToggleCB,
    AdminBroadcastConfirmCB,
    AdminMenuCB,
    AdminPermCB,
    AdminSheetActionCB,
    AdminUsersPageCB,
    admin_broadcast_confirm_kb,
    admin_home_kb,
    admin_permissions_kb,
    admin_sheet_delete_confirm_kb,
    admin_sheets_kb,
    admin_users_kb,
    cancel_kb,
    main_menu_kb,
)
from bot.models.schemas import UserRecord
from bot.services.sheets import SheetsService, SheetsServiceError
from bot.states.forms import AdminBroadcastStates, CreateSheetStates
from bot.utils.formatting import escape_html, format_audit_log, paginate_items

logger = logging.getLogger(__name__)

router = Router(name="admin")
router.message.filter(AdminFilter())
router.callback_query.filter(AdminFilter())

_USERS_PAGE_SIZE = 8


async def _safe_edit(callback: CallbackQuery, text: str, reply_markup: object) -> None:
    if callback.message is None:
        return
    try:
        await callback.message.edit_text(text, reply_markup=reply_markup)  # type: ignore[arg-type]
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc).lower():
            raise


@router.message(Command("admin"))
@router.message(F.text == BTN_ADMIN)
async def open_admin_panel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "🛠 <b>Administrator paneli</b>\n\n"
        "Kerakli bo'limni tanlang:",
        reply_markup=admin_home_kb(),
    )


@router.callback_query(AdminMenuCB.filter(F.section == "home"))
async def admin_home(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _safe_edit(
        callback,
        "🛠 <b>Administrator paneli</b>\n\nKerakli bo'limni tanlang:",
        admin_home_kb(),
    )
    await callback.answer()


@router.callback_query(AdminMenuCB.filter(F.section == "stats"))
async def admin_stats(
    callback: CallbackQuery,
    repo: BotRepository,
    sheets: SheetsService,
) -> None:
    stats = await repo.get_stats()
    try:
        doc_title = await sheets.get_spreadsheet_title()
        ws_list = await sheets.list_worksheets()
        ws_lines = "\n".join(
            f"  • {escape_html(w.title)} ({w.row_count}×{w.col_count})"
            for w in ws_list[:10]
        )
        sheets_block = (
            f"📗 <b>Jadval:</b> {escape_html(doc_title)}\n"
            f"📑 <b>Varaqlar ({len(ws_list)} ta):</b>\n{ws_lines}"
        )
    except SheetsServiceError as exc:
        sheets_block = f"⚠️ Google Sheets xatosi: <code>{escape_html(exc)}</code>"

    text = (
        "📊 <b>Bot statistikasi</b>\n\n"
        f"👥 Jami foydalanuvchilar: <b>{stats.total_users}</b>\n"
        f"🟢 Oxirgi 24 soatda faol: <b>{stats.active_24h}</b>\n"
        f"🚫 Bloklanganlar: <b>{stats.banned_users}</b>\n"
        f"📜 Audit yozuvlari: <b>{stats.total_audit_events}</b>\n\n"
        f"{sheets_block}"
    )
    await _safe_edit(callback, text, admin_home_kb())
    await callback.answer()


@router.callback_query(AdminMenuCB.filter(F.section == "perms"))
async def admin_permissions_view(callback: CallbackQuery, repo: BotRepository) -> None:
    perms = await repo.get_permissions()
    await _safe_edit(
        callback,
        "🔐 <b>Foydalanuvchi huquqlari va rejim</b>\n\n"
        "Oddiy foydalanuvchilar uchun ruxsatlarni bir bosishda yoqing yoki o'chiring.\n"
        "<i>(Administratorlar har doim to'liq huquqqa ega.)</i>",
        admin_permissions_kb(perms),
    )
    await callback.answer()


@router.callback_query(AdminPermCB.filter())
async def admin_toggle_permission(
    callback: CallbackQuery,
    callback_data: AdminPermCB,
    db_user: UserRecord,
    repo: BotRepository,
) -> None:
    try:
        new_val = await repo.toggle_permission(callback_data.key)
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    await repo.log_action(
        user_id=db_user.user_id,
        username=db_user.username,
        action="permission_change",
        details=f"{callback_data.key} = {'ON' if new_val else 'OFF'}",
    )
    perms = await repo.get_permissions()
    await _safe_edit(
        callback,
        "🔐 <b>Foydalanuvchi huquqlari va rejim</b>\n\n"
        "Oddiy foydalanuvchilar uchun ruxsatlarni bir bosishda yoqing yoki o'chiring.\n"
        "<i>(Administratorlar har doim to'liq huquqqa ega.)</i>",
        admin_permissions_kb(perms),
    )
    await callback.answer("Sozlama yangilandi!")


async def _render_users_page(
    callback: CallbackQuery,
    repo: BotRepository,
    settings: Settings,
    page: int,
) -> None:
    all_users = await repo.list_users(limit=500, offset=0)
    page_users, clamped, total_pages = paginate_items(all_users, page, _USERS_PAGE_SIZE)
    text = (
        f"👥 <b>Foydalanuvchilar boshqaruvi</b>\n"
        f"Jami: <b>{len(all_users)}</b> ta | Sahifa: <b>{clamped}/{total_pages}</b>\n\n"
        "Bloklash yoki blokdan chiqarish uchun foydalanuvchini bosing:"
    )
    await _safe_edit(
        callback,
        text,
        admin_users_kb(page_users, clamped, total_pages, settings.admin_ids),
    )


@router.callback_query(AdminMenuCB.filter(F.section == "users"))
async def admin_users_list(
    callback: CallbackQuery,
    repo: BotRepository,
    settings: Settings,
) -> None:
    await _render_users_page(callback, repo, settings, page=1)
    await callback.answer()


@router.callback_query(AdminUsersPageCB.filter())
async def admin_users_paginate(
    callback: CallbackQuery,
    callback_data: AdminUsersPageCB,
    repo: BotRepository,
    settings: Settings,
) -> None:
    await _render_users_page(callback, repo, settings, page=callback_data.page)
    await callback.answer()


@router.callback_query(AdminBanToggleCB.filter())
async def admin_toggle_ban(
    callback: CallbackQuery,
    callback_data: AdminBanToggleCB,
    db_user: UserRecord,
    repo: BotRepository,
    settings: Settings,
) -> None:
    if callback_data.user_id in settings.admin_ids:
        await callback.answer("Administratorni bloklab bo'lmaydi.", show_alert=True)
        return

    target = await repo.get_user(callback_data.user_id)
    if target is None:
        await callback.answer("Foydalanuvchi topilmadi.", show_alert=True)
        return

    new_banned = not target.is_banned
    await repo.set_user_banned(target.user_id, new_banned)
    await repo.log_action(
        user_id=db_user.user_id,
        username=db_user.username,
        action="ban_user" if new_banned else "unban_user",
        details=f"{target.display_name} (ID:{target.user_id})",
    )
    await _render_users_page(callback, repo, settings, page=callback_data.page)
    await callback.answer("Bloklandi 🚫" if new_banned else "Blokdan chiqarildi ✅")


@router.callback_query(AdminMenuCB.filter(F.section == "audit"))
async def admin_audit_log(callback: CallbackQuery, repo: BotRepository) -> None:
    entries = await repo.get_recent_audit_logs(limit=15)
    await _safe_edit(callback, format_audit_log(entries), admin_home_kb())
    await callback.answer()


@router.callback_query(AdminMenuCB.filter(F.section == "refresh"))
async def admin_clear_cache(callback: CallbackQuery, sheets: SheetsService) -> None:
    sheets.invalidate_cache()
    await callback.answer("✅ Google Sheets keshi tozalandi!", show_alert=True)


# ---------------------- Worksheet Management ----------------------


@router.callback_query(AdminMenuCB.filter(F.section == "sheets"))
async def admin_sheets_menu(callback: CallbackQuery, sheets: SheetsService) -> None:
    try:
        ws_list = await sheets.list_worksheets(force_refresh=True)
    except SheetsServiceError as exc:
        await callback.answer(str(exc)[:180], show_alert=True)
        return

    await _safe_edit(
        callback,
        f"📑 <b>Varaqlarni boshqarish</b> (jami: {len(ws_list)} ta)\n\n"
        "Yangi varaq yaratishingiz yoki mavjud varaqni o'chirishingiz mumkin:",
        admin_sheets_kb(ws_list),
    )
    await callback.answer()


@router.callback_query(AdminSheetActionCB.filter(F.action == "new"))
async def admin_start_create_sheet(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await state.set_state(CreateSheetStates.entering_title)
    if callback.message:
        await callback.message.answer(
            "📑 <b>Yangi varaq yaratish</b>\n\n"
            "Yangi varaq nomini kiriting (masalan: <code>Buyurtmalar</code>):",
            reply_markup=cancel_kb(),
        )
    await callback.answer()


@router.message(CreateSheetStates.entering_title, F.text, ~F.text.startswith("/"))
async def admin_receive_sheet_title(message: Message, state: FSMContext) -> None:
    title = (message.text or "").strip()
    if not title or len(title) > 80:
        await message.answer("Varaq nomi 1 dan 80 belgigacha bo'lishi kerak. Qaytadan kiriting:")
        return

    await state.update_data(new_sheet_title=title)
    await state.set_state(CreateSheetStates.entering_headers)
    await message.answer(
        f"Varaq nomi: <b>{escape_html(title)}</b>\n\n"
        "Endi 1-qator ustun sarlavhalarini vergul bilan ajratib kiriting.\n"
        "Masalan: <code>Ism, Telefon, Summa, Sana, Izoh</code>",
        reply_markup=cancel_kb(),
    )


@router.message(CreateSheetStates.entering_headers, F.text, ~F.text.startswith("/"))
async def admin_create_sheet_finish(
    message: Message,
    state: FSMContext,
    db_user: UserRecord,
    sheets: SheetsService,
    repo: BotRepository,
) -> None:
    raw = (message.text or "").strip()
    headers = [part.strip() for part in raw.split(",") if part.strip()]
    if not headers:
        await message.answer("Kamida bitta ustun nomini vergul bilan ajratib kiriting:")
        return

    fsm_data = await state.get_data()
    title = str(fsm_data["new_sheet_title"])
    await state.clear()

    try:
        info = await sheets.create_worksheet(title=title, headers=headers)
    except SheetsServiceError as exc:
        await message.answer(
            f"⚠️ Varaq yaratib bo'lmadi: <code>{escape_html(exc)}</code>",
            reply_markup=main_menu_kb(is_admin=True),
        )
        return

    await repo.log_action(
        user_id=db_user.user_id,
        username=db_user.username,
        action="create_sheet",
        sheet_title=info.title,
        details=f"Ustunlar: {', '.join(headers)}",
    )
    await message.answer(
        f"✅ <b>{escape_html(info.title)}</b> varag'i muvaffaqiyatli yaratildi!\n"
        f"Ustunlar ({len(headers)} ta): <code>{escape_html(', '.join(headers))}</code>",
        reply_markup=main_menu_kb(is_admin=True),
    )


@router.callback_query(AdminSheetActionCB.filter(F.action == "del_ask"))
async def admin_ask_delete_sheet(
    callback: CallbackQuery,
    callback_data: AdminSheetActionCB,
    sheets: SheetsService,
) -> None:
    ws_list = await sheets.list_worksheets()
    target = next((w for w in ws_list if w.sheet_id == callback_data.sheet_id), None)
    if target is None:
        await callback.answer("Varaq topilmadi.", show_alert=True)
        return

    await _safe_edit(
        callback,
        f"⚠️ <b>DIQQAT!</b>\n\n"
        f"<b>«{escape_html(target.title)}»</b> varag'ini barcha ma'lumotlari bilan "
        "butunlay o'chirmoqchimisiz?\n"
        "Bu amalni ortga qaytarib bo'lmaydi!",
        admin_sheet_delete_confirm_kb(target.sheet_id),
    )
    await callback.answer()


@router.callback_query(AdminSheetActionCB.filter(F.action == "del_ok"))
async def admin_confirm_delete_sheet(
    callback: CallbackQuery,
    callback_data: AdminSheetActionCB,
    db_user: UserRecord,
    sheets: SheetsService,
    repo: BotRepository,
) -> None:
    try:
        deleted_title = await sheets.delete_worksheet(callback_data.sheet_id)
    except SheetsServiceError as exc:
        await callback.answer(str(exc)[:180], show_alert=True)
        return

    await repo.log_action(
        user_id=db_user.user_id,
        username=db_user.username,
        action="delete_sheet",
        sheet_title=deleted_title,
        details="Varaq o'chirildi",
    )
    ws_list = await sheets.list_worksheets(force_refresh=True)
    await _safe_edit(
        callback,
        f"🔥 <b>«{escape_html(deleted_title)}»</b> varag'i o'chirildi.\n\n"
        f"Qolgan varaqlar: {len(ws_list)} ta",
        admin_sheets_kb(ws_list),
    )
    await callback.answer("Varaq o'chirildi")


# ---------------------- Broadcast Flow ----------------------


@router.callback_query(AdminMenuCB.filter(F.section == "broadcast"))
async def admin_start_broadcast(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminBroadcastStates.entering_message)
    if callback.message:
        await callback.message.answer(
            "📢 <b>Barcha foydalanuvchilarga xabar yuborish</b>\n\n"
            "Yubormoqchi bo'lgan xabar matnini kiriting:",
            reply_markup=cancel_kb(),
        )
    await callback.answer()


@router.message(AdminBroadcastStates.entering_message, F.text, ~F.text.startswith("/"))
async def admin_preview_broadcast(
    message: Message,
    state: FSMContext,
    repo: BotRepository,
) -> None:
    text = (message.text or "").strip()
    if not text:
        await message.answer("Bo'sh xabar yuborib bo'lmaydi. Matn kiriting:")
        return

    recipients = await repo.list_broadcast_user_ids()
    await state.update_data(broadcast_text=text)
    await state.set_state(AdminBroadcastStates.confirming)

    await message.answer(
        "Tekshiring:",
        reply_markup=main_menu_kb(is_admin=True),
    )
    await message.answer(
        f"📢 <b>Xabar ko'rinishi</b> ({len(recipients)} ta foydalanuvchiga yuboriladi):\n\n"
        f"{escape_html(text)}",
        reply_markup=admin_broadcast_confirm_kb(),
    )


@router.callback_query(AdminBroadcastStates.confirming, AdminBroadcastConfirmCB.filter())
async def admin_execute_broadcast(
    callback: CallbackQuery,
    callback_data: AdminBroadcastConfirmCB,
    state: FSMContext,
    bot: Bot,
    db_user: UserRecord,
    repo: BotRepository,
) -> None:
    if callback_data.action == "cancel":
        await state.clear()
        await _safe_edit(callback, "❌ Xabar tarqatish bekor qilindi.", admin_home_kb())
        await callback.answer("Bekor qilindi")
        return

    fsm_data = await state.get_data()
    broadcast_text = str(fsm_data.get("broadcast_text", ""))
    await state.clear()

    recipients = await repo.list_broadcast_user_ids()
    await callback.answer("⏳ Yuborilmoqda...")
    await _safe_edit(
        callback,
        f"⏳ Xabar <b>{len(recipients)}</b> ta foydalanuvchiga yuborilmoqda...",
        None,
    )

    sent = 0
    failed = 0
    payload = f"📢 <b>Administrator xabari</b>\n\n{escape_html(broadcast_text)}"

    for uid in recipients:
        try:
            await bot.send_message(chat_id=uid, text=payload)
            sent += 1
        except (TelegramForbiddenError, TelegramBadRequest):
            failed += 1
        except Exception as exc:
            logger.warning("Broadcast send error for user %s: %s", uid, exc)
            failed += 1
        await asyncio.sleep(0.05)

    await repo.log_action(
        user_id=db_user.user_id,
        username=db_user.username,
        action="broadcast",
        details=f"Yuborildi: {sent}, Xato: {failed}",
    )
    await _safe_edit(
        callback,
        f"✅ <b>Xabar tarqatish yakunlandi!</b>\n\n"
        f"• Muvaffaqiyatli yuborildi: <b>{sent}</b>\n"
        f"• Yetkazilmadi (bot bloklangan/xato): <b>{failed}</b>",
        admin_home_kb(),
    )
