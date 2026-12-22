"""Tests for configuration validation and credential loading."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from bot.config import Settings


def _sample_creds() -> dict[str, str]:
    return {
        "type": "service_account",
        "client_email": "bot@test.iam.gserviceaccount.com",
        "private_key": "-----BEGIN PRIVATE KEY-----\nFAKE\n-----END PRIVATE KEY-----\n",
    }


def test_parse_admin_ids_variants() -> None:
    s1 = Settings(
        BOT_TOKEN="123:ABC",
        SPREADSHEET_ID="1234567890abcdef",
        ADMIN_IDS="111, 222,333",
    )
    assert s1.admin_ids == frozenset({111, 222, 333})

    s2 = Settings(
        BOT_TOKEN="123:ABC",
        SPREADSHEET_ID="1234567890abcdef",
        ADMIN_IDS="[444, 555]",
    )
    assert s2.admin_ids == frozenset({444, 555})

    s3 = Settings(
        BOT_TOKEN="123:ABC",
        SPREADSHEET_ID="1234567890abcdef",
        ADMIN_IDS="",
    )
    assert s3.admin_ids == frozenset()


def test_load_credentials_from_file(tmp_path: Path) -> None:
    creds = _sample_creds()
    cred_file = tmp_path / "credentials.json"
    cred_file.write_text(json.dumps(creds), encoding="utf-8")

    settings = Settings(
        BOT_TOKEN="123:ABC",
        SPREADSHEET_ID="1234567890abcdef",
        GOOGLE_CREDENTIALS_FILE=cred_file,
    )
    loaded = settings.load_google_credentials_info()
    assert loaded["client_email"] == creds["client_email"]


def test_load_credentials_from_base64_env() -> None:
    creds = _sample_creds()
    encoded = base64.b64encode(json.dumps(creds).encode("utf-8")).decode("ascii")

    settings = Settings(
        BOT_TOKEN="123:ABC",
        SPREADSHEET_ID="1234567890abcdef",
        GOOGLE_CREDENTIALS_JSON=encoded,
    )
    loaded = settings.load_google_credentials_info()
    assert loaded["client_email"] == creds["client_email"]


def test_load_credentials_missing_file_raises(tmp_path: Path) -> None:
    settings = Settings(
        BOT_TOKEN="123:ABC",
        SPREADSHEET_ID="1234567890abcdef",
        GOOGLE_CREDENTIALS_FILE=tmp_path / "missing.json",
    )
    with pytest.raises(FileNotFoundError):
        settings.load_google_credentials_info()
