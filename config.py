import json
import math
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "data"


def resolve_path(value: str, default: Path) -> Path:
    value = value.strip().strip("\"'")
    path = Path(value).expanduser() if value else default
    return (ROOT / path).resolve() if not path.is_absolute() else path.resolve()


class Settings:
    def __init__(self, config: Mapping):
        schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
        self.values = {key: field["default"] for key, field in schema.items()}
        self.values.update(config)
        for name, low, high in (
            ("keep_days", 1, 365),
            ("panel_opacity", 0, 255),
            ("redraw_limit", 0, 10),
        ):
            value = self.values[name]
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{name} 应为 {low} 至 {high} 的整数")
        for name in ("enable_auto_cleanup", "enable_qq_avatar"):
            if type(self.values[name]) is not bool:
                raise ValueError(f"{name} 应为布尔值")
        self.font_path = resolve_path(
            self.values["font_path"], STATIC_DIR / "AaTianMeiXinDongNaiLaoTi-2.ttf"
        )
        self.json_path = resolve_path(self.values["custom_json_path"], STATIC_DIR / "jrys.json")
        self.bg_path = resolve_path(self.values["custom_bg_path"], STATIC_DIR / "backgroundFolder")
        self.levels = self.parse_levels()

    def __getitem__(self, key):
        return self.values[key]

    def parse_levels(self) -> list[tuple[int, float]]:
        levels = []
        seen = set()
        for item in self.values["fortune_levels"]:
            level, weight = str(item).replace("：", ":").split(":")
            level, weight = int(level), float(weight)
            if level in seen or not 0 <= level <= 7:
                raise ValueError("星级应为 0 至 7 的整数，每个星级只配置一次")
            if not math.isfinite(weight) or weight < 0:
                raise ValueError("运势概率应为有限的非负数")
            seen.add(level)
            levels.append((level, weight))
        total = sum(weight for _, weight in levels)
        if not levels or not math.isfinite(total) or total <= 0:
            raise ValueError("运势概率总和应大于 0 且为有限数值")
        return levels
