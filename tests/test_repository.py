"""Tests for async SQLite BotRepository."""

from __future__ import annotations

from pathlib import Path

import pytest

from bot.db.repository import BotRepository


@pytest.mark.asyncio
async def test_user_lifecycle_and_bans(tmp_path: Path) -> None:
    repo = BotRepository(tmp_path / "test.db")
    await repo.init()
    try:
        u1 = await repo.upsert_user(1001, "ali", "Ali Valiyev")
        assert u1.user_id == 1001
        assert u1.is_banned is False
        assert u1.active_sheet_id is None

        await repo.set_active_sheet(1001, 555)
        refreshed = await repo.get_user(1001)
        assert refreshed is not None
        assert refreshed.active_sheet_id == 555

        await repo.upsert_user(1002, None, "Bobur")
        assert await repo.list_broadcast_user_ids() == [1001, 1002]

        updated = await repo.set_user_banned(1002, True)
        assert updated is True
        assert await repo.list_broadcast_user_ids() == [1001]

        stats = await repo.get_stats()
        assert stats.total_users == 2
        assert stats.banned_users == 1
        assert stats.active_24h == 2
    finally:
        await repo.close()


@pytest.mark.asyncio
async def test_permissions_and_audit_log(tmp_path: Path) -> None:
    repo = BotRepository(tmp_path / "test.db")
    await repo.init()
    try:
        perms = await repo.get_permissions()
        assert perms.allow_user_add is True
        assert perms.allow_user_delete is True
        assert perms.maintenance_mode is False

        new_del = await repo.toggle_permission("allow_user_delete")
        assert new_del is False
        assert (await repo.get_permissions()).allow_user_delete is False

        with pytest.raises(ValueError):
            await repo.toggle_permission("invalid_key")

        await repo.log_action(1001, "ali", "add_row", "Mijozlar", "Test row")
        logs = await repo.get_recent_audit_logs(limit=5)
        assert len(logs) == 1
        assert logs[0].action == "add_row"
        assert logs[0].sheet_title == "Mijozlar"
    finally:
        await repo.close()
