"""Persistent ReplyKeyboard layouts."""

from __future__ import annotations

from aiogram.types import KeyboardButton, ReplyKeyboardMarkup

BTN_SHEETS = "📋 Varaq tanlash"
BTN_VIEW = "📄 Ma'lumotlarni ko'rish"
BTN_ADD = "➕ Qo'shish"
BTN_SEARCH = "🔍 Qidirish"
BTN_AI = "🤖 AI Tahlil"
BTN_REPORT = "📊 Jadval hisoboti"
BTN_EXPORT = "📥 Eksport"
BTN_STATUS = "ℹ️ Holat"
BTN_ADMIN = "🛠 Admin panel"

BTN_CANCEL = "❌ Bekor qilish"
BTN_SKIP = "⏭ O'tkazib yuborish (bo'sh)"


def main_menu_kb(*, is_admin: bool = False) -> ReplyKeyboardMarkup:
    """Primary menu keyboard shown to regular users and admins."""
    rows: list[list[KeyboardButton]] = [
        [KeyboardButton(text=BTN_SHEETS), KeyboardButton(text=BTN_VIEW)],
        [KeyboardButton(text=BTN_ADD), KeyboardButton(text=BTN_SEARCH)],
        [KeyboardButton(text=BTN_AI), KeyboardButton(text=BTN_REPORT)],
        [KeyboardButton(text=BTN_EXPORT), KeyboardButton(text=BTN_STATUS)],
    ]
    if is_admin:
        rows.append([KeyboardButton(text=BTN_ADMIN)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def cancel_kb() -> ReplyKeyboardMarkup:
    """Simple cancel keyboard for single-step FSM inputs."""
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_CANCEL)]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def field_input_kb() -> ReplyKeyboardMarkup:
    """FSM input keyboard allowing empty/skipped cell values."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_SKIP)],
            [KeyboardButton(text=BTN_CANCEL)],
        ],
        resize_keyboard=True,
    )
