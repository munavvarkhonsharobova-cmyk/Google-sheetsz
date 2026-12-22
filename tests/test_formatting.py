"""Tests for formatting, pagination, HTML escaping, and formula sanitization."""

from __future__ import annotations

import pytest

from bot.models.schemas import AuditEntry, RowRecord
from bot.utils.formatting import (
    escape_html,
    format_audit_log,
    format_page_rows,
    format_row_card,
    paginate_items,
    sanitize_spreadsheet_cell,
    truncate_text,
)


def test_escape_html_and_truncate() -> None:
    assert escape_html("<b>Salom & 'Dunyo'</b>") == "&lt;b&gt;Salom &amp; 'Dunyo'&lt;/b&gt;"
    short = truncate_text("abc", max_length=10)
    assert short == "abc"
    cut = truncate_text("a" * 100, max_length=30, suffix="...")
    assert len(cut) <= 30
    assert cut.endswith("...")


def test_sanitize_spreadsheet_cell() -> None:
    assert sanitize_spreadsheet_cell("  Ali  ") == "Ali"
    assert sanitize_spreadsheet_cell("=SUM(A1:A5)") == "'=SUM(A1:A5)"
    assert sanitize_spreadsheet_cell("+998901234567") == "'+998901234567"
    assert sanitize_spreadsheet_cell("=SUM(A1:A5)", allow_formulas=True) == "=SUM(A1:A5)"
    assert sanitize_spreadsheet_cell("   ") == ""


def test_paginate_items() -> None:
    items = list(range(1, 13))
    page1, cur1, total1 = paginate_items(items, page=1, page_size=5)
    assert (page1, cur1, total1) == ([1, 2, 3, 4, 5], 1, 3)

    page3, cur3, total3 = paginate_items(items, page=99, page_size=5)
    assert (page3, cur3, total3) == ([11, 12], 3, 3)

    empty, cur_e, total_e = paginate_items([], page=1, page_size=5)
    assert (empty, cur_e, total_e) == ([], 1, 1)

    with pytest.raises(ValueError):
        paginate_items(items, page=1, page_size=0)


def test_format_row_card_and_page() -> None:
    rec = RowRecord(row_number=2, values={"Ism": "Vali <Admin>", "Summa": "100000"})
    card = format_row_card("Mijozlar", rec, ["Ism", "Summa", "Izoh"])
    assert "#2" in card
    assert "Vali &lt;Admin&gt;" in card
    assert "<i>(bo'sh)</i>" in card

    page_text = format_page_rows("Mijozlar", [rec], page=1, total_pages=1, total_rows=1)
    assert "Mijozlar" in page_text
    assert "#2" in page_text


def test_format_audit_log() -> None:
    empty = format_audit_log([])
    assert "qayd etilmagan" in empty

    entry = AuditEntry(
        id=1,
        user_id=42,
        username="dev_user",
        action="add_row",
        sheet_title="Buyurtmalar",
        details="Ali, 50000",
        created_at="2026-12-21T15:30:00+00:00",
    )
    rendered = format_audit_log([entry])
    assert "@dev_user" in rendered
    assert "Buyurtmalar" in rendered
    assert "Qo'shdi" in rendered
