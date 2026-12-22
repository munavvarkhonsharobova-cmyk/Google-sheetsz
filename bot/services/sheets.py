"""Async Google Sheets service powered by gspread-asyncio with caching & retries."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, TypeVar

import gspread
import gspread_asyncio
from google.oauth2.service_account import Credentials

from bot.models.schemas import RowRecord, SheetData, SheetInfo
from bot.utils.formatting import sanitize_spreadsheet_cell

logger = logging.getLogger(__name__)

T = TypeVar("T")

GOOGLE_SCOPES = (
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
)

_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class SheetsServiceError(Exception):
    """Base domain error for Google Sheets operations."""


class SheetNotFoundError(SheetsServiceError):
    """Raised when a requested worksheet does not exist."""


class EmptySheetHeadersError(SheetsServiceError):
    """Raised when a worksheet has no header row (Row 1 is empty)."""


class RowNotFoundError(SheetsServiceError):
    """Raised when a requested row number is out of range."""


@dataclass(slots=True)
class _CacheEntry:
    value: Any
    expires_at: float


class SheetsService:
    """High-level async Google Sheets CRUD client with TTL cache and retries."""

    def __init__(
        self,
        spreadsheet_id: str,
        credentials_info: dict[str, Any] | None = None,
        *,
        cache_ttl: int = 30,
        max_retries: int = 3,
        agcm: gspread_asyncio.AsyncioGspreadClientManager | None = None,
    ) -> None:
        self._spreadsheet_id = spreadsheet_id
        self._cache_ttl = max(0, cache_ttl)
        self._max_retries = max(1, max_retries)

        if agcm is not None:
            self._agcm = agcm
        else:
            if credentials_info is None:
                raise ValueError("credentials_info yoki agcm berilishi shart.")
            creds_snapshot = dict(credentials_info)

            def _build_credentials() -> Credentials:
                return Credentials.from_service_account_info(
                    creds_snapshot,
                    scopes=GOOGLE_SCOPES,
                )

            self._agcm = gspread_asyncio.AsyncioGspreadClientManager(_build_credentials)

        self._worksheets_cache: _CacheEntry | None = None
        self._title_cache: _CacheEntry | None = None
        self._sheet_data_cache: dict[int, _CacheEntry] = {}

    def invalidate_cache(self, sheet_id: int | None = None) -> None:
        """Clear cached sheet data (either one worksheet or the entire cache)."""
        if sheet_id is None:
            self._worksheets_cache = None
            self._title_cache = None
            self._sheet_data_cache.clear()
        else:
            self._sheet_data_cache.pop(sheet_id, None)
            self._worksheets_cache = None

    def _is_valid(self, entry: _CacheEntry | None) -> bool:
        return entry is not None and self._cache_ttl > 0 and time.monotonic() < entry.expires_at

    def _make_cache_entry(self, value: Any) -> _CacheEntry:
        return _CacheEntry(value=value, expires_at=time.monotonic() + self._cache_ttl)

    async def _run_with_retry(self, operation: Callable[[], Awaitable[T]]) -> T:
        """Execute an async Google API operation with exponential backoff on transient errors."""
        last_exc: Exception | None = None
        for attempt in range(1, self._max_retries + 1):
            try:
                return await operation()
            except gspread.exceptions.APIError as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                last_exc = exc
                if status in _RETRYABLE_STATUS_CODES and attempt < self._max_retries:
                    delay = 0.8 * (2 ** (attempt - 1))
                    logger.warning(
                        "Google Sheets API %s xatosi (urinish %s/%s). %.1fs dan keyin qayta uriniladi.",
                        status,
                        attempt,
                        self._max_retries,
                        delay,
                    )
                    await asyncio.sleep(delay)
                    continue
                raise SheetsServiceError(
                    f"Google Sheets API xatosi (kod: {status or 'noma`lum'}): {exc}"
                ) from exc
            except gspread.exceptions.WorksheetNotFound as exc:
                raise SheetNotFoundError("Tanlangan varaq topilmadi.") from exc
            except gspread.exceptions.SpreadsheetNotFound as exc:
                raise SheetsServiceError(
                    "Google jadval topilmadi. SPREADSHEET_ID va Service Account ruxsatini tekshiring."
                ) from exc
            except PermissionError as exc:
                cause = str(exc.__cause__ or exc)
                if "SERVICE_DISABLED" in cause or "has not been used in project" in cause:
                    raise SheetsServiceError(
                        "Google Cloud loyihasida Google Sheets API yoqilmagan. "
                        "Google Cloud Console -> APIs & Services -> Library bo'limidan "
                        "Google Sheets API ni yoqing."
                    ) from exc
                raise SheetsServiceError(
                    "Google jadvalga kirish huquqi yo'q (403). Service Account email manziliga "
                    "jadvalda Editor huquqi berilganini tekshiring."
                ) from exc
            except SheetsServiceError:
                raise
            except Exception as exc:
                detail = str(exc) or repr(exc)
                raise SheetsServiceError(f"Google Sheets bilan ulanishda xato: {detail}") from exc

        raise SheetsServiceError(f"Google Sheets so'rovi muvaffaqiyatsiz tugadi: {last_exc}")

    async def _open_spreadsheet(self) -> Any:
        agc = await self._agcm.authorize()
        return await agc.open_by_key(self._spreadsheet_id)

    async def _get_worksheet(self, sheet_id: int) -> Any:
        ss = await self._open_spreadsheet()
        ws = await ss.get_worksheet_by_id(sheet_id)
        if ws is None:
            raise SheetNotFoundError(f"ID={sheet_id} bo'lgan varaq topilmadi.")
        return ws

    async def get_spreadsheet_title(self, *, force_refresh: bool = False) -> str:
        """Return the Google Spreadsheet document title."""
        if not force_refresh and self._is_valid(self._title_cache):
            return str(self._title_cache.value)  # type: ignore[union-attr]

        async def _op() -> str:
            ss = await self._open_spreadsheet()
            return str(ss.title)

        title = await self._run_with_retry(_op)
        self._title_cache = self._make_cache_entry(title)
        return title

    async def list_worksheets(self, *, force_refresh: bool = False) -> list[SheetInfo]:
        """List all worksheets in the spreadsheet."""
        if not force_refresh and self._is_valid(self._worksheets_cache):
            return list(self._worksheets_cache.value)  # type: ignore[union-attr]

        async def _op() -> list[SheetInfo]:
            ss = await self._open_spreadsheet()
            worksheets = await ss.worksheets()
            return [
                SheetInfo(
                    sheet_id=int(ws.id),
                    title=str(ws.title),
                    row_count=int(ws.row_count),
                    col_count=int(ws.col_count),
                )
                for ws in worksheets
            ]

        sheets = await self._run_with_retry(_op)
        self._worksheets_cache = self._make_cache_entry(sheets)
        return list(sheets)

    async def resolve_worksheet(self, preferred_sheet_id: int | None) -> SheetInfo:
        """Resolve a user's active worksheet or fall back to the first worksheet."""
        sheets = await self.list_worksheets()
        if not sheets:
            raise SheetNotFoundError("Jadvalda birorta ham varaq mavjud emas.")
        if preferred_sheet_id is not None:
            for sheet in sheets:
                if sheet.sheet_id == preferred_sheet_id:
                    return sheet
        return sheets[0]

    async def get_sheet_data(
        self,
        sheet_id: int,
        *,
        force_refresh: bool = False,
    ) -> SheetData:
        """Fetch headers and all data rows for a worksheet."""
        cached = self._sheet_data_cache.get(sheet_id)
        if not force_refresh and self._is_valid(cached):
            return cached.value  # type: ignore[union-attr]

        async def _op() -> SheetData:
            ws = await self._get_worksheet(sheet_id)
            raw_rows: list[list[str]] = await ws.get_all_values()
            if not raw_rows:
                return SheetData(
                    sheet_id=int(ws.id),
                    title=str(ws.title),
                    headers=(),
                    rows=(),
                )

            raw_headers = raw_rows[0]
            # Normalize headers: strip spaces, deduplicate, and label unnamed non-empty columns
            headers: list[str] = []
            seen_counts: dict[str, int] = {}
            max_cols = max(len(r) for r in raw_rows)
            for idx in range(max_cols):
                base = raw_headers[idx].strip() if idx < len(raw_headers) else ""
                if not base:
                    # Only include trailing empty columns if any data row actually uses them
                    has_data = any(
                        idx < len(row) and row[idx].strip() for row in raw_rows[1:]
                    )
                    if not has_data:
                        continue
                    base = f"Ustun {idx + 1}"
                count = seen_counts.get(base, 0) + 1
                seen_counts[base] = count
                col_name = base if count == 1 else f"{base} ({count})"
                headers.append(col_name)

            # Map header positions cleanly
            col_indices: list[tuple[int, str]] = []
            seen_counts.clear()
            for idx in range(max_cols):
                base = raw_headers[idx].strip() if idx < len(raw_headers) else ""
                if not base:
                    has_data = any(
                        idx < len(row) and row[idx].strip() for row in raw_rows[1:]
                    )
                    if not has_data:
                        continue
                    base = f"Ustun {idx + 1}"
                count = seen_counts.get(base, 0) + 1
                seen_counts[base] = count
                col_name = base if count == 1 else f"{base} ({count})"
                col_indices.append((idx, col_name))

            records: list[RowRecord] = []
            for row_idx, raw_row in enumerate(raw_rows[1:], start=2):
                if not any(cell.strip() for cell in raw_row):
                    continue
                values = {
                    col_name: (raw_row[col_i] if col_i < len(raw_row) else "")
                    for col_i, col_name in col_indices
                }
                records.append(RowRecord(row_number=row_idx, values=values))

            return SheetData(
                sheet_id=int(ws.id),
                title=str(ws.title),
                headers=tuple(headers),
                rows=tuple(records),
            )

        data = await self._run_with_retry(_op)
        self._sheet_data_cache[sheet_id] = self._make_cache_entry(data)
        return data

    async def get_row(
        self,
        sheet_id: int,
        row_number: int,
        *,
        force_refresh: bool = False,
    ) -> tuple[SheetData, RowRecord]:
        """Return (SheetData, RowRecord) for a specific 1-based row number."""
        data = await self.get_sheet_data(sheet_id, force_refresh=force_refresh)
        for record in data.rows:
            if record.row_number == row_number:
                return data, record
        raise RowNotFoundError(f"#{row_number}-qator topilmadi (ehtimol allaqachon o'chirilgan).")

    async def search_rows(
        self,
        sheet_id: int,
        query: str,
        *,
        force_refresh: bool = False,
    ) -> tuple[SheetData, list[RowRecord]]:
        """Case-insensitive substring search across all columns of a worksheet."""
        data = await self.get_sheet_data(sheet_id, force_refresh=force_refresh)
        needle = query.strip().casefold()
        if not needle:
            return data, list(data.rows)

        matches = [
            record
            for record in data.rows
            if needle in str(record.row_number)
            or any(needle in value.casefold() for value in record.values.values())
        ]
        return data, matches

    async def append_row(
        self,
        sheet_id: int,
        values: Sequence[str],
        *,
        allow_formulas: bool = False,
    ) -> SheetData:
        """Append a new data row to a worksheet and invalidate cache."""
        data = await self.get_sheet_data(sheet_id, force_refresh=True)
        if not data.headers:
            raise EmptySheetHeadersError(
                "Bu varaqda ustun sarlavhalari (1-qator) mavjud emas. Avval sarlavha qo'shing."
            )

        sanitized = [
            sanitize_spreadsheet_cell(val, allow_formulas=allow_formulas)
            for val in values
        ]
        # Pad or trim to match header count
        padded = sanitized[: len(data.headers)] + [""] * max(0, len(data.headers) - len(sanitized))

        async def _op() -> None:
            ws = await self._get_worksheet(sheet_id)
            await ws.append_row(padded, value_input_option="RAW")

        await self._run_with_retry(_op)
        self.invalidate_cache(sheet_id)
        return await self.get_sheet_data(sheet_id, force_refresh=True)

    async def append_rows(
        self,
        sheet_id: int,
        rows: Sequence[Sequence[str]],
        *,
        allow_formulas: bool = False,
    ) -> SheetData:
        """Batch-append multiple rows to a worksheet that already has headers."""
        if not rows:
            return await self.get_sheet_data(sheet_id)

        data = await self.get_sheet_data(sheet_id, force_refresh=True)
        if not data.headers:
            raise EmptySheetHeadersError(
                "Bu varaqda ustun sarlavhalari (1-qator) mavjud emas. Avval sarlavha qo'shing."
            )

        width = len(data.headers)
        prepared = [
            [
                sanitize_spreadsheet_cell(val, allow_formulas=allow_formulas)
                for val in row[:width]
            ]
            + [""] * max(0, width - len(row))
            for row in rows
        ]

        async def _op() -> None:
            ws = await self._get_worksheet(sheet_id)
            await ws.append_rows(prepared, value_input_option="RAW")

        await self._run_with_retry(_op)
        self.invalidate_cache(sheet_id)
        return await self.get_sheet_data(sheet_id, force_refresh=True)

    async def ensure_headers_and_append_rows(
        self,
        sheet_id: int,
        suggested_headers: Sequence[str],
        rows: Sequence[Sequence[str]],
        *,
        allow_formulas: bool = False,
    ) -> SheetData:
        """If worksheet has no headers yet, initialize Row 1 headers, then batch-append rows."""
        data = await self.get_sheet_data(sheet_id, force_refresh=True)
        if not data.headers:
            clean_headers = [h.strip() for h in suggested_headers if h.strip()]
            if not clean_headers:
                raise EmptySheetHeadersError("Sarlavhalar aniqlanmadi.")

            width = len(clean_headers)
            prepared = [clean_headers] + [
                [
                    sanitize_spreadsheet_cell(val, allow_formulas=allow_formulas)
                    for val in row[:width]
                ]
                + [""] * max(0, width - len(row))
                for row in rows
            ]

            async def _op() -> None:
                ws = await self._get_worksheet(sheet_id)
                await ws.append_rows(prepared, value_input_option="RAW")

            await self._run_with_retry(_op)
            self.invalidate_cache(sheet_id)
            return await self.get_sheet_data(sheet_id, force_refresh=True)

        return await self.append_rows(sheet_id, rows, allow_formulas=allow_formulas)

    async def get_or_create_worksheet(
        self,
        title: str,
        headers: Sequence[str],
    ) -> SheetInfo:
        """Return an existing worksheet by title (case-insensitive) or create it with headers."""
        clean_title = title.strip()
        sheets = await self.list_worksheets()
        for sheet in sheets:
            if sheet.title.casefold() == clean_title.casefold():
                return sheet
        return await self.create_worksheet(clean_title, headers)

    async def write_report_worksheet(
        self,
        source_title: str,
        *,
        report_title: str,
        executive_summary: str,
        metrics: Sequence[tuple[str, str, str]],
        insights: Sequence[str],
        recommendations: Sequence[str],
    ) -> SheetInfo:
        """Create a new timestamped worksheet containing a structured analytical report."""
        from datetime import UTC, datetime

        stamp = datetime.now(UTC).strftime("%m-%d %H:%M")
        tab_title = f"Tahlil - {source_title[:18]} ({stamp})"
        # Guarantee uniqueness
        existing = await self.list_worksheets(force_refresh=True)
        existing_titles = {s.title.casefold() for s in existing}
        if tab_title.casefold() in existing_titles:
            stamp = datetime.now(UTC).strftime("%m-%d %H:%M:%S")
            tab_title = f"Tahlil - {source_title[:15]} ({stamp})"

        rows_to_write: list[list[str]] = [
            ["Bo'lim", "Ko'rsatkich / Mavzu", "Qiymat / Tafsilot", "Izoh"],
            ["Hisobot", report_title, f"Manba: {source_title}", f"Sana: {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')}"],
            ["Umumiy xulosa", "Xulosa", executive_summary, ""],
            ["", "", "", ""],
        ]
        for name, val, comment in metrics:
            rows_to_write.append(["KPI", name, val, comment])
        if insights:
            rows_to_write.append(["", "", "", ""])
            for idx, item in enumerate(insights, start=1):
                rows_to_write.append(["Topilma", f"#{idx}", item, ""])
        if recommendations:
            rows_to_write.append(["", "", "", ""])
            for idx, item in enumerate(recommendations, start=1):
                rows_to_write.append(["Tavsiya", f"#{idx}", item, ""])

        async def _op() -> SheetInfo:
            ss = await self._open_spreadsheet()
            ws = await ss.add_worksheet(
                title=tab_title,
                rows=max(30, len(rows_to_write) + 10),
                cols=6,
            )
            await ws.append_rows(rows_to_write, value_input_option="RAW")
            return SheetInfo(
                sheet_id=int(ws.id),
                title=str(ws.title),
                row_count=int(ws.row_count),
                col_count=int(ws.col_count),
            )

        info = await self._run_with_retry(_op)
        self.invalidate_cache()
        return info

    async def update_cell(
        self,
        sheet_id: int,
        row_number: int,
        col_index: int,
        new_value: str,
        *,
        allow_formulas: bool = False,
    ) -> tuple[SheetData, RowRecord]:
        """Update a single cell (1-based row_number >= 2, 1-based col_index >= 1)."""
        if row_number < 2:
            raise SheetsServiceError("1-qator (sarlavhalar) ni bu yerda o'zgartirib bo'lmaydi.")
        if col_index < 1:
            raise SheetsServiceError("Noto'g'ri ustun indeksi.")

        data = await self.get_sheet_data(sheet_id, force_refresh=True)
        if not any(r.row_number == row_number for r in data.rows):
            raise RowNotFoundError(f"#{row_number}-qator topilmadi.")
        if col_index > len(data.headers):
            raise SheetsServiceError("Tanlangan ustun mavjud emas.")

        safe_value = sanitize_spreadsheet_cell(new_value, allow_formulas=allow_formulas)

        async def _op() -> None:
            ws = await self._get_worksheet(sheet_id)
            await ws.update_cell(row_number, col_index, safe_value)

        await self._run_with_retry(_op)
        self.invalidate_cache(sheet_id)
        return await self.get_row(sheet_id, row_number, force_refresh=True)

    async def delete_row(self, sheet_id: int, row_number: int) -> str:
        """Delete a single data row (1-based row_number >= 2). Returns sheet title."""
        if row_number < 2:
            raise SheetsServiceError("Sarlavha qatorini (1-qator) o'chirib bo'lmaydi.")

        data, _ = await self.get_row(sheet_id, row_number, force_refresh=True)

        async def _op() -> None:
            ws = await self._get_worksheet(sheet_id)
            await ws.delete_rows(row_number)

        await self._run_with_retry(_op)
        self.invalidate_cache(sheet_id)
        return data.title

    async def create_worksheet(
        self,
        title: str,
        headers: Sequence[str],
        *,
        rows: int = 100,
    ) -> SheetInfo:
        """Create a new worksheet tab with an initial header row."""
        clean_title = title.strip()
        if not clean_title:
            raise SheetsServiceError("Varaq nomi bo'sh bo'lishi mumkin emas.")
        clean_headers = [h.strip() for h in headers if h.strip()]
        if not clean_headers:
            raise SheetsServiceError("Kamida bitta ustun sarlavhasi kiriting.")

        existing = await self.list_worksheets(force_refresh=True)
        if any(s.title.casefold() == clean_title.casefold() for s in existing):
            raise SheetsServiceError(f"«{clean_title}» nomli varaq allaqachon mavjud.")

        async def _op() -> SheetInfo:
            ss = await self._open_spreadsheet()
            ws = await ss.add_worksheet(
                title=clean_title,
                rows=max(10, rows),
                cols=max(5, len(clean_headers)),
            )
            await ws.append_row(clean_headers, value_input_option="RAW")
            return SheetInfo(
                sheet_id=int(ws.id),
                title=str(ws.title),
                row_count=int(ws.row_count),
                col_count=int(ws.col_count),
            )

        info = await self._run_with_retry(_op)
        self.invalidate_cache()
        return info

    async def delete_worksheet(self, sheet_id: int) -> str:
        """Delete an entire worksheet (guards against deleting the last remaining tab)."""
        sheets = await self.list_worksheets(force_refresh=True)
        if len(sheets) <= 1:
            raise SheetsServiceError("Jadvaldagi yagona oxirgi varaqni o'chirib bo'lmaydi.")

        target = next((s for s in sheets if s.sheet_id == sheet_id), None)
        if target is None:
            raise SheetNotFoundError("O'chiriladigan varaq topilmadi.")

        async def _op() -> None:
            ss = await self._open_spreadsheet()
            ws = await ss.get_worksheet_by_id(sheet_id)
            await ss.del_worksheet(ws)

        await self._run_with_retry(_op)
        self.invalidate_cache()
        return target.title
