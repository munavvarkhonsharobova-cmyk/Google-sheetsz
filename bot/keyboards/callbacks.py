"""Strongly-typed CallbackData factories (all strictly under Telegram's 64-byte limit)."""

from __future__ import annotations

from aiogram.filters.callback_data import CallbackData


class NoopCB(CallbackData, prefix="noop"):
    tag: str = "x"


class SheetSelectCB(CallbackData, prefix="sh"):
    sheet_id: int


class RowsPageCB(CallbackData, prefix="pg"):
    sheet_id: int
    page: int
    refresh: int = 0


class RowViewCB(CallbackData, prefix="rv"):
    sheet_id: int
    row: int
    page: int = 1


class RowEditMenuCB(CallbackData, prefix="rem"):
    sheet_id: int
    row: int
    page: int = 1


class RowEditColCB(CallbackData, prefix="rec"):
    sheet_id: int
    row: int
    col: int  # 1-based column index
    page: int = 1


class RowDeleteAskCB(CallbackData, prefix="rda"):
    sheet_id: int
    row: int
    page: int = 1


class RowDeleteConfirmCB(CallbackData, prefix="rdc"):
    sheet_id: int
    row: int
    page: int = 1


class AddRowConfirmCB(CallbackData, prefix="arc"):
    action: str  # "save" | "cancel"


class ExportCB(CallbackData, prefix="exp"):
    sheet_id: int
    fmt: str  # "csv" | "xlsx"


class AdminMenuCB(CallbackData, prefix="adm"):
    section: str  # "home" | "stats" | "perms" | "users" | "sheets" | "audit" | "broadcast" | "refresh"


class AdminPermCB(CallbackData, prefix="apm"):
    key: str


class AdminUsersPageCB(CallbackData, prefix="aup"):
    page: int


class AdminBanToggleCB(CallbackData, prefix="abn"):
    user_id: int
    page: int


class AdminSheetActionCB(CallbackData, prefix="asa"):
    action: str  # "new" | "del_ask" | "del_ok"
    sheet_id: int = 0


class AdminBroadcastConfirmCB(CallbackData, prefix="abc"):
    action: str  # "send" | "cancel"


class AIWriteConfirmCB(CallbackData, prefix="aiw"):
    action: str  # "save" | "cancel"


class AIReportSaveCB(CallbackData, prefix="air"):
    action: str  # "save" | "cancel"
