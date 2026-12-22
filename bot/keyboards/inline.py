"""InlineKeyboard builders for Sheets CRUD and Admin Panel."""

from __future__ import annotations

from collections.abc import Sequence

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.keyboards.callbacks import (
    AddRowConfirmCB,
    AdminBanToggleCB,
    AdminBroadcastConfirmCB,
    AdminMenuCB,
    AdminPermCB,
    AdminSheetActionCB,
    AdminUsersPageCB,
    AIReportSaveCB,
    AIWriteConfirmCB,
    ExportCB,
    NoopCB,
    RowDeleteAskCB,
    RowDeleteConfirmCB,
    RowEditColCB,
    RowEditMenuCB,
    RowsPageCB,
    RowViewCB,
    SheetSelectCB,
)
from bot.models.schemas import BotPermissions, RowRecord, SheetInfo, UserRecord


def sheets_selector_kb(
    sheets: Sequence[SheetInfo],
    active_sheet_id: int | None,
) -> InlineKeyboardMarkup:
    """List worksheets for user selection."""
    builder = InlineKeyboardBuilder()
    for sheet in sheets:
        prefix = "✅ " if sheet.sheet_id == active_sheet_id else "📑 "
        builder.button(
            text=f"{prefix}{sheet.title}",
            callback_data=SheetSelectCB(sheet_id=sheet.sheet_id),
        )
    builder.adjust(1)
    return builder.as_markup()


def rows_list_kb(
    sheet_id: int,
    rows: Sequence[RowRecord],
    page: int,
    total_pages: int,
    *,
    show_pagination: bool = True,
) -> InlineKeyboardMarkup:
    """Inline buttons to open each row + pagination & refresh controls."""
    builder = InlineKeyboardBuilder()
    for record in rows:
        builder.row(
            InlineKeyboardButton(
                text=record.summary(),
                callback_data=RowViewCB(
                    sheet_id=sheet_id,
                    row=record.row_number,
                    page=page,
                ).pack(),
            )
        )

    if show_pagination:
        nav_buttons: list[InlineKeyboardButton] = []
        if page > 1:
            nav_buttons.append(
                InlineKeyboardButton(
                    text="◀️ Oldingi",
                    callback_data=RowsPageCB(sheet_id=sheet_id, page=page - 1).pack(),
                )
            )
        nav_buttons.append(
            InlineKeyboardButton(
                text=f"{page}/{total_pages}",
                callback_data=NoopCB(tag="pg").pack(),
            )
        )
        if page < total_pages:
            nav_buttons.append(
                InlineKeyboardButton(
                    text="Keyingi ▶️",
                    callback_data=RowsPageCB(sheet_id=sheet_id, page=page + 1).pack(),
                )
            )
        builder.row(*nav_buttons)
        builder.row(
            InlineKeyboardButton(
                text="🔄 Yangilash",
                callback_data=RowsPageCB(sheet_id=sheet_id, page=page, refresh=1).pack(),
            )
        )
    return builder.as_markup()


def row_detail_kb(
    sheet_id: int,
    row_number: int,
    page: int,
    *,
    can_edit: bool,
    can_delete: bool,
) -> InlineKeyboardMarkup:
    """Action buttons under a single row detail card."""
    builder = InlineKeyboardBuilder()
    action_row: list[InlineKeyboardButton] = []
    if can_edit:
        action_row.append(
            InlineKeyboardButton(
                text="✏️ Tahrirlash",
                callback_data=RowEditMenuCB(
                    sheet_id=sheet_id,
                    row=row_number,
                    page=page,
                ).pack(),
            )
        )
    if can_delete:
        action_row.append(
            InlineKeyboardButton(
                text="🗑 O'chirish",
                callback_data=RowDeleteAskCB(
                    sheet_id=sheet_id,
                    row=row_number,
                    page=page,
                ).pack(),
            )
        )
    if action_row:
        builder.row(*action_row)

    builder.row(
        InlineKeyboardButton(
            text="⬅️ Ro'yxatga qaytish",
            callback_data=RowsPageCB(sheet_id=sheet_id, page=page).pack(),
        )
    )
    return builder.as_markup()


