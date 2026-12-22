"""HTML escaping, pagination, card rendering, and formula injection helpers."""

from __future__ import annotations

import html
import math
from collections.abc import Sequence
from typing import TypeVar

from bot.models.schemas import AuditEntry, RowRecord

T = TypeVar("T")

TELEGRAM_MAX_MESSAGE_LENGTH = 4096
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def escape_html(text: object) -> str:
    """Safely escape any value for Telegram HTML parse mode."""
    return html.escape(str(text), quote=False)


def truncate_text(text: str, max_length: int = 3800, suffix: str = "\n\n… (qisqartirildi)") -> str:
    """Truncate text cleanly to fit Telegram limits."""
    if len(text) <= max_length:
        return text
    cutoff = max(0, max_length - len(suffix))
    return text[:cutoff].rstrip() + suffix


def sanitize_spreadsheet_cell(value: str, *, allow_formulas: bool = False) -> str:
    """Protect against CSV/spreadsheet formula injection from untrusted input."""
    cleaned = value.strip()
    if not cleaned or allow_formulas:
        return cleaned
    if cleaned.startswith(_FORMULA_PREFIXES):
        return f"'{cleaned}"
    return cleaned


def paginate_items(
    items: Sequence[T],
    page: int,
    page_size: int,
) -> tuple[list[T], int, int]:
    """Slice a sequence into a 1-based page.

    Returns (page_items, clamped_page, total_pages).
    """
    if page_size <= 0:
        raise ValueError("page_size 0 dan katta bo'lishi kerak.")
    total_pages = max(1, math.ceil(len(items) / page_size))
    clamped_page = max(1, min(page, total_pages))
    start = (clamped_page - 1) * page_size
    end = start + page_size
    return list(items[start:end]), clamped_page, total_pages


def format_row_card(sheet_title: str, record: RowRecord, headers: Sequence[str]) -> str:
    """Render a detailed HTML card for a single spreadsheet row."""
    lines = [
        f"📄 <b>{escape_html(sheet_title)}</b> — <code>#{record.row_number}</code>-qator",
        "",
    ]
    ordered_headers = list(headers) if headers else list(record.values.keys())
    for col in ordered_headers:
        val = record.values.get(col, "").strip()
        display_val = escape_html(val) if val else "<i>(bo'sh)</i>"
        lines.append(f"• <b>{escape_html(col)}:</b> {display_val}")
    return truncate_text("\n".join(lines))


def format_page_rows(
    sheet_title: str,
    rows: Sequence[RowRecord],
    page: int,
    total_pages: int,
    total_rows: int,
    *,
    query: str | None = None,
) -> str:
    """Render a paginated overview of rows with HTML formatting."""
    if query:
        header = (
            f"🔍 <b>Qidiruv natijalari</b> — <b>{escape_html(sheet_title)}</b>\n"
            f"So'rov: <code>{escape_html(query)}</code> | Topildi: <b>{total_rows}</b> ta"
        )
    else:
        header = (
            f"📊 <b>{escape_html(sheet_title)}</b>\n"
            f"Jami yozuvlar: <b>{total_rows}</b> ta | Sahifa: <b>{page}/{total_pages}</b>"
        )

    if not rows:
        if query:
            return f"{header}\n\nHech qanday mos qator topilmadi."
        return f"{header}\n\nBu varaqda hozircha ma'lumot yo'q."

    lines = [header, ""]
    for record in rows:
        pairs = []
        for idx, (col, val) in enumerate(record.values.items()):
            if idx >= 4:
                break
            val_clean = val.strip()
            if val_clean:
                short_val = val_clean if len(val_clean) <= 60 else val_clean[:59] + "…"
                pairs.append(f"<b>{escape_html(col)}:</b> {escape_html(short_val)}")
        body = " | ".join(pairs) if pairs else "<i>(bo'sh qator)</i>"
        lines.append(f"<code>#{record.row_number}</code> {body}")

    lines.append("\n<i>Batafsil ko'rish, tahrirlash yoki o'chirish uchun pastdagi tugmani bosing.</i>")
    return truncate_text("\n".join(lines))


def format_audit_log(entries: Sequence[AuditEntry]) -> str:
    """Render recent audit trail entries for admins."""
    if not entries:
        return "📜 <b>Audit jurnali</b>\n\nHozircha amallar qayd etilmagan."

    action_labels = {
        "add_row": "➕ Qo'shdi",
        "edit_row": "✏️ Tahrirladi",
        "delete_row": "🗑 O'chirdi",
        "create_sheet": "📑 Varaq yaratdi",
        "delete_sheet": "🔥 Varaq o'chirdi",
        "export": "📥 Eksport qildi",
        "ban_user": "🚫 Blokladi",
        "unban_user": "✅ Blokdan chiqardi",
        "permission_change": "🔐 Huquq o'zgartirdi",
        "broadcast": "📢 Xabar tarqatdi",
    }

    lines = ["📜 <b>Audit jurnali (so'nggi amallar)</b>", ""]
    for item in entries:
        label = action_labels.get(item.action, item.action)
        actor = f"@{escape_html(item.username)}" if item.username else f"ID:{item.user_id}"
        sheet_part = f" [{escape_html(item.sheet_title)}]" if item.sheet_title else ""
        details_part = f" — {escape_html(item.details)}" if item.details else ""
        ts = escape_html(item.created_at[:16].replace("T", " "))
        lines.append(f"• <code>{ts}</code> | {actor} | {label}{sheet_part}{details_part}")
    return truncate_text("\n".join(lines))
