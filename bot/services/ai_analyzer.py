"""Multimodal AI analyzer supporting both OpenAI API and Google Gemini Interactions API."""

from __future__ import annotations

import asyncio
import base64
import io
import logging
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal, TypeVar

from openpyxl import load_workbook
from pydantic import BaseModel, Field

from bot.models.schemas import SheetData

logger = logging.getLogger(__name__)

MediaKind = Literal["image", "audio", "document"]
ProviderName = Literal["openai", "gemini"]
SchemaT = TypeVar("SchemaT", bound=BaseModel)

_AUDIO_EXT_MAP: dict[str, str] = {
    "audio/ogg": "voice.ogg",
    "audio/opus": "voice.ogg",
    "audio/mpeg": "audio.mp3",
    "audio/mp3": "audio.mp3",
    "audio/mp4": "audio.m4a",
    "audio/m4a": "audio.m4a",
    "audio/wav": "audio.wav",
    "audio/webm": "audio.webm",
    "audio/flac": "audio.flac",
}


class AIAnalyzerError(Exception):
    """Raised when AI analysis fails or no AI provider key is configured."""


class ExtractedRowsResult(BaseModel):
    """Structured extraction of one or more spreadsheet rows from user input."""

    summary: str = Field(
        description="O'zbek tilida 1-2 jumlalik qisqa tahlil xulosasi."
    )
    suggested_headers: list[str] = Field(
        description=(
            "Faqat mavjud jadval sarlavhalari bo'sh bo'lsa, mazmunga mos ustun nomlari ro'yxati "
            "(masalan: ['Sana', 'Ism', 'Mahsulot', 'Summa', 'Izoh']). Aks holda bo'sh ro'yxat."
        ),
    )
    rows: list[list[str]] = Field(
        description=(
            "Ajratib olingan qatorlar ro'yxati. Har bir ichki ro'yxat ustunlar tartibiga "
            "aniq mos keladigan matn qiymatlaridan iborat bo'lishi kerak."
        ),
    )


class ChannelPostAnalysis(BaseModel):
    """Structured analysis of a Telegram group or channel message."""

    should_record: bool = Field(
        description=(
            "Xabar mazmunli ma'lumotga ega bo'lsa True; oddiy 'ok', 'rahmat', 'salom' "
            "yoki faqat stiker/emoji bo'lsa False."
        )
    )
    category: str = Field(
        description="Kategoriya (masalan: Buyurtma, Moliya, Yangilik, Savol, Shikoyat, E'lon, Boshqa)."
    )
    sentiment: Literal["Ijobiy", "Neytral", "Salbiy"] = Field(
        description="Xabarning umumiy ohangi."
    )
    summary: str = Field(
        description="O'zbek tilida xabarning 1-2 jumlalik aniq qisqa xulosasi."
    )
    key_entities: str = Field(
        description="Ajratib olingan muhim raqamlar, narxlar, ismlar, telefonlar, sanalar (vergul bilan)."
    )


class MetricItem(BaseModel):
    """Single KPI row inside a spreadsheet analytical report."""

    name: str = Field(description="Ko'rsatkich nomi (masalan: Jami summa, O'rtacha chek, Eng faol mijoz).")
    value: str = Field(description="Aniq hisoblangan qiymat.")
    comment: str = Field(description="Qisqa izoh.")


class SheetReportResult(BaseModel):
    """Structured executive report generated from existing spreadsheet data."""

    title: str = Field(description="Hisobot sarlavhasi (O'zbek tilida).")
    executive_summary: str = Field(
        description="Jadval bo'yicha umumiy xulosa (2-4 jumla, O'zbek tilida)."
    )
    metrics: list[MetricItem] = Field(
        description="Asosiy hisoblangan ko'rsatkichlar (KPI) ro'yxati.",
    )
    insights: list[str] = Field(
        description="Eng muhim topilmalar, tendensiyalar va anomaliyalar (3-6 ta).",
    )
    recommendations: list[str] = Field(
        description="Amaliy tavsiyalar (2-5 ta).",
    )


