"""Tests for AIAnalyzerService supporting both OpenAI and Gemini backends."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import pytest

from bot.models.schemas import RowRecord, SheetData
from bot.services.ai_analyzer import (
    AIAnalyzerError,
    AIAnalyzerService,
    ChannelPostAnalysis,
    ExtractedRowsResult,
    MetricItem,
    SheetReportResult,
)

# ---------------------- Fake Gemini Client ----------------------


@dataclass
class _FakeInteraction:
    output_text: str


class _FakeInteractionsResource:
    def __init__(self, response_json: str) -> None:
        self._response_json = response_json
        self.last_kwargs: dict[str, Any] = {}

    def create(self, **kwargs: Any) -> _FakeInteraction:
        self.last_kwargs = kwargs
        return _FakeInteraction(output_text=self._response_json)


class _FakeGenAIClient:
    def __init__(self, response_json: str) -> None:
        self.interactions = _FakeInteractionsResource(response_json)


# ---------------------- Fake OpenAI Client ----------------------


@dataclass
class _FakeOpenAIMessage:
    parsed: Any
    content: str | None = None
    refusal: str | None = None


@dataclass
class _FakeOpenAIChoice:
    message: _FakeOpenAIMessage


@dataclass
class _FakeOpenAICompletion:
    choices: list[_FakeOpenAIChoice]


@dataclass
class _FakeTranscription:
    text: str


class _FakeOpenAICompletions:
    def __init__(self, parsed_obj: Any) -> None:
        self._parsed_obj = parsed_obj
        self.last_kwargs: dict[str, Any] = {}

    async def parse(self, **kwargs: Any) -> _FakeOpenAICompletion:
        self.last_kwargs = kwargs
        return _FakeOpenAICompletion(choices=[_FakeOpenAIChoice(message=_FakeOpenAIMessage(parsed=self._parsed_obj))])


class _FakeOpenAIChat:
    def __init__(self, parsed_obj: Any) -> None:
        self.completions = _FakeOpenAICompletions(parsed_obj)


class _FakeOpenAITranscriptions:
    def __init__(self, transcript: str) -> None:
        self._transcript = transcript
        self.last_kwargs: dict[str, Any] = {}

    async def create(self, **kwargs: Any) -> _FakeTranscription:
        self.last_kwargs = kwargs
        return _FakeTranscription(text=self._transcript)


class _FakeOpenAIAudio:
    def __init__(self, transcript: str) -> None:
        self.transcriptions = _FakeOpenAITranscriptions(transcript)


class _FakeOpenAIClient:
    def __init__(self, parsed_obj: Any, transcript: str = "") -> None:
        self.chat = _FakeOpenAIChat(parsed_obj)
        self.audio = _FakeOpenAIAudio(transcript)


# ---------------------- Tests ----------------------


@pytest.mark.asyncio
async def test_unconfigured_ai_raises() -> None:
    service = AIAnalyzerService()
    assert service.is_configured is False
    assert service.provider is None
    with pytest.raises(AIAnalyzerError):
        await service.extract_rows(text="Ali 50000", headers=["Ism", "Summa"])


@pytest.mark.asyncio
async def test_openai_extract_rows_image_and_voice() -> None:
    expected = ExtractedRowsResult(
        summary="Chekdan 2 ta mahsulot ajratildi.",
        suggested_headers=[],
        rows=[["Kofe", "25000", "Naqd"], ["Choy", "15000"]],
    )
    fake_openai = _FakeOpenAIClient(expected, transcript="Kofe 25000 naqd va choy 15000")
    service = AIAnalyzerService(provider="openai", openai_model="gpt-4o-mini", openai_client=fake_openai)
    assert service.provider == "openai"
    assert service.provider_label == "OpenAI (gpt-4o-mini)"

    # Image vision extraction
    res_img = await service.extract_rows(
        text="Chek",
        headers=["Mahsulot", "Summa", "Usul"],
        media_bytes=b"\xff\xd8\xff",
        media_mime_type="image/jpeg",
        media_kind="image",
    )
    assert res_img.rows[1] == ["Choy", "15000", ""]
    user_content = fake_openai.chat.completions.last_kwargs["messages"][1]["content"]
    assert isinstance(user_content, list)
    assert user_content[0]["type"] == "image_url"

    # Voice transcription -> extraction
    res_voice = await service.extract_rows(
        text="",
        headers=["Mahsulot", "Summa", "Usul"],
        media_bytes=b"OggS...",
        media_mime_type="audio/ogg",
        media_kind="audio",
    )
    assert len(res_voice.rows) == 2
    assert fake_openai.audio.transcriptions.last_kwargs["model"] == "whisper-1"
    assert "Kofe 25000" in fake_openai.chat.completions.last_kwargs["messages"][1]["content"]


@pytest.mark.asyncio
async def test_openai_group_and_sheet_report() -> None:
    group_res = ChannelPostAnalysis(
        should_record=True,
        category="Buyurtma",
        sentiment="Ijobiy",
        summary="3 ta noutbuk buyurtmasi.",
        key_entities="3 ta noutbuk, +998901234567",
    )
    service_g = AIAnalyzerService(provider="openai", openai_client=_FakeOpenAIClient(group_res))
    parsed_g = await service_g.analyze_group_message(
        source_name="Savdo",
        author="Olim",
        text="3 ta noutbuk kerak",
    )
    assert parsed_g.category == "Buyurtma"

    report_res = SheetReportResult(
        title="Sotuvlar hisoboti",
        executive_summary="Jami 2 ta sotuv.",
        metrics=[MetricItem(name="Jami", value="350 000", comment="2 qator")],
        insights=["Vali eng katta xaridor."],
        recommendations=["Aksiya o'tkazing."],
    )
    service_r = AIAnalyzerService(provider="openai", openai_client=_FakeOpenAIClient(report_res))
    data = SheetData(
        sheet_id=1,
        title="Sotuvlar",
        headers=("Ism", "Summa"),
        rows=(
            RowRecord(row_number=2, values={"Ism": "Ali", "Summa": "150000"}),
            RowRecord(row_number=3, values={"Ism": "Vali", "Summa": "200000"}),
        ),
    )
    report = await service_r.analyze_sheet_data(data)
    assert report.metrics[0].value == "350 000"


@pytest.mark.asyncio
async def test_gemini_fallback_backend() -> None:
    payload = json.dumps(
        {
            "summary": "2 ta buyurtma ajratildi.",
            "suggested_headers": [],
            "rows": [["Ali", "150000", "Naqd"], ["Vali", "200000"]],
        }
    )
    fake_gemini = _FakeGenAIClient(payload)
    service = AIAnalyzerService(provider="auto", gemini_client=fake_gemini)
    assert service.provider == "gemini"

    res = await service.extract_rows(
        text="Ali 150000 naqd, Vali 200000",
        headers=["Ism", "Summa", "To'lov turi"],
    )
    assert res.rows[1] == ["Vali", "200000", ""]
    assert fake_gemini.interactions.last_kwargs["model"] == "gemini-3.5-flash-lite"
