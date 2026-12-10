import asyncio
import hashlib
import json
import shutil
from datetime import date, timedelta
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from fontTools.ttLib import TTFont
from PIL import Image

from astrwishs.config import ROOT, STATIC_DIR, Settings, resolve_path
from astrwishs.draw import FortuneRenderer, wrap_text
from astrwishs.fortune import FortuneCatalog, FortuneService
from astrwishs.storage import FortuneStore

WORK = ROOT / ".work" / "tests"


@pytest.fixture
def resources():
    directory = WORK / uuid4().hex
    backgrounds = directory / "backgrounds"
    backgrounds.mkdir(parents=True)
    shutil.copyfile(STATIC_DIR / "backgroundFolder" / "miao.jpg", backgrounds / "miao.jpg")
    return directory, Settings({"custom_bg_path": str(backgrounds)})


def test_bundled_font_covers_every_fortune():
    settings = Settings({})
    catalog = FortuneCatalog(settings)
    text = settings["footer_text"] + "今日运势年月日星期一二三四五六七0123456789★☆"
    text += "".join(
        value for entries in catalog.texts.values() for entry in entries for value in entry.values()
    )
    with TTFont(settings.font_path) as font:
        missing = set(text) - {chr(code) for code in font.getBestCmap()}
    assert not missing
    assert resolve_path("data/jrys.json", Path("unused")) == STATIC_DIR / "jrys.json"


def test_every_bundled_fortune_renders(resources):
    directory, settings = resources

    async def run():
        renderer = FortuneRenderer(settings)
        catalog = FortuneCatalog(settings)
        background = (STATIC_DIR / "backgroundFolder" / "miao.jpg").read_bytes()
        try:
            for level, entries in catalog.texts.items():
                for index, entry in enumerate(entries):
                    fortune = dict(entry, luckyStar="★" * int(level) + "☆" * (7 - int(level)))
                    data = renderer.render(fortune, "jiang068", date.today(), background)
                    with Image.open(BytesIO(data)) as image:
                        assert image.size == (1080, 1920)
                        assert image.format == "JPEG"
                        image.verify()
                    if index == 0:
                        (directory / f"fortune-{level}.jpg").write_bytes(data)
            font = renderer.font(30)
            lines = wrap_text(catalog.texts["7"][0]["unsignText"], font, 900)
            assert all(font.getlength(line) <= 900 for line in lines)
            assert wrap_text("今日\n运势", font, 900) == ["今日", "运势"]
        finally:
            await renderer.close()

    asyncio.run(run())


def test_concurrent_draw_redraw_restart_and_platform_isolation(resources):
    directory, settings = resources

    async def run():
        store = FortuneStore(directory)
        await store.open()
        renderer = FortuneRenderer(settings)
        service = FortuneService(settings, store, renderer)
        today = date.today()
        try:
            pending = service.draw("webchat", "jiang068", "jiang068", redraw=True)
            assert isinstance(await pending, str)
            results = await asyncio.gather(
                *(service.draw("webchat", "jiang068", "jiang068") for _ in range(4))
            )
            assert all(isinstance(result, bytes) for result in results)
            record = await store.get("webchat", "jiang068", today)
            assert record["redraw_count"] == 0
            assert await store.get("aiocqhttp", "jiang068", today) is None
            results = await asyncio.gather(
                *(service.draw("webchat", "jiang068", "jiang068", redraw=True) for _ in range(4))
            )
            assert sum(isinstance(result, bytes) for result in results) == 1
            assert results.count(settings["redraw_empty_message"]) == 3
            record = await store.get("webchat", "jiang068", today)
            assert record["redraw_count"] == 1
            await store.close()
            await store.open()
            assert await store.get("webchat", "jiang068", today) == record
            await store.save(
                "webchat", "jiang068", today - timedelta(days=7), record["fortune_data"], 0
            )
            await store.save(
                "webchat", "jiang068", today - timedelta(days=6), record["fortune_data"], 0
            )
            assert await store.cleanup(today, 7) == 1
            assert await store.get("webchat", "jiang068", today - timedelta(days=6)) is not None
            assert await store.get("webchat", "jiang068", today) == record
            original = await renderer.background(record["fortune_data"]["backgroundImage"])
            with Image.open(BytesIO(original)) as image:
                with Image.open(STATIC_DIR / "backgroundFolder" / "miao.jpg") as source:
                    assert image.size == source.size
        finally:
            await renderer.close()
            await store.close()

    asyncio.run(run())


