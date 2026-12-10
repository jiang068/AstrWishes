import asyncio
import math
import random
from collections import OrderedDict
from datetime import date
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

import httpx
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from .config import Settings


def decode_image(data: bytes) -> Image.Image:
    with Image.open(BytesIO(data)) as image:
        return ImageOps.exif_transpose(image).convert("RGBA")


def encode_image(image: Image.Image) -> bytes:
    image = image.convert("RGB")
    for point in random.sample(
        range(image.width * image.height), min(32, image.width * image.height)
    ):
        x, y = point % image.width, point // image.width
        pixel = list(image.getpixel((x, y)))
        channel = random.randrange(3)
        pixel[channel] = max(0, min(255, pixel[channel] + random.choice((-24, 24))))
        image.putpixel((x, y), tuple(pixel))
    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=80, optimize=True)
    return buffer.getvalue()


def wrap_text(text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines = []
    for paragraph in text.split("\n"):
        current = ""
        for character in paragraph:
            if font.getlength(character) > width:
                raise ValueError("文字区域宽度小于单个字符宽度")
            if current and font.getlength(current + character) > width:
                lines.append(current)
                current = ""
            current += character
        lines.append(current)
    return lines


class FortuneRenderer:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.fonts = {}
        # 只加载指定中文字体，路径或字体错误在启动时直接报告。
        self.font(30)
        self.client = httpx.AsyncClient(
            timeout=15.0,
            follow_redirects=True,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
        self.avatars = OrderedDict()

    def font(self, size: int) -> ImageFont.FreeTypeFont:
        if size not in self.fonts:
            self.fonts[size] = ImageFont.truetype(str(self.settings.font_path), size)
        return self.fonts[size]

    def fit_font(self, text: str, size: int, width: int) -> ImageFont.FreeTypeFont:
        for candidate in range(size, 17, -1):
            font = self.font(candidate)
            if font.getlength(text) <= width:
                return font
        raise ValueError("标题或页脚过长，请缩短文字")

    async def read(self, source: str) -> bytes:
        if urlparse(source).scheme in {"http", "https"}:
            response = await self.client.get(source)
            response.raise_for_status()
            return response.content
        return await asyncio.to_thread(Path(source).read_bytes)

    async def card(self, fortune: dict, name: str, today: date, avatar_url: str = "") -> bytes:
        background = await self.read(fortune["backgroundImage"])
        avatar = None
        if avatar_url:
            if avatar_url not in self.avatars:
                data = await self.read(avatar_url)
                avatar = await asyncio.to_thread(decode_image, data)
                self.avatars[avatar_url] = avatar
                if len(self.avatars) > 128:
                    self.avatars.popitem(last=False)
            self.avatars.move_to_end(avatar_url)
            avatar = self.avatars[avatar_url]
        return await asyncio.to_thread(self.render, fortune, name, today, background, avatar)

    async def background(self, source: str) -> bytes:
        data = await self.read(source)
        return await asyncio.to_thread(self.render_background, data)

    @staticmethod
    def render_background(data: bytes) -> bytes:
        return encode_image(decode_image(data))

    def render(
        self, fortune: dict, name: str, today: date, background: bytes, avatar=None
    ) -> bytes:
        width, height = 1080, 1920
        image = ImageOps.fit(
            decode_image(background), (width, height), method=Image.Resampling.LANCZOS
        )
        blurred = image.resize((width // 4, height // 4)).filter(ImageFilter.BoxBlur(4))
        blurred = blurred.resize(image.size, Image.Resampling.BILINEAR)
        draw = ImageDraw.Draw(image)
        gold, white = (245, 205, 145, 255), (255, 255, 255, 255)
        short_font, long_font = self.font(34), self.font(30)
        short_lines = wrap_text(fortune["signText"], short_font, 900)
        long_lines = wrap_text(fortune["unsignText"], long_font, 900)
        short_height = max(75, len(short_lines) * 45 + 24)
        long_height = max(140, len(long_lines) * 42 + 24)
        panel_height = max(680, 300 + short_height + long_height + 90)
        if panel_height > 1440:
            raise ValueError("签文过长，请缩短自定义签文")
        panel_y = height - panel_height - 40

        def glass(box, radius):
            region = blurred.crop(box)
            region = Image.alpha_composite(
                region, Image.new("RGBA", region.size, (20, 20, 25, self.settings["panel_opacity"]))
            )
            mask = Image.new("L", region.size)
            ImageDraw.Draw(mask).rounded_rectangle(
                (0, 0, region.width - 1, region.height - 1), radius, fill=255
            )
            image.paste(region, box[:2], mask)

        def text_box(lines, font, y, box_height):
            box = (70, y, 1010, y + box_height)
            self.dashed_box(draw, box, white)
            line_height = font.size + 11
            start = y + (box_height - len(lines) * line_height) / 2 + line_height / 2
            for index, line in enumerate(lines):
                draw.text(
                    (540, start + index * line_height), line, font=font, fill=white, anchor="mm"
                )

        glass((800, 50, 1040, 130), 40)
        draw.rounded_rectangle((800, 50, 1040, 130), 40, outline=gold, width=3)
        draw.text((920, 88), "今日运势", font=self.font(38), fill=gold, anchor="mm")
        glass((30, panel_y, 1050, 1880), 50)

        draw.ellipse((64, panel_y - 76, 216, panel_y + 76), fill=white)
        if avatar is not None:
            avatar = ImageOps.fit(avatar, (140, 140), method=Image.Resampling.LANCZOS)
            mask = Image.new("L", (140, 140))
            ImageDraw.Draw(mask).ellipse((0, 0, 139, 139), fill=255)
            image.paste(avatar, (70, panel_y - 70), mask)
        else:
            draw.ellipse((70, panel_y - 70, 210, panel_y + 70), fill=(65, 83, 115, 255))
            draw.text(
                (140, panel_y),
                (name.strip() or "签")[0],
                font=self.font(58),
                fill=white,
                anchor="mm",
            )

        weekdays = "一二三四五六日"
        day_text = f"{today:%Y年%m月%d日} 星期{weekdays[today.weekday()]}"
        draw.text((540, panel_y + 42), day_text, font=self.font(34), fill=gold, anchor="mm")
        summary = fortune["fortuneSummary"]
        draw.text(
            (540, panel_y + 115),
            summary,
            font=self.fit_font(summary, 72, 900),
            fill=white,
            anchor="mm",
        )
        draw.text(
            (540, panel_y + 185), fortune["luckyStar"], font=self.font(50), fill=gold, anchor="mm"
        )
        text_box(short_lines, short_font, panel_y + 240, short_height)
        long_y = panel_y + 260 + short_height
        text_box(long_lines, long_font, long_y, 1880 - long_y - 65)
        footer = self.settings["footer_text"]
        draw.text((540, 1845), footer, font=self.fit_font(footer, 26, 940), fill=white, anchor="mm")
        return encode_image(image)

    @staticmethod
    def dashed_box(draw, box, color):
        x1, y1, x2, y2 = box
        radius = 15
        for left, top, right, bottom, start, end in (
            (x1, y1, x1 + 30, y1 + 30, 180, 270),
            (x2 - 30, y1, x2, y1 + 30, 270, 360),
            (x1, y2 - 30, x1 + 30, y2, 90, 180),
            (x2 - 30, y2 - 30, x2, y2, 0, 90),
        ):
            draw.arc((left, top, right, bottom), start, end, fill=color, width=2)
        for start, end in (
            ((x1 + radius, y1), (x2 - radius, y1)),
            ((x1 + radius, y2), (x2 - radius, y2)),
            ((x1, y1 + radius), (x1, y2 - radius)),
            ((x2, y1 + radius), (x2, y2 - radius)),
        ):
            distance = math.dist(start, end)
            for offset in range(0, math.ceil(distance), 20):
                points = [
                    tuple(a + (b - a) * min(position / distance, 1) for a, b in zip(start, end))
                    for position in (offset, offset + 10)
                ]
                draw.line(points, fill=color, width=2)

    async def close(self):
        await self.client.aclose()
