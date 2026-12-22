"""Typed domain dataclasses shared across layers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SheetInfo:
    """Metadata describing a single worksheet tab in the spreadsheet."""

    sheet_id: int
    title: str
    row_count: int
    col_count: int


@dataclass(frozen=True, slots=True)
class RowRecord:
    """A single data row inside a worksheet (1-based row_number, row 1 is headers)."""

    row_number: int
    values: dict[str, str]

    def summary(self, max_fields: int = 2, max_len: int = 48) -> str:
        """Compact single-line preview for inline buttons and lists."""
        non_empty = [v.strip() for v in self.values.values() if v.strip()]
        if not non_empty:
            return f"#{self.row_number} (bo'sh qator)"
        joined = " · ".join(non_empty[:max_fields])
        if len(joined) > max_len:
            joined = joined[: max_len - 1].rstrip() + "…"
        return f"#{self.row_number} {joined}"


@dataclass(frozen=True, slots=True)
class SheetData:
    """Parsed worksheet snapshot with header columns and data rows."""

    sheet_id: int
    title: str
    headers: tuple[str, ...]
    rows: tuple[RowRecord, ...]


@dataclass(frozen=True, slots=True)
class UserRecord:
    """Registered Telegram user persisted in SQLite."""

    user_id: int
    username: str | None
    full_name: str
    is_banned: bool
    active_sheet_id: int | None
    created_at: str
    last_seen_at: str

    @property
    def display_name(self) -> str:
        if self.username:
            return f"{self.full_name} (@{self.username})"
        return self.full_name


@dataclass(frozen=True, slots=True)
class BotPermissions:
    """Runtime permission flags managed via Admin Panel."""

    allow_user_add: bool = True
    allow_user_edit: bool = True
    allow_user_delete: bool = True
    allow_user_export: bool = True
    maintenance_mode: bool = False


@dataclass(frozen=True, slots=True)
class AuditEntry:
    """Audit trail record for write and admin operations."""

    id: int
    user_id: int
    username: str | None
    action: str
    sheet_title: str
    details: str
    created_at: str


@dataclass(frozen=True, slots=True)
class UserStats:
    """Aggregate metrics for the Admin Panel dashboard."""

    total_users: int
    active_24h: int
    banned_users: int
    total_audit_events: int
