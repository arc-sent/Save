import aiosqlite
from datetime import datetime

from config.settings import settings

DB_PATH = settings.DB_PATH


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id    INTEGER UNIQUE NOT NULL,
                username   TEXT,
                first_name TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS requests (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id   INTEGER NOT NULL,
                url       TEXT,
                platform  TEXT,
                status    TEXT NOT NULL,
                error_msg TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await db.execute("""
            CREATE TABLE IF NOT EXISTS subscriptions (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id  TEXT NOT NULL UNIQUE,
                title       TEXT NOT NULL,
                url         TEXT NOT NULL,
                is_required INTEGER NOT NULL DEFAULT 1
            )
        """)
        await db.commit()


async def upsert_user(user_id: int, username: str | None, first_name: str | None) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO users (user_id, username, first_name)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username   = excluded.username,
                first_name = excluded.first_name
            """,
            (user_id, username, first_name),
        )
        await db.commit()


async def log_request(
    user_id: int,
    url: str,
    platform: str,
    status: str,
    error_msg: str | None = None,
) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO requests (user_id, url, platform, status, error_msg) VALUES (?, ?, ?, ?, ?)",
            (user_id, url, platform, status, error_msg),
        )
        await db.commit()


async def get_stats() -> dict:
    async with aiosqlite.connect(DB_PATH) as db:
        async def scalar(sql: str, params: tuple = ()) -> int:
            cur = await db.execute(sql, params)
            row = await cur.fetchone()
            return row[0] if row else 0

        today = datetime.now().strftime("%Y-%m-%d")
        return {
            "total_users":    await scalar("SELECT COUNT(*) FROM users"),
            "total_requests": await scalar("SELECT COUNT(*) FROM requests"),
            "success":        await scalar("SELECT COUNT(*) FROM requests WHERE status = 'success'"),
            "fail":           await scalar("SELECT COUNT(*) FROM requests WHERE status = 'fail'"),
            "today_requests": await scalar(
                "SELECT COUNT(*) FROM requests WHERE DATE(created_at) = ?", (today,)
            ),
            "today_success":  await scalar(
                "SELECT COUNT(*) FROM requests WHERE status = 'success' AND DATE(created_at) = ?",
                (today,),
            ),
        }


async def get_all_user_ids() -> list[int]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT user_id FROM users")
        rows = await cur.fetchall()
        return [r[0] for r in rows]


async def get_subscriptions() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT id, channel_id, title, url, is_required FROM subscriptions ORDER BY id"
        )
        rows = await cur.fetchall()
        return [
            {"id": r[0], "channel_id": r[1], "title": r[2], "url": r[3], "is_required": bool(r[4])}
            for r in rows
        ]


async def get_required_subscriptions() -> list[dict]:
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT id, channel_id, title, url FROM subscriptions WHERE is_required = 1"
        )
        rows = await cur.fetchall()
        return [{"id": r[0], "channel_id": r[1], "title": r[2], "url": r[3]} for r in rows]


async def add_subscription(channel_id: str, title: str, url: str, is_required: bool) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO subscriptions (channel_id, title, url, is_required)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(channel_id) DO UPDATE SET
                title = excluded.title,
                url = excluded.url,
                is_required = excluded.is_required
            """,
            (channel_id, title, url, int(is_required)),
        )
        await db.commit()


async def remove_subscription(sub_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM subscriptions WHERE id = ?", (sub_id,))
        await db.commit()
