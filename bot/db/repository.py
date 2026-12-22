"""Async SQLite repository for users, permissions, and audit trail."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import aiosqlite

from bot.models.schemas import AuditEntry, BotPermissions, UserRecord, UserStats

_DEFAULT_SETTINGS: dict[str, str] = {
    "allow_user_add": "1",
    "allow_user_edit": "1",
    "allow_user_delete": "1",
    "allow_user_export": "1",
    "maintenance_mode": "0",
}

_ALLOWED_PERMISSION_KEYS = frozenset(_DEFAULT_SETTINGS.keys())


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class BotRepository:
    """Async SQLite data access layer."""

    def __init__(self, db_path: Path | str) -> None:
        self._db_path = Path(db_path)
        self._conn: aiosqlite.Connection | None = None

    async def init(self) -> None:
        """Open connection, enable WAL mode, and initialize schema."""
        if str(self._db_path) != ":memory:":
            self._db_path.parent.mkdir(parents=True, exist_ok=True)

        self._conn = await aiosqlite.connect(str(self._db_path))
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA foreign_keys=ON;")

        await self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id         INTEGER PRIMARY KEY,
                username        TEXT,
                full_name       TEXT NOT NULL,
                is_banned       INTEGER NOT NULL DEFAULT 0,
                active_sheet_id INTEGER,
                created_at      TEXT NOT NULL,
                last_seen_at    TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_logs (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL,
                username    TEXT,
                action      TEXT NOT NULL,
                sheet_title TEXT NOT NULL DEFAULT '',
                details     TEXT NOT NULL DEFAULT '',
                created_at  TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at
                ON audit_logs (created_at DESC);
            """
        )

        for key, default_val in _DEFAULT_SETTINGS.items():
            await self._conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, default_val),
            )
        await self._conn.commit()

    async def close(self) -> None:
        """Close the database connection cleanly."""
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def _db(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("BotRepository hali ishga tushirilmagan (init() chaqirilmagan).")
        return self._conn

    @staticmethod
    def _row_to_user(row: aiosqlite.Row) -> UserRecord:
        return UserRecord(
            user_id=int(row["user_id"]),
            username=row["username"],
            full_name=row["full_name"],
            is_banned=bool(row["is_banned"]),
            active_sheet_id=row["active_sheet_id"],
            created_at=row["created_at"],
            last_seen_at=row["last_seen_at"],
        )

    async def upsert_user(
        self,
        user_id: int,
        username: str | None,
        full_name: str,
    ) -> UserRecord:
        """Create or update a user's profile and last-seen timestamp."""
        now = _utc_now_iso()
        await self._db.execute(
            """
            INSERT INTO users (user_id, username, full_name, created_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                full_name = excluded.full_name,
                last_seen_at = excluded.last_seen_at
            """,
            (user_id, username, full_name, now, now),
        )
        await self._db.commit()
        user = await self.get_user(user_id)
        assert user is not None
        return user

    async def get_user(self, user_id: int) -> UserRecord | None:
        async with self._db.execute(
            "SELECT * FROM users WHERE user_id = ?",
            (user_id,),
        ) as cursor:
            row = await cursor.fetchone()
            return self._row_to_user(row) if row is not None else None

    async def set_active_sheet(self, user_id: int, sheet_id: int | None) -> None:
        await self._db.execute(
            "UPDATE users SET active_sheet_id = ? WHERE user_id = ?",
            (sheet_id, user_id),
        )
        await self._db.commit()

    async def set_user_banned(self, user_id: int, banned: bool) -> bool:
        """Set ban flag for a user. Returns True if a user row was updated."""
        cursor = await self._db.execute(
            "UPDATE users SET is_banned = ? WHERE user_id = ?",
            (1 if banned else 0, user_id),
        )
        await self._db.commit()
        return cursor.rowcount > 0

    async def list_users(self, limit: int = 100, offset: int = 0) -> list[UserRecord]:
        async with self._db.execute(
            "SELECT * FROM users ORDER BY last_seen_at DESC LIMIT ? OFFSET ?",
            (limit, offset),
        ) as cursor:
            rows = await cursor.fetchall()
            return [self._row_to_user(row) for row in rows]

    async def list_broadcast_user_ids(self) -> list[int]:
        """Return all non-banned user IDs for admin broadcasts."""
        async with self._db.execute(
            "SELECT user_id FROM users WHERE is_banned = 0 ORDER BY user_id ASC"
        ) as cursor:
            rows = await cursor.fetchall()
            return [int(row["user_id"]) for row in rows]

    async def get_permissions(self) -> BotPermissions:
        async with self._db.execute("SELECT key, value FROM settings") as cursor:
            rows = await cursor.fetchall()
        data = {str(row["key"]): str(row["value"]) for row in rows}
        return BotPermissions(
            allow_user_add=data.get("allow_user_add", "1") == "1",
            allow_user_edit=data.get("allow_user_edit", "1") == "1",
            allow_user_delete=data.get("allow_user_delete", "0") == "1",
            allow_user_export=data.get("allow_user_export", "1") == "1",
            maintenance_mode=data.get("maintenance_mode", "0") == "1",
        )

    async def toggle_permission(self, key: str) -> bool:
        """Flip a boolean permission flag and return its new boolean value."""
        if key not in _ALLOWED_PERMISSION_KEYS:
            raise ValueError(f"Noma'lum sozlama kaliti: {key}")

        async with self._db.execute(
            "SELECT value FROM settings WHERE key = ?",
            (key,),
        ) as cursor:
            row = await cursor.fetchone()
        current = (str(row["value"]) if row else _DEFAULT_SETTINGS[key]) == "1"
        new_value = not current

        await self._db.execute(
            """
            INSERT INTO settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, "1" if new_value else "0"),
        )
        await self._db.commit()
        return new_value

    async def log_action(
        self,
        user_id: int,
        username: str | None,
        action: str,
        sheet_title: str = "",
        details: str = "",
    ) -> None:
        """Persist an audit log entry."""
        await self._db.execute(
            """
            INSERT INTO audit_logs (user_id, username, action, sheet_title, details, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, username, action, sheet_title, details[:300], _utc_now_iso()),
        )
        await self._db.commit()

    async def get_recent_audit_logs(self, limit: int = 15) -> list[AuditEntry]:
        async with self._db.execute(
            "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?",
            (limit,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [
            AuditEntry(
                id=int(row["id"]),
                user_id=int(row["user_id"]),
                username=row["username"],
                action=row["action"],
                sheet_title=row["sheet_title"],
                details=row["details"],
                created_at=row["created_at"],
            )
            for row in rows
        ]

    async def get_stats(self) -> UserStats:
        cutoff_24h = (datetime.now(UTC) - timedelta(hours=24)).isoformat(timespec="seconds")
        async with self._db.execute("SELECT COUNT(*) AS cnt FROM users") as c1:
            total_users = int((await c1.fetchone())["cnt"])  # type: ignore[index]
        async with self._db.execute(
            "SELECT COUNT(*) AS cnt FROM users WHERE last_seen_at >= ?",
            (cutoff_24h,),
        ) as c2:
            active_24h = int((await c2.fetchone())["cnt"])  # type: ignore[index]
        async with self._db.execute(
            "SELECT COUNT(*) AS cnt FROM users WHERE is_banned = 1"
        ) as c3:
            banned_users = int((await c3.fetchone())["cnt"])  # type: ignore[index]
        async with self._db.execute("SELECT COUNT(*) AS cnt FROM audit_logs") as c4:
            total_audit_events = int((await c4.fetchone())["cnt"])  # type: ignore[index]

        return UserStats(
            total_users=total_users,
            active_24h=active_24h,
            banned_users=banned_users,
            total_audit_events=total_audit_events,
        )
