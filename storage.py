import asyncio
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import aiosqlite


class FortuneStore:
    def __init__(self, directory: Path):
        self.path = directory / "fortunes.sqlite3"
        self.connection = None
        self.lock = asyncio.Lock()

    async def open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = await aiosqlite.connect(self.path)
        await self.connection.execute(
            "CREATE TABLE IF NOT EXISTS fortunes ("
            "day TEXT NOT NULL, platform TEXT NOT NULL, user_id TEXT NOT NULL, "
            "fortune TEXT NOT NULL, redraw_count INTEGER NOT NULL, created_at TEXT NOT NULL, "
            "PRIMARY KEY (day, platform, user_id))"
        )
        await self.connection.commit()

    async def get(self, platform: str, user_id: str, day: date):
        async with self.lock:
            async with self.connection.execute(
                "SELECT fortune, redraw_count FROM fortunes WHERE day=? AND platform=? AND user_id=?",
                (day.isoformat(), platform, user_id),
            ) as cursor:
                row = await cursor.fetchone()
        if row is None:
            return None
        return {"fortune_data": json.loads(row[0]), "redraw_count": row[1]}

    async def save(self, platform: str, user_id: str, day: date, fortune: dict, redraw_count: int):
        async with self.lock:
            await self.connection.execute(
                "INSERT INTO fortunes VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(day, platform, user_id) DO UPDATE SET "
                "fortune=excluded.fortune, redraw_count=excluded.redraw_count, created_at=excluded.created_at",
                (
                    day.isoformat(),
                    platform,
                    user_id,
                    json.dumps(fortune, ensure_ascii=False),
                    redraw_count,
                    datetime.now().isoformat(),
                ),
            )
            await self.connection.commit()

    async def cleanup(self, today: date, keep_days: int) -> int:
        cutoff = today - timedelta(days=keep_days - 1)
        async with self.lock:
            async with self.connection.execute(
                "DELETE FROM fortunes WHERE day < ?", (cutoff.isoformat(),)
            ) as cursor:
                count = cursor.rowcount
            await self.connection.commit()
        return count

    async def close(self):
        if self.connection is not None:
            await self.connection.close()
            self.connection = None
