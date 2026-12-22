"""Common commands (/start, /help, /cancel), status view, and noop callback."""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.db.repository import BotRepository
from bot.keyboards import BTN_CANCEL, BTN_STATUS, NoopCB, main_menu_kb
from bot.models.schemas import BotPermissions, UserRecord
from bot.services.sheets import SheetsService, SheetsServiceError
from bot.utils.formatting import escape_html

router = Router(name="common")


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    state: FSMContext,
    db_user: UserRecord,
    is_admin: bool,
    sheets: SheetsService,
) -> None:
    await state.clear()
    role_badge = "👑 Administrator" if is_admin else "👤 Foydalanuvchi"

    sheet_line = ""
    try:
        doc_title = await sheets.get_spreadsheet_title()
        active_ws = await sheets.resolve_worksheet(db_user.active_sheet_id)
        sheet_line = (
            f"\n📗 <b>Jadval:</b> {escape_html(doc_title)}"
            f"\n📑 <b>Faol varaq:</b> {escape_html(active_ws.title)}"
        )
    except SheetsServiceError:
        sheet_line = "\n⚠️ <i>Google Sheets bilan ulanishni tekshiring.</i>"

    text = (
        f"Assalomu alaykum, <b>{escape_html(db_user.full_name)}</b>!\n"
        f"Rolingiz: <b>{role_badge}</b>"
        f"{sheet_line}\n\n"
        "Pastdagi menyu orqali Google Sheets varaqlari bilan ishlashingiz mumkin:\n"
        "• 🤖 <b>AI Tahlil</b> — oddiy matn, rasm/chek, ovoz, hujjat yoki forward postni tahlil qilib jadvalga yozish\n"
        "• 📊 <b>Jadval hisoboti</b> — varaqdagi ma'lumotlarni AI bilan tahlil qilib yangi hisobot varag'i yaratish\n"
        "• 📋 <b>Varaq tanlash</b> — kerakli sahifaga o'tish\n"
        "• 📄 <b>Ma'lumotlarni ko'rish</b> — qatorlarni ko'rish, tahrirlash va o'chirish\n"
        "• ➕ <b>Qo'shish</b> / 🔍 <b>Qidirish</b> / 📥 <b>Eksport</b>"
    )
    await message.answer(text, reply_markup=main_menu_kb(is_admin=is_admin))


@router.message(Command("help"))
async def cmd_help(message: Message, is_admin: bool) -> None:
    lines = [
        "📖 <b>Yordam va buyruqlar</b>",
        "",
        "/start — Botni qayta ishga tushirish va bosh menyu",
        "/ai — Matn, rasm/chek, ovoz yoki hujjatni AI bilan tahlil qilib jadvalga yozish",
        "/report — Faol varaq ma'lumotlari bo'yicha AI hisobot tuzish va yangi varaqqa yozish",
        "/sheets — Varaqlar ro'yxatini ko'rsatish",
        "/view — Faol varaq ma'lumotlarini ko'rish",
        "/add — Faol varaqqa yangi qator qo'shish",
        "/search — Faol varaq ichidan qidirish",
        "/export — Varaqni CSV / Excel formatida eksport qilish",
        "/cancel — Joriy amalni bekor qilish",
    ]
    if is_admin:
        lines.append("/admin — Administrator panelini ochish")
    await message.answer("\n".join(lines), reply_markup=main_menu_kb(is_admin=is_admin))


@router.message(Command("cancel"))
@router.message(F.text == BTN_CANCEL)
async def cmd_cancel(
    message: Message,
    state: FSMContext,
    is_admin: bool,
) -> None:
    current = await state.get_state()
    await state.clear()
    if current is None:
        await message.answer(
            "Bekor qilinadigan faol amal yo'q.",
            reply_markup=main_menu_kb(is_admin=is_admin),
        )
        return
    await message.answer(
        "❌ Amal bekor qilindi. Bosh menyudasiz.",
        reply_markup=main_menu_kb(is_admin=is_admin),
    )


@router.message(F.text == BTN_STATUS)
async def show_status(
    message: Message,
    db_user: UserRecord,
    is_admin: bool,
    perms: BotPermissions,
    sheets: SheetsService,
    repo: BotRepository,
) -> None:
    try:
        doc_title = await sheets.get_spreadsheet_title()
        active_ws = await sheets.resolve_worksheet(db_user.active_sheet_id)
        if db_user.active_sheet_id != active_ws.sheet_id:
            await repo.set_active_sheet(db_user.user_id, active_ws.sheet_id)
        data = await sheets.get_sheet_data(active_ws.sheet_id)
        sheet_block = (
            f"📗 <b>Jadval:</b> {escape_html(doc_title)}\n"
            f"📑 <b>Faol varaq:</b> {escape_html(data.title)}\n"
            f"🔢 <b>Ustunlar:</b> {len(data.headers)} ta | <b>Yozuvlar:</b> {len(data.rows)} ta"
        )
    except SheetsServiceError as exc:
        sheet_block = f"⚠️ <b>Google Sheets xatosi:</b> {escape_html(exc)}"

    def _perm(flag: bool) -> str:
        return "✅" if (is_admin or flag) else "❌"

    text = (
        "ℹ️ <b>Joriy holat</b>\n\n"
        f"{sheet_block}\n\n"
        "<b>Sizning ruxsatlaringiz:</b>\n"
        f"• Ko'rish va qidirish: ✅\n"
        f"• Qo'shish: {_perm(perms.allow_user_add)}\n"
        f"• Tahrirlash: {_perm(perms.allow_user_edit)}\n"
        f"• O'chirish: {_perm(perms.allow_user_delete)}\n"
        f"• Eksport: {_perm(perms.allow_user_export)}"
    )
    await message.answer(text, reply_markup=main_menu_kb(is_admin=is_admin))


@router.callback_query(NoopCB.filter())
async def handle_noop(callback: CallbackQuery) -> None:
    await callback.answer()
