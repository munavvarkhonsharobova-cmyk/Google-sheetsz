"""Tests for SheetsService using a lightweight async in-memory gspread fake."""

from __future__ import annotations

from typing import Any

import pytest

from bot.services.sheets import (
    EmptySheetHeadersError,
    RowNotFoundError,
    SheetNotFoundError,
    SheetsService,
    SheetsServiceError,
)


class _FakeWorksheet:
    def __init__(self, sheet_id: int, title: str, data: list[list[str]]) -> None:
        self.id = sheet_id
        self.title = title
        self._data = [list(r) for r in data]
        self.row_count = max(100, len(self._data))
        self.col_count = max(5, max((len(r) for r in self._data), default=5))
        self.read_calls = 0

    async def get_all_values(self) -> list[list[str]]:
        self.read_calls += 1
        return [list(r) for r in self._data]

    async def append_row(self, values: list[str], value_input_option: str = "RAW") -> None:
        self._data.append(list(values))

    async def append_rows(self, values: list[list[str]], value_input_option: str = "RAW") -> None:
        for row in values:
            self._data.append(list(row))

    async def update_cell(self, row: int, col: int, value: str) -> None:
        while len(self._data) < row:
            self._data.append([])
        target = self._data[row - 1]
        while len(target) < col:
            target.append("")
        target[col - 1] = value

    async def delete_rows(self, row: int) -> None:
        del self._data[row - 1]


class _FakeSpreadsheet:
    def __init__(self, title: str, worksheets: list[_FakeWorksheet]) -> None:
        self.title = title
        self._worksheets = list(worksheets)
        self._next_id = 900

    async def worksheets(self) -> list[_FakeWorksheet]:
        return list(self._worksheets)

    async def get_worksheet_by_id(self, sheet_id: int) -> _FakeWorksheet | None:
        return next((w for w in self._worksheets if w.id == sheet_id), None)

    async def add_worksheet(self, title: str, rows: int = 100, cols: int = 10) -> _FakeWorksheet:
        self._next_id += 1
        ws = _FakeWorksheet(self._next_id, title, [])
        self._worksheets.append(ws)
        return ws

    async def del_worksheet(self, ws: _FakeWorksheet) -> None:
        self._worksheets = [w for w in self._worksheets if w.id != ws.id]


class _FakeAgc:
    def __init__(self, spreadsheet: _FakeSpreadsheet) -> None:
        self._ss = spreadsheet

    async def open_by_key(self, key: str) -> _FakeSpreadsheet:
        return self._ss


class _FakeAgcm:
    def __init__(self, spreadsheet: _FakeSpreadsheet) -> None:
        self._agc = _FakeAgc(spreadsheet)

    async def authorize(self) -> Any:
        return self._agc


def _make_service() -> tuple[SheetsService, _FakeWorksheet]:
    ws1 = _FakeWorksheet(
        10,
        "Mijozlar",
        [
            ["Ism", "Telefon", "Izoh"],
            ["Ali", "998901112233", "VIP"],
            ["", "", ""],  # empty row should be skipped
            ["Malika", "998909998877", "Toshkent"],
        ],
    )
    ws_empty = _FakeWorksheet(20, "BoshVaraq", [])
    ss = _FakeSpreadsheet("CRM 2026", [ws1, ws_empty])
    service = SheetsService(
        spreadsheet_id="fake_id_123456",
        cache_ttl=60,
        agcm=_FakeAgcm(ss),  # type: ignore[arg-type]
    )
    return service, ws1


@pytest.mark.asyncio
async def test_read_cache_and_search() -> None:
    service, ws1 = _make_service()

    assert await service.get_spreadsheet_title() == "CRM 2026"
    sheets = await service.list_worksheets()
    assert [s.title for s in sheets] == ["Mijozlar", "BoshVaraq"]

    data1 = await service.get_sheet_data(10)
    data2 = await service.get_sheet_data(10)  # served from cache
    assert ws1.read_calls == 1
    assert data1.headers == ("Ism", "Telefon", "Izoh")
    assert [r.row_number for r in data2.rows] == [2, 4]

    _, matches = await service.search_rows(10, "toshkent")
    assert len(matches) == 1
    assert matches[0].values["Ism"] == "Malika"


@pytest.mark.asyncio
async def test_crud_operations_and_guards() -> None:
    service, _ = _make_service()

    # Append sanitizes formula for regular users
    updated = await service.append_row(10, ["Jasur", "=HYPERLINK()", "Yangi"])
    assert len(updated.rows) == 3
    assert updated.rows[-1].values["Telefon"] == "'=HYPERLINK()"

    # Update single cell
    _, edited = await service.update_cell(10, row_number=2, col_index=3, new_value="Premium")
    assert edited.values["Izoh"] == "Premium"

    # Delete row
    deleted_sheet = await service.delete_row(10, row_number=2)
    assert deleted_sheet == "Mijozlar"
    after_del = await service.get_sheet_data(10)
    assert all(r.values["Ism"] != "Ali" for r in after_del.rows)

    # Guard against empty headers
    with pytest.raises(EmptySheetHeadersError):
        await service.append_row(20, ["X"])

    # Guard against missing row
    with pytest.raises(RowNotFoundError):
        await service.get_row(10, 999)

    # Guard against missing worksheet
    with pytest.raises(SheetNotFoundError):
        await service.get_sheet_data(9999)


@pytest.mark.asyncio
async def test_create_and_delete_worksheet() -> None:
    service, _ = _make_service()

    created = await service.create_worksheet("Buyurtmalar", ["ID", "Mahsulot", "Narx"])
    assert created.title == "Buyurtmalar"

    # Duplicate title rejected
    with pytest.raises(SheetsServiceError):
        await service.create_worksheet("buyurtmalar", ["A"])

    deleted = await service.delete_worksheet(created.sheet_id)
    assert deleted == "Buyurtmalar"

    # Delete second tab, then last remaining tab must be protected
    await service.delete_worksheet(20)
    with pytest.raises(SheetsServiceError):
        await service.delete_worksheet(10)


@pytest.mark.asyncio
async def test_ensure_headers_and_report_worksheet() -> None:
    service, _ = _make_service()

    # Empty worksheet gets Row 1 headers + rows automatically
    filled = await service.ensure_headers_and_append_rows(
        sheet_id=20,
        suggested_headers=["Sana", "Mahsulot", "Summa"],
        rows=[["2026-12-21", "Kofe", "25000"], ["2026-12-21", "Choy", "15000"]],
    )
    assert filled.headers == ("Sana", "Mahsulot", "Summa")
    assert len(filled.rows) == 2

    # get_or_create_worksheet returns existing or creates new
    tab1 = await service.get_or_create_worksheet("Telegram Tahlil", ["Sana", "Xulosa"])
    tab2 = await service.get_or_create_worksheet("telegram tahlil", ["Sana", "Xulosa"])
    assert tab1.sheet_id == tab2.sheet_id

    # write_report_worksheet creates new tab with report rows
    report_tab = await service.write_report_worksheet(
        source_title="Mijozlar",
        report_title="Mijozlar tahlili",
        executive_summary="Hammasi yaxshi.",
        metrics=[("Jami", "2", "ta mijoz")],
        insights=["VIP mijoz mavjud"],
        recommendations=["Yangi aksiya boshlang"],
    )
    assert report_tab.title.startswith("Tahlil - Mijozlar")
    report_data = await service.get_sheet_data(report_tab.sheet_id)
    assert report_data.headers == ("Bo'lim", "Ko'rsatkich / Mavzu", "Qiymat / Tafsilot", "Izoh")
    assert len(report_data.rows) >= 4
