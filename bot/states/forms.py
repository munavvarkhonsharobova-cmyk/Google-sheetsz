"""Aiogram FSM StatesGroups for interactive user and admin flows."""

from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class AddRowStates(StatesGroup):
    """Step-by-step row creation driven dynamically by worksheet headers."""

    entering_field = State()
    confirming = State()


class EditRowStates(StatesGroup):
    """Single-cell edit flow for an existing row."""

    entering_value = State()


class SearchStates(StatesGroup):
    """Waiting for a search query against the active worksheet."""

    entering_query = State()


class CreateSheetStates(StatesGroup):
    """Admin flow to create a new worksheet tab with headers."""

    entering_title = State()
    entering_headers = State()


class AdminBroadcastStates(StatesGroup):
    """Admin flow to compose and confirm a broadcast message."""

    entering_message = State()
    confirming = State()


class AIAnalyzeStates(StatesGroup):
    """AI multimodal extraction and report confirmation states."""

    waiting_input = State()
    confirming_rows = State()
    confirming_report = State()