def edit_columns_kb(
    sheet_id: int,
    row_number: int,
    headers: Sequence[str],
    page: int,
) -> InlineKeyboardMarkup:
    """Pick which column of a row to edit."""
    builder = InlineKeyboardBuilder()
    for idx, col_name in enumerate(headers, start=1):
        label = col_name if len(col_name) <= 32 else col_name[:31] + "…"
        builder.button(
            text=f"✏️ {label}",
            callback_data=RowEditColCB(
                sheet_id=sheet_id,
                row=row_number,
                col=idx,
                page=page,
            ),
        )
    builder.adjust(2)
    builder.row(
        InlineKeyboardButton(
            text="⬅️ Orqaga",
            callback_data=RowViewCB(sheet_id=sheet_id, row=row_number, page=page).pack(),
        )
    )
    return builder.as_markup()


def delete_confirm_kb(sheet_id: int, row_number: int, page: int) -> InlineKeyboardMarkup:
    """Confirm or cancel deleting a row."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Ha, o'chirish",
            callback_data=RowDeleteConfirmCB(
                sheet_id=sheet_id,
                row=row_number,
                page=page,
            ).pack(),
        ),
        InlineKeyboardButton(
            text="❌ Bekor qilish",
            callback_data=RowViewCB(
                sheet_id=sheet_id,
                row=row_number,
                page=page,
            ).pack(),
        ),
    )
    return builder.as_markup()


def add_row_confirm_kb() -> InlineKeyboardMarkup:
    """Confirm saving a newly filled row."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Jadvalga saqlash",
            callback_data=AddRowConfirmCB(action="save").pack(),
        ),
        InlineKeyboardButton(
            text="❌ Bekor qilish",
            callback_data=AddRowConfirmCB(action="cancel").pack(),
        ),
    )
    return builder.as_markup()


def export_format_kb(sheet_id: int) -> InlineKeyboardMarkup:
    """Choose CSV or Excel export format."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="📊 Excel (.xlsx)",
            callback_data=ExportCB(sheet_id=sheet_id, fmt="xlsx").pack(),
        ),
        InlineKeyboardButton(
            text="📄 CSV (.csv)",
            callback_data=ExportCB(sheet_id=sheet_id, fmt="csv").pack(),
        ),
    )
    return builder.as_markup()


# ---------------------- Admin Panel Keyboards ----------------------


def admin_home_kb() -> InlineKeyboardMarkup:
    """Top-level Admin Panel dashboard menu."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="📊 Statistika", callback_data=AdminMenuCB(section="stats").pack()),
        InlineKeyboardButton(text="🔐 Huquqlar", callback_data=AdminMenuCB(section="perms").pack()),
    )
    builder.row(
        InlineKeyboardButton(text="👥 Foydalanuvchilar", callback_data=AdminMenuCB(section="users").pack()),
        InlineKeyboardButton(text="📑 Varaqlar", callback_data=AdminMenuCB(section="sheets").pack()),
    )
    builder.row(
        InlineKeyboardButton(text="📜 Audit jurnali", callback_data=AdminMenuCB(section="audit").pack()),
        InlineKeyboardButton(text="📢 Xabar tarqatish", callback_data=AdminMenuCB(section="broadcast").pack()),
    )
    builder.row(
        InlineKeyboardButton(text="🔄 Keshni tozalash", callback_data=AdminMenuCB(section="refresh").pack()),
    )
    return builder.as_markup()


def admin_permissions_kb(perms: BotPermissions) -> InlineKeyboardMarkup:
    """Interactive toggle switches for global user permissions."""
    def _icon(flag: bool) -> str:
        return "✅" if flag else "❌"

    items = [
        ("allow_user_add", f"{_icon(perms.allow_user_add)} Foydalanuvchilar qo'sha olsin"),
        ("allow_user_edit", f"{_icon(perms.allow_user_edit)} Foydalanuvchilar tahrirlay olsin"),
        ("allow_user_delete", f"{_icon(perms.allow_user_delete)} Foydalanuvchilar o'chira olsin"),
        ("allow_user_export", f"{_icon(perms.allow_user_export)} Foydalanuvchilar eksport qila olsin"),
        ("maintenance_mode", f"{'🛠 YOQILGAN' if perms.maintenance_mode else '🟢 O`CHIRILGAN'} — Texnik rejim"),
    ]
    builder = InlineKeyboardBuilder()
    for key, label in items:
        builder.row(
            InlineKeyboardButton(
                text=label,
                callback_data=AdminPermCB(key=key).pack(),
            )
        )
    builder.row(
        InlineKeyboardButton(text="⬅️ Admin menyu", callback_data=AdminMenuCB(section="home").pack())
    )
    return builder.as_markup()


