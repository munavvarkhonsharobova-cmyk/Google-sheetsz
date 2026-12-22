"""Tests for CSV and styled XLSX exporters."""

from __future__ import annotations

import io

from openpyxl import load_workbook

from bot.models.schemas import RowRecord, SheetData
from bot.services.exporter import export_to_csv, export_to_xlsx


def _sample_sheet_data() -> SheetData:
    return SheetData(
        sheet_id=1,
        title="Sotuvlar: 2026/Q4",
        headers=("Ism", "Mahsulot", "Summa"),
        rows=(
            RowRecord(row_number=2, values={"Ism": "Olim", "Mahsulot": "Noutbuk", "Summa": "1200"}),
            RowRecord(row_number=3, values={"Ism": "Zarina", "Mahsulot": "Telefon", "Summa": "800"}),
        ),
    )


def test_export_to_csv() -> None:
    result = export_to_csv(_sample_sheet_data())
    assert result.filename.endswith(".csv")
    assert result.row_count == 2
    assert result.content.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for Excel
    decoded = result.content.decode("utf-8-sig")
    assert "Ism,Mahsulot,Summa" in decoded
    assert "Zarina,Telefon,800" in decoded


def test_export_to_xlsx() -> None:
    result = export_to_xlsx(_sample_sheet_data())
    assert result.filename.endswith(".xlsx")
    assert result.row_count == 2

    wb = load_workbook(io.BytesIO(result.content))
    ws = wb.active
    assert ws is not None
    assert ws.title == "Sotuvlar_ 2026_Q4"
    assert ws.freeze_panes == "A2"
    assert ws["A1"].value == "Ism"
    assert ws["A1"].font.bold is True
    assert ws["B2"].value == "Noutbuk"
    assert ws["C3"].value == "800"
