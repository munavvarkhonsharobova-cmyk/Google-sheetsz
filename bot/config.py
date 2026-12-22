"""Typed application configuration loaded from environment variables."""

from __future__ import annotations

import base64
import binascii
import json
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings validated via Pydantic."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    bot_token: SecretStr = Field(..., alias="BOT_TOKEN")
    admin_ids: Annotated[frozenset[int], NoDecode] = Field(
        default_factory=frozenset,
        alias="ADMIN_IDS",
    )
    spreadsheet_id: str = Field(..., alias="SPREADSHEET_ID", min_length=10)
    google_credentials_file: Path = Field(
        default=Path("credentials.json"),
        alias="GOOGLE_CREDENTIALS_FILE",
    )
    google_credentials_json: str = Field(
        default="",
        alias="GOOGLE_CREDENTIALS_JSON",
    )
    database_path: Path = Field(
        default=Path("data/bot.db"),
        alias="DATABASE_PATH",
    )
    sheets_cache_ttl: int = Field(
        default=30,
        ge=0,
        le=3600,
        alias="SHEETS_CACHE_TTL",
    )
    page_size: int = Field(
        default=5,
        ge=1,
        le=20,
        alias="PAGE_SIZE",
    )
    throttle_rate: float = Field(
        default=0.6,
        ge=0.0,
        le=10.0,
        alias="THROTTLE_RATE",
    )
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    # AI configuration: supports OpenAI and Gemini (auto-detects whichever key is provided)
    ai_provider: str = Field(default="auto", alias="AI_PROVIDER")
    openai_api_key: SecretStr | None = Field(default=None, alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL")
    openai_transcribe_model: str = Field(default="whisper-1", alias="OPENAI_TRANSCRIBE_MODEL")
    gemini_api_key: SecretStr | None = Field(default=None, alias="GEMINI_API_KEY")
    gemini_model: str = Field(default="gemini-3.5-flash-lite", alias="GEMINI_MODEL")
    ai_group_auto_save: bool = Field(default=True, alias="AI_GROUP_AUTO_SAVE")
    ai_group_sheet_title: str = Field(default="Telegram Tahlil", alias="AI_GROUP_SHEET_TITLE")

    @field_validator("openai_api_key", "gemini_api_key", mode="before")
    @classmethod
    def _empty_secret_to_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("ai_provider")
    @classmethod
    def _normalize_ai_provider(cls, value: str) -> str:
        provider = value.lower().strip()
        if provider not in {"auto", "openai", "gemini"}:
            raise ValueError("AI_PROVIDER faqat 'auto', 'openai' yoki 'gemini' bo'lishi kerak.")
        return provider

    @field_validator("admin_ids", mode="before")
    @classmethod
    def _parse_admin_ids(cls, value: Any) -> frozenset[int]:
        if value is None or value == "":
            return frozenset()
        if isinstance(value, (set, frozenset, list, tuple)):
            return frozenset(int(v) for v in value)
        if isinstance(value, int):
            return frozenset({value})
        if isinstance(value, str):
            raw = value.strip()
            if not raw:
                return frozenset()
            if raw.startswith("[") and raw.endswith("]"):
                parsed = json.loads(raw)
                return frozenset(int(v) for v in parsed)
            ids = [part.strip() for part in raw.split(",") if part.strip()]
            return frozenset(int(item) for item in ids)
        raise ValueError("ADMIN_IDS vergul bilan ajratilgan sonlar bo'lishi kerak.")

    @field_validator("log_level")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        level = value.upper().strip()
        allowed = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
        if level not in allowed:
            raise ValueError(f"LOG_LEVEL quyidagilardan biri bo'lishi kerak: {', '.join(sorted(allowed))}")
        return level

    def load_google_credentials_info(self) -> dict[str, Any]:
        """Load Service Account JSON from env string (raw/base64) or file path."""
        raw = self.google_credentials_json.strip()
        info: dict[str, Any]
        if raw:
            try:
                info = json.loads(raw)
            except json.JSONDecodeError:
                try:
                    compact_b64 = "".join(raw.split())
                    decoded = base64.b64decode(compact_b64).decode("utf-8")
                    info = json.loads(decoded)
                except (binascii.Error, UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ValueError(
                        "GOOGLE_CREDENTIALS_JSON yaroqli JSON yoki base64-encoded JSON emas."
                    ) from exc
        else:
            cred_path = self.google_credentials_file
            if not cred_path.exists():
                raise FileNotFoundError(
                    f"Google Service Account fayli topilmadi: {cred_path.resolve()}. "
                    "credentials.json faylini joylang yoki GOOGLE_CREDENTIALS_JSON ni sozlang."
                )
            try:
                info = json.loads(cred_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{cred_path} yaroqli JSON formatda emas.") from exc

        required_keys = {"type", "client_email", "private_key"}
        missing = required_keys - info.keys()
        if missing:
            raise ValueError(
                f"Google Service Account kalitida kerakli maydonlar yo'q: {', '.join(sorted(missing))}"
            )
        return info


def load_settings() -> Settings:
    """Instantiate and validate Settings."""
    return Settings()  # type: ignore[call-arg]
