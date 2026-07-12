import logging
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite

from config import settings

logger = logging.getLogger(__name__)

DEFAULT_LAT = settings.default_lat
DEFAULT_LON = settings.default_lon


async def init_db() -> None:
    Path(settings.db_path).parent.mkdir(parents=True, exist_ok=True)

    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            f"""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                street TEXT,
                house TEXT,
                lat REAL NOT NULL DEFAULT {DEFAULT_LAT},
                lon REAL NOT NULL DEFAULT {DEFAULT_LON},
                utility_notify INTEGER NOT NULL DEFAULT 1,
                steam_notify INTEGER NOT NULL DEFAULT 1
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_news (
                url TEXT PRIMARY KEY,
                parsed_at TIMESTAMP NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS steam_digests (
                digest_date TEXT PRIMARY KEY,
                sent_at TIMESTAMP NOT NULL
            )
            """
        )

        # Migration for existing DBs created before steam_notify.
        async with db.execute("PRAGMA table_info(users)") as cursor:
            columns = {row[1] for row in await cursor.fetchall()}
        if "steam_notify" not in columns:
            await db.execute(
                "ALTER TABLE users ADD COLUMN steam_notify INTEGER NOT NULL DEFAULT 1"
            )

        await db.commit()
    logger.info("Database initialized at %s", settings.db_path)


async def register_user(user_id: int) -> None:
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            """
            INSERT OR IGNORE INTO users (user_id, lat, lon, utility_notify, steam_notify)
            VALUES (?, ?, ?, 1, 1)
            """,
            (user_id, DEFAULT_LAT, DEFAULT_LON),
        )
        await db.commit()


async def get_user(user_id: int) -> dict | None:
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            return dict(row) if row else None


async def update_user_address(user_id: int, street: str, house: str) -> None:
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            """
            UPDATE users SET street = ?, house = ?
            WHERE user_id = ?
            """,
            (street.strip(), house.strip(), user_id),
        )
        await db.commit()


async def toggle_utility_notify(user_id: int) -> int:
    async with aiosqlite.connect(settings.db_path) as db:
        async with db.execute(
            "SELECT utility_notify FROM users WHERE user_id = ?", (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if not row:
                return 0

            new_value = 0 if row[0] else 1
            await db.execute(
                "UPDATE users SET utility_notify = ? WHERE user_id = ?",
                (new_value, user_id),
            )
            await db.commit()
            return new_value


async def get_active_users() -> list[dict]:
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            """
            SELECT * FROM users
            WHERE utility_notify = 1
              AND street IS NOT NULL
              AND street != ''
              AND house IS NOT NULL
              AND house != ''
            """
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


async def is_news_processed(url: str) -> bool:
    async with aiosqlite.connect(settings.db_path) as db:
        async with db.execute(
            "SELECT 1 FROM processed_news WHERE url = ?", (url,)
        ) as cursor:
            return await cursor.fetchone() is not None


async def add_processed_news(url: str) -> None:
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            """
            INSERT OR IGNORE INTO processed_news (url, parsed_at)
            VALUES (?, ?)
            """,
            (url, datetime.now(timezone.utc).isoformat()),
        )
        await db.commit()


async def toggle_steam_notify(user_id: int) -> int:
    async with aiosqlite.connect(settings.db_path) as db:
        async with db.execute(
            "SELECT steam_notify FROM users WHERE user_id = ?", (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
            if not row:
                return 0

            new_value = 0 if row[0] else 1
            await db.execute(
                "UPDATE users SET steam_notify = ? WHERE user_id = ?",
                (new_value, user_id),
            )
            await db.commit()
            return new_value


async def get_steam_users() -> list[dict]:
    async with aiosqlite.connect(settings.db_path) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT * FROM users WHERE steam_notify = 1"
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(row) for row in rows]


def _today_local() -> str:
    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("Asia/Yekaterinburg")).date().isoformat()


async def is_steam_digest_sent_today() -> bool:
    digest_date = _today_local()
    async with aiosqlite.connect(settings.db_path) as db:
        async with db.execute(
            "SELECT 1 FROM steam_digests WHERE digest_date = ?",
            (digest_date,),
        ) as cursor:
            return await cursor.fetchone() is not None


async def mark_steam_digest_sent() -> None:
    digest_date = _today_local()
    async with aiosqlite.connect(settings.db_path) as db:
        await db.execute(
            """
            INSERT OR REPLACE INTO steam_digests (digest_date, sent_at)
            VALUES (?, ?)
            """,
            (digest_date, datetime.now(timezone.utc).isoformat()),
        )
        await db.commit()
