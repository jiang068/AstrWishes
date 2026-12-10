import asyncio
import json
import random
from datetime import date
from urllib.parse import urlparse
from weakref import WeakValueDictionary

from .config import Settings
from .storage import FortuneStore


class FortuneCatalog:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.texts = json.loads(settings.json_path.read_text(encoding="utf-8-sig"))
        for level, weight in settings.levels:
            if weight == 0:
                continue
            entries = self.texts[str(level)]
            if not isinstance(entries, list) or not entries:
                raise ValueError(f"签文文件中 {level} 星级应配置非空列表")
            for entry in entries:
                for key in ("fortuneSummary", "signText", "unsignText"):
                    if not isinstance(entry[key], str) or not entry[key].strip():
                        raise ValueError(f"{level} 星级的 {key} 应为非空文字")
        if not settings.bg_path.is_dir():
            raise FileNotFoundError(f"背景图目录不存在：{settings.bg_path}")
        self.backgrounds = []
        for path in sorted(settings.bg_path.rglob("*")):
            if not path.is_file():
                continue
            if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".bmp"}:
                self.backgrounds.append(str(path.resolve()))
            elif path.suffix.lower() == ".txt":
                for line in path.read_text(encoding="utf-8-sig").splitlines():
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if urlparse(line).scheme not in {"http", "https"} or not urlparse(line).netloc:
                        raise ValueError(f"背景图列表包含无效 URL：{path}：{line}")
                    self.backgrounds.append(line)
        if not self.backgrounds:
            raise ValueError(f"背景图目录中没有图片或图片地址：{settings.bg_path}")

    def pick(self) -> dict:
        levels, weights = zip(*self.settings.levels)
        level = random.choices(levels, weights=weights, k=1)[0]
        entry = dict(random.choice(self.texts[str(level)]))
        entry.update(
            level=level,
            luckyStar="★" * level + "☆" * (7 - level),
            backgroundImage=random.choice(self.backgrounds),
        )
        return entry


class FortuneService:
    def __init__(self, settings: Settings, store: FortuneStore, renderer):
        self.settings = settings
        self.store = store
        self.renderer = renderer
        self.catalog = FortuneCatalog(settings)
        self.user_locks = WeakValueDictionary()
        self.cleanup_lock = asyncio.Lock()
        self.last_cleanup = None

    async def draw(
        self, platform: str, user_id: str, name: str, avatar_url: str = "", redraw: bool = False
    ):
        today = date.today()
        if self.settings["enable_auto_cleanup"]:
            async with self.cleanup_lock:
                if self.last_cleanup != today:
                    await self.store.cleanup(today, self.settings["keep_days"])
                    self.last_cleanup = today
        key = (platform, user_id)
        lock = self.user_locks.setdefault(key, asyncio.Lock())
        async with lock:
            record = await self.store.get(platform, user_id, today)
            if redraw:
                if record is None:
                    return "你今天还没抽过运势呢！请先发送【运势】。"
                if record["redraw_count"] >= self.settings["redraw_limit"]:
                    return self.settings["redraw_empty_message"]
            fortune = record["fortune_data"] if record and not redraw else self.catalog.pick()
            image = await self.renderer.card(fortune, name, today, avatar_url)
            if record is None or redraw:
                saved = await self.store.save(
                    platform,
                    user_id,
                    today,
                    fortune,
                    redraw=redraw,
                    redraw_limit=self.settings["redraw_limit"],
                )
                if not saved:
                    if redraw:
                        return self.settings["redraw_empty_message"]
                    record = await self.store.get(platform, user_id, today)
                    if record is None:
                        raise RuntimeError("首次抽签保存后未找到当日运势记录")
                    return await self.renderer.card(record["fortune_data"], name, today, avatar_url)
            return image