def admin_users_kb(
    users: Sequence[UserRecord],
    page: int,
    total_pages: int,
    admin_ids: frozenset[int],
) -> InlineKeyboardMarkup:
    """Paginated user management list with one-click ban/unban."""
    builder = InlineKeyboardBuilder()
    for user in users:
        if user.user_id in admin_ids:
            label = f"👑 {user.display_name[:34]} (Admin)"
            cb = NoopCB(tag="adm").pack()
        elif user.is_banned:
            label = f"🚫 {user.display_name[:32]} — Blokdan chiqarish"
            cb = AdminBanToggleCB(user_id=user.user_id, page=page).pack()
        else:
            label = f"👤 {user.display_name[:32]} — Bloklash"
            cb = AdminBanToggleCB(user_id=user.user_id, page=page).pack()
        builder.row(InlineKeyboardButton(text=label, callback_data=cb))

    nav: list[InlineKeyboardButton] = []
    if page > 1:
        nav.append(
            InlineKeyboardButton(
                text="◀️",
                callback_data=AdminUsersPageCB(page=page - 1).pack(),
            )
        )
    nav.append(InlineKeyboardButton(text=f"{page}/{total_pages}", callback_data=NoopCB(tag="up").pack()))
    if page < total_pages:
        nav.append(
            InlineKeyboardButton(
                text="▶️",
                callback_data=AdminUsersPageCB(page=page + 1).pack(),
            )
        )
    builder.row(*nav)
    builder.row(
        InlineKeyboardButton(text="⬅️ Admin menyu", callback_data=AdminMenuCB(section="home").pack())
    )
    return builder.as_markup()


def admin_sheets_kb(sheets: Sequence[SheetInfo]) -> InlineKeyboardMarkup:
    """Worksheet management keyboard (create new or delete existing)."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="➕ Yangi varaq yaratish",
            callback_data=AdminSheetActionCB(action="new").pack(),
        )
    )
    for sheet in sheets:
        builder.row(
            InlineKeyboardButton(
                text=f"🗑 «{sheet.title[:28]}» ni o'chirish",
                callback_data=AdminSheetActionCB(action="del_ask", sheet_id=sheet.sheet_id).pack(),
            )
        )
    builder.row(
        InlineKeyboardButton(text="⬅️ Admin menyu", callback_data=AdminMenuCB(section="home").pack())
    )
    return builder.as_markup()


def admin_sheet_delete_confirm_kb(sheet_id: int) -> InlineKeyboardMarkup:
    """Double confirmation before deleting an entire worksheet."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="🔥 Ha, butunlay o'chirish",
            callback_data=AdminSheetActionCB(action="del_ok", sheet_id=sheet_id).pack(),
        ),
        InlineKeyboardButton(
            text="❌ Bekor qilish",
            callback_data=AdminMenuCB(section="sheets").pack(),
        ),
    )
    return builder.as_markup()


def admin_broadcast_confirm_kb() -> InlineKeyboardMarkup:
    """Confirm sending broadcast to all users."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="✅ Barchaga yuborish",
            callback_data=AdminBroadcastConfirmCB(action="send").pack(),
        ),
        InlineKeyboardButton(
            text="❌ Bekor qilish",
            callback_data=AdminBroadcastConfirmCB(action="cancel").pack(),
        ),
    )
    return builder.as_markup()


def ai_write_confirm_kb(row_count: int) -> InlineKeyboardMarkup:
    """Confirm writing AI-extracted rows into Google Sheets."""
    label = f"✅ Jadvalga yozish ({row_count} qator)" if row_count > 1 else "✅ Jadvalga yozish"
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text=label,
            callback_data=AIWriteConfirmCB(action="save").pack(),
        ),
        InlineKeyboardButton(
            text="❌ Bekor qilish",
            callback_data=AIWriteConfirmCB(action="cancel").pack(),
        ),
    )
    return builder.as_markup()


def ai_report_save_kb() -> InlineKeyboardMarkup:
    """Save AI-generated analytical report to a new Google Sheets worksheet."""
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text="📝 Hisobotni yangi varaqqa yozish",
            callback_data=AIReportSaveCB(action="save").pack(),
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text="❌ Yopish",
            callback_data=AIReportSaveCB(action="cancel").pack(),
        ),
    )
    return builder.as_markup()
