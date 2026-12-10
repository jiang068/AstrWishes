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

    async def save(
        self,
        platform: str,
        user_id: str,
        day: date,
        fortune: dict,
        *,
        redraw: bool = False,
        redraw_limit: int = 0,
    ) -> bool:
        fortune_json = json.dumps(fortune, ensure_ascii=False)
        created_at = datetime.now().isoformat()
        async with self.lock:
            if redraw:
                # 仅成功保存悔签时递增，并在同一条语句中检查额度。
                async with self.connection.execute(
                    "UPDATE fortunes SET fortune=?, redraw_count=redraw_count+1, created_at=? "
                    "WHERE day=? AND platform=? AND user_id=? AND redraw_count < ?",
                    (fortune_json, created_at, day.isoformat(), platform, user_id, redraw_limit),
                ) as cursor:
                    saved = cursor.rowcount == 1
            else:
                # 首次抽签固定为 0 次悔签，重复抽签保留已有记录和次数。
                async with self.connection.execute(
                    "INSERT INTO fortunes (day, platform, user_id, fortune, redraw_count, created_at) "
                    "VALUES (?, ?, ?, ?, 0, ?) ON CONFLICT(day, platform, user_id) DO NOTHING",
                    (day.isoformat(), platform, user_id, fortune_json, created_at),
                ) as cursor:
                    saved = cursor.rowcount == 1
            await self.connection.commit()
        return saved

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
