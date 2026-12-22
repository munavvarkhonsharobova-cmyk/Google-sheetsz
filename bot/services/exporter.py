"""Export Google Sheets data to CSV and formatted Excel (XLSX) files."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from bot.models.schemas import SheetData


@dataclass(frozen=True, slots=True)
class ExportFile:
    """In-memory exported file ready to send via Telegram."""

    filename: str
    content: bytes
    row_count: int


def _safe_filename_stem(title: str) -> str:
    cleaned = re.sub(r"[^\w\-]+", "_", title.strip(), flags=re.UNICODE).strip("_")
    return cleaned[:40] or "sheet"


def export_to_csv(data: SheetData) -> ExportFile:
    """Serialize worksheet data to UTF-8 with BOM CSV (Excel-friendly)."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    if data.headers:
        writer.writerow(data.headers)
        for record in data.rows:
            writer.writerow([record.values.get(col, "") for col in data.headers])

    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M")
    filename = f"{_safe_filename_stem(data.title)}_{stamp}.csv"
    return ExportFile(
        filename=filename,
        content=buf.getvalue().encode("utf-8-sig"),
        row_count=len(data.rows),
    )


def export_to_xlsx(data: SheetData) -> ExportFile:
    """Serialize worksheet data to a cleanly styled Excel workbook."""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    # Excel worksheet title limit is 31 chars and forbids : \ / ? * [ ]
    excel_title = re.sub(r"[:\\/?*\[\]]", "_", data.title).strip()[:31] or "Sheet1"
    ws.title = excel_title

    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    cell_alignment = Alignment(vertical="top", wrap_text=True)

    if data.headers:
        ws.append(list(data.headers))
        for col_idx in range(1, len(data.headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_alignment

        for record in data.rows:
            row_vals = [record.values.get(col, "") for col in data.headers]
            ws.append(row_vals)
            current_row = ws.max_row
            for col_idx in range(1, len(data.headers) + 1):
                ws.cell(row=current_row, column=col_idx).alignment = cell_alignment

        # Freeze header row and enable autofilter
        ws.freeze_panes = "A2"
        last_col = get_column_letter(len(data.headers))
        ws.auto_filter.ref = f"A1:{last_col}{max(1, ws.max_row)}"

        # Auto-fit column widths within sensible bounds
        for col_idx, header in enumerate(data.headers, start=1):
            max_len = len(header)
            for record in data.rows:
                val_len = len(record.values.get(header, ""))
                if val_len > max_len:
                    max_len = val_len
            ws.column_dimensions[get_column_letter(col_idx)].width = min(max(max_len + 4, 12), 45)

    out = io.BytesIO()
    wb.save(out)
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M")
    filename = f"{_safe_filename_stem(data.title)}_{stamp}.xlsx"
    return ExportFile(
        filename=filename,
        content=out.getvalue(),
        row_count=len(data.rows),
    )