def _extract_xlsx_text(file_bytes: bytes, max_rows: int = 200) -> str:
    """Convert an uploaded .xlsx spreadsheet into readable text for LLM analysis."""
    wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    lines: list[str] = []
    try:
        for ws in wb.worksheets[:3]:
            lines.append(f"=== Varaq: {ws.title} ===")
            for idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                if idx > max_rows:
                    lines.append("... (qisqartirildi)")
                    break
                cells = [str(c).strip() if c is not None else "" for c in row]
                if any(cells):
                    lines.append(" | ".join(cells))
    finally:
        wb.close()
    return "\n".join(lines)


class AIAnalyzerService:
    """Async AI service supporting OpenAI (Chat Completions Parse + Whisper) and Gemini."""

    def __init__(
        self,
        *,
        provider: str = "auto",
        openai_api_key: str | None = None,
        openai_model: str = "gpt-4o-mini",
        openai_transcribe_model: str = "whisper-1",
        gemini_api_key: str | None = None,
        gemini_model: str = "gemini-3.5-flash-lite",
        openai_client: Any | None = None,
        gemini_client: Any | None = None,
    ) -> None:
        self._openai_model = openai_model
        self._openai_transcribe_model = openai_transcribe_model
        self._gemini_model = gemini_model

        clean_openai = (openai_api_key or "").strip() or None
        clean_gemini = (gemini_api_key or "").strip() or None

        self._openai_client = openai_client
        self._gemini_client = gemini_client
        self._provider: ProviderName | None = None

        wanted = provider.lower().strip()
        if wanted == "gemini" or (wanted == "auto" and (gemini_client is not None or clean_gemini)):
            if self._gemini_client is None and clean_gemini:
                from google import genai

                self._gemini_client = genai.Client(
                    api_key=clean_gemini,
                    http_options={"timeout": 45_000},
                )
            if self._gemini_client is not None:
                self._provider = "gemini"
        elif wanted == "openai" or (wanted == "auto" and (openai_client is not None or clean_openai)):
            if self._openai_client is None and clean_openai:
                from openai import AsyncOpenAI

                self._openai_client = AsyncOpenAI(api_key=clean_openai)
            if self._openai_client is not None:
                self._provider = "openai"

    @property
    def is_configured(self) -> bool:
        return self._provider is not None

    @property
    def provider(self) -> ProviderName | None:
        return self._provider

    @property
    def model(self) -> str:
        if self._provider == "openai":
            return self._openai_model
        if self._provider == "gemini":
            return self._gemini_model
        return "none"

    @property
    def provider_label(self) -> str:
        if self._provider == "openai":
            return f"OpenAI ({self._openai_model})"
        if self._provider == "gemini":
            return f"Gemini ({self._gemini_model})"
        return "Sozlanmagan"

    def _ensure_configured(self) -> ProviderName:
        if self._provider is None:
            raise AIAnalyzerError(
                "AI sozlanmagan. `.env` fayliga `OPENAI_API_KEY` (yoki `GEMINI_API_KEY`) qo'shing."
            )
        return self._provider

    async def _call_openai_structured(
        self,
        *,
        system_instruction: str,
        prompt_text: str,
        schema_cls: type[SchemaT],
        media_bytes: bytes | None = None,
        media_mime_type: str | None = None,
        media_kind: MediaKind | None = None,
    ) -> SchemaT:
        client = self._openai_client
        assert client is not None

        user_parts: list[dict[str, Any]] = []
        effective_prompt = prompt_text

        if media_bytes and media_mime_type and media_kind:
            if media_kind == "image":
                b64 = base64.b64encode(media_bytes).decode("ascii")
                user_parts.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{media_mime_type};base64,{b64}"},
                    }
                )
            elif media_kind == "audio":
                filename = _AUDIO_EXT_MAP.get(media_mime_type.lower(), "voice.ogg")
                transcription = await client.audio.transcriptions.create(
                    model=self._openai_transcribe_model,
                    file=(filename, media_bytes, media_mime_type),
                )
                transcript_text = (getattr(transcription, "text", None) or "").strip()
                if not transcript_text:
                    raise AIAnalyzerError("Ovozli xabarda nutq aniqlanmadi.")
                effective_prompt = (
                    f"{effective_prompt}\n\n"
                    f"Ovozli xabar transkripsiyasi:\n{transcript_text}"
                )
            elif media_kind == "document":
                mime = media_mime_type.lower()
                if mime == "application/pdf":
                    b64 = base64.b64encode(media_bytes).decode("ascii")
                    user_parts.append(
                        {
                            "type": "file",
                            "file": {
                                "filename": "document.pdf",
                                "file_data": f"data:application/pdf;base64,{b64}",
                            },
                        }
                    )
                elif mime == "text/csv":
                    csv_text = media_bytes.decode("utf-8-sig", errors="replace")[:30000]
                    effective_prompt = f"{effective_prompt}\n\nCSV fayl tarkibi:\n{csv_text}"
                elif "spreadsheetml" in mime:
                    xlsx_text = await asyncio.to_thread(_extract_xlsx_text, media_bytes)
                    effective_prompt = f"{effective_prompt}\n\nExcel fayl tarkibi:\n{xlsx_text}"
                else:
                    raise AIAnalyzerError(
                        "OpenAI uchun ushbu hujjat turi bevosita qo'llab-quvvatlanmaydi. "
                        "PDF, CSV, XLSX, rasm yoki ovozli xabar yuboring."
                    )

        user_parts.append({"type": "text", "text": effective_prompt})
        user_content: Any = effective_prompt if len(user_parts) == 1 else user_parts

        try:
            completion = await client.chat.completions.parse(
                model=self._openai_model,
                messages=[
                    {"role": "system", "content": system_instruction},
                    {"role": "user", "content": user_content},
                ],
                response_format=schema_cls,
            )
            message = completion.choices[0].message
            parsed = getattr(message, "parsed", None)
            if parsed is not None:
                return parsed  # type: ignore[return-value]
            content = getattr(message, "content", None)
            if content:
                return schema_cls.model_validate_json(content)
            refusal = getattr(message, "refusal", None)
            raise AIAnalyzerError(f"OpenAI bo'sh javob qaytardi: {refusal or 'noma`lum'}")
        except AIAnalyzerError:
            raise
        except Exception as exc:
            logger.exception("OpenAI API call failed")
            raise AIAnalyzerError(f"OpenAI tahlilida xatolik: {exc}") from exc

    async def _call_gemini_structured(
        self,
        *,
        system_instruction: str,
        prompt_text: str,
        schema_cls: type[SchemaT],
        media_bytes: bytes | None = None,
        media_mime_type: str | None = None,
        media_kind: MediaKind | None = None,
    ) -> SchemaT:
        client = self._gemini_client
        assert client is not None

        if media_bytes and media_mime_type and media_kind:
            payload: Any = [
                {
                    "type": media_kind,
                    "mime_type": media_mime_type,
                    "data": media_bytes,
                },
                {"type": "text", "text": prompt_text},
            ]
        else:
            payload = prompt_text

        # Build ordered fallback list so temporary 503 high-demand spikes never stall the bot
        fallback_models = [self._gemini_model]
        for candidate in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-4-hydrogen"):
            if candidate not in fallback_models:
                fallback_models.append(candidate)

        last_exc: Exception | None = None
        for idx, model_name in enumerate(fallback_models):
            def _call(target_model: str = model_name) -> Any:
                return client.interactions.create(
                    model=target_model,
                    system_instruction=system_instruction,
                    input=payload,
                    response_format={
                        "type": "text",
                        "mime_type": "application/json",
                        "schema": schema_cls.model_json_schema(),
                    },
                    store=False,
                )

            try:
                interaction = await asyncio.to_thread(_call)
                raw_json = interaction.output_text
                if not raw_json:
                    raise AIAnalyzerError("Gemini AI bo'sh javob qaytardi.")
                return schema_cls.model_validate_json(raw_json)
            except AIAnalyzerError:
                raise
            except Exception as exc:
                last_exc = exc
                err_text = str(exc).lower()
                is_transient = (
                    "503" in err_text
                    or "service_unavailable" in err_text
                    or "high demand" in err_text
                    or "429" in err_text
                    or "resource_exhausted" in err_text
                )
                if is_transient and idx + 1 < len(fallback_models):
                    logger.warning(
                        "Gemini modeli (%s) band (%s). Zaxira modelga (%s) o'tilmoqda.",
                        model_name,
                        err_text[:120],
                        fallback_models[idx + 1],
                    )
                    continue
                logger.exception("Gemini API call failed on model %s", model_name)
                raise AIAnalyzerError(f"Gemini AI tahlilida xatolik: {exc}") from exc

        raise AIAnalyzerError(f"Gemini AI tahlilida xatolik: {last_exc}")

    async def _run_structured(
        self,
        *,
        system_instruction: str,
        prompt_text: str,
        schema_cls: type[SchemaT],
        media_bytes: bytes | None = None,
        media_mime_type: str | None = None,
        media_kind: MediaKind | None = None,
    ) -> SchemaT:
        provider = self._ensure_configured()
        if provider == "openai":
            return await self._call_openai_structured(
                system_instruction=system_instruction,
                prompt_text=prompt_text,
                schema_cls=schema_cls,
                media_bytes=media_bytes,
                media_mime_type=media_mime_type,
                media_kind=media_kind,
            )
        return await self._call_gemini_structured(
            system_instruction=system_instruction,
            prompt_text=prompt_text,
            schema_cls=schema_cls,
            media_bytes=media_bytes,
            media_mime_type=media_mime_type,
            media_kind=media_kind,
        )

    async def extract_rows(
        self,
        *,
        text: str,
        headers: Sequence[str],
        media_bytes: bytes | None = None,
        media_mime_type: str | None = None,
        media_kind: MediaKind | None = None,
        source_hint: str = "",
    ) -> ExtractedRowsResult:
        """Analyze text, photo/receipt, voice, document, or forwarded post into sheet rows."""
        now_str = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
        has_headers = bool(headers)

        if has_headers:
            header_instructions = (
                f"Maqsadli Google Sheets ustunlari (tartibni ANIQ saqla, jami {len(headers)} ta ustun):\n"
                + ", ".join(f"{i + 1}. {h}" for i, h in enumerate(headers))
                + "\n\n`suggested_headers` ni bo'sh ro'yxat [] qilib qaytaring. "
                f"`rows` dagi har bir qator AYNAN {len(headers)} ta elementdan iborat bo'lsin; "
                'topilmagan ustun uchun bo\'sh matn "" qo\'ying. '
                "Agar sana ustuni bo'lsa va matnda sana ko'rsatilmagan bo'lsa, bugungi sanani yozing."
            )
        else:
            header_instructions = (
                "Google Sheets varag'i hozircha bo'sh (sarlavhalar yo'q). "
                "Kiritilgan ma'lumotga eng mos 3 dan 7 tagacha tushunarli O'zbekcha ustun nomlarini "
                "`suggested_headers` ga yozing va `rows` dagi har bir qatorni shu ustunlar tartibida to'ldiring."
            )

        system_instruction = (
            "Sen professional ma'lumot tahlilchisi va Google Sheets avtomatlashtirish yordamchisisan. "
            "Foydalanuvchi yuborgan matn, chek/rasm, ovozli xabar, hujjat yoki forward postni tahlil qilib, "
            "strukturaviy jadval qatorlariga ajratasan.\n"
            f"Joriy vaqt: {now_str}.\n"
            "Qoidalar:\n"
            "- Agar bitta xabarda yoki chekda bir nechta mahsulot/yozuv bo'lsa, har birini alohida qator qilib ajrat.\n"
            "- Raqamlar va summalarni aniq, toza formatda yoz.\n"
            "- Ovozli xabarni to'liq tushunib, asosiy faktlarni aniq ajrat.\n"
            "- `summary` maydonini har doim tushunarli O'zbek tilida yoz.\n"
            f"{header_instructions}"
        )

        prompt_parts = []
        if source_hint:
            prompt_parts.append(f"Manba: {source_hint}")
        if text.strip():
            prompt_parts.append(f"Foydalanuvchi matni:\n{text.strip()}")
        else:
            prompt_parts.append("Biriktirilgan fayl/rasm/ovozli xabarni to'liq tahlil qilib jadval qatorlariga ajrat.")
        prompt_text = "\n\n".join(prompt_parts)

        result = await self._run_structured(
            system_instruction=system_instruction,
            prompt_text=prompt_text,
            schema_cls=ExtractedRowsResult,
            media_bytes=media_bytes,
            media_mime_type=media_mime_type,
            media_kind=media_kind,
        )

        target_len = len(headers) if has_headers else len(result.suggested_headers)
        if target_len > 0:
            normalized_rows = [
                [str(v).strip() for v in row[:target_len]] + [""] * max(0, target_len - len(row))
                for row in result.rows
            ]
            result = result.model_copy(update={"rows": normalized_rows})
        return result

    async def analyze_group_message(
        self,
        *,
        source_name: str,
        author: str,
        text: str,
        media_bytes: bytes | None = None,
        media_mime_type: str | None = None,
        media_kind: MediaKind | None = None,
    ) -> ChannelPostAnalysis:
        """Analyze a Telegram group/channel post for automated Sheets logging."""
        system_instruction = (
            "Sen Telegram guruh va kanal xabarlarini tahlil qilib Google Sheets bazasiga "
            "qayd etuvchi AI tahlilchisan. Xabarni tahlil qilib kategoriya, kayfiyat, "
            "qisqa xulosa va muhim faktlarni (narx, telefon, ism, sana, mahsulot) O'zbek tilida ajrat. "
            "Agar xabar ma'nosiz qisqa javob ('ok', '+', 'salom', 'rahmat') bo'lsa, should_record=False qaytar."
        )
        prompt_text = (
            f"Guruh/Kanal: {source_name}\n"
            f"Muallif: {author}\n"
            f"Xabar matni:\n{text.strip() or '(matnsiz media)'}"
        )
        return await self._run_structured(
            system_instruction=system_instruction,
            prompt_text=prompt_text,
            schema_cls=ChannelPostAnalysis,
            media_bytes=media_bytes,
            media_mime_type=media_mime_type,
            media_kind=media_kind,
        )

    async def analyze_sheet_data(self, data: SheetData, *, max_rows: int = 400) -> SheetReportResult:
        """Analyze existing worksheet rows and generate KPIs, insights, and recommendations."""
        if not data.headers or not data.rows:
            raise AIAnalyzerError("Tahlil qilish uchun varaqda yetarli ma'lumot yo'q.")

        sample_rows = data.rows[:max_rows]
        lines = [
            f"Varaq nomi: {data.title}",
            f"Jami qatorlar: {len(data.rows)} (tahlilga olingan: {len(sample_rows)})",
            "Ustunlar: " + " | ".join(data.headers),
            "",
            "Ma'lumotlar:",
        ]
        for rec in sample_rows:
            vals = [rec.values.get(h, "").replace("\n", " ").strip() for h in data.headers]
            lines.append(f"#{rec.row_number}: " + " | ".join(vals))

        system_instruction = (
            "Sen tajribali biznes va ma'lumotlar tahlilchisisan (Senior Data Analyst). "
            "Berilgan Google Sheets ma'lumotlarini chuqur tahlil qilib:\n"
            "1) Aniq hisob-kitoblar (jami, o'rtacha, soni, eng katta/kichik, ulushlar) qil;\n"
            "2) Asosiy tendensiya, anomaliya va topilmalarni aniq faktlar bilan yoz;\n"
            "3) Amaliy va foydali tavsiyalar ber.\n"
            "Barcha javoblarni professional, lo'nda O'zbek tilida qaytar."
        )

        return await self._run_structured(
            system_instruction=system_instruction,
            prompt_text="\n".join(lines),
            schema_cls=SheetReportResult,
        )