@pytest.mark.parametrize("limit", [0, 1, 2])
def test_redraw_limit_counts_only_redraws(resources, limit):
    directory, settings = resources
    settings = Settings({**settings.values, "redraw_limit": limit})

    async def run():
        store = FortuneStore(directory)
        await store.open()
        renderer = FortuneRenderer(settings)
        service = FortuneService(settings, store, renderer)
        try:
            assert isinstance(await service.draw("webchat", "jiang068", "jiang068"), bytes)
            first = await store.get("webchat", "jiang068", date.today())
            assert first["redraw_count"] == 0
            assert isinstance(await service.draw("webchat", "jiang068", "jiang068"), bytes)
            assert await store.get("webchat", "jiang068", date.today()) == first
            for used in range(1, limit + 1):
                result = await service.draw("webchat", "jiang068", "jiang068", redraw=True)
                assert isinstance(result, bytes)
                record = await store.get("webchat", "jiang068", date.today())
                assert record["redraw_count"] == used
            result = await service.draw("webchat", "jiang068", "jiang068", redraw=True)
            assert result == settings["redraw_empty_message"]
            record = await store.get("webchat", "jiang068", date.today())
            assert record["redraw_count"] == limit
        finally:
            await renderer.close()
            await store.close()

    asyncio.run(run())


def test_failure_preserves_draw_count(resources):
    directory, settings = resources

    async def run():
        store = FortuneStore(directory)
        await store.open()
        renderer = FortuneRenderer(settings)
        service = FortuneService(settings, store, renderer)
        try:
            await service.draw("webchat", "jiang068", "jiang068")
            before = await store.get("webchat", "jiang068", date.today())
            for background in service.catalog.backgrounds:
                Path(background).rename(Path(background).with_suffix(".moved"))
            with pytest.raises(FileNotFoundError):
                await service.draw("webchat", "jiang068", "jiang068", redraw=True)
            assert await store.get("webchat", "jiang068", date.today()) == before
        finally:
            await renderer.close()
            await store.close()

    asyncio.run(run())


@pytest.mark.parametrize(
    "levels", [["7:-1"], ["7:nan"], ["7:inf"], ["7:0"], ["8:1"], ["7:1", "7:2"]]
)
def test_invalid_probability_fails(levels):
    with pytest.raises(ValueError):
        Settings({"fortune_levels": levels})


def test_zero_probability_is_never_selected(resources):
    _, settings = resources
    settings = Settings({**settings.values, "fortune_levels": ["0:0", "7：1"]})
    catalog = FortuneCatalog(settings)
    assert all(catalog.pick()["level"] == 7 for _ in range(100))


def test_invalid_custom_paths_fail(resources):
    directory, settings = resources
    with pytest.raises(FileNotFoundError):
        FortuneCatalog(Settings({"custom_json_path": str(directory / "missing.json")}))
    with pytest.raises(OSError):
        FortuneRenderer(Settings({**settings.values, "font_path": str(directory / "missing.ttf")}))


def test_schema_is_valid_json():
    schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
    assert all("type" in item and "default" in item for item in schema.values())


def test_repeated_background_images_have_distinct_bytes(resources):
    _, settings = resources

    async def run():
        renderer = FortuneRenderer(settings)
        try:
            source = str(STATIC_DIR / "backgroundFolder" / "miao.jpg")
            images = [await renderer.background(source) for _ in range(10)]
            assert len({hashlib.sha256(data).digest() for data in images}) == 10
        finally:
            await renderer.close()

    asyncio.run(run())
