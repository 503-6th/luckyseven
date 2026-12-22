import json
import math
from pathlib import Path
from typing import Any


class SelectorManager:
    def __init__(self, config_path: str | Path | None = None) -> None:
        if config_path is None:
            config_path = Path(__file__).resolve().with_name("html_selectors.json")
        self.config_path = Path(config_path)
        with self.config_path.open("r", encoding="utf-8") as file:
            self.config: dict[str, Any] = json.load(file)

    def get(self, category: str, key: str) -> str:
        selector = self.config.get(category, {}).get(key)
        if not isinstance(selector, str) or not selector.strip():
            raise KeyError(
                f"선택자 설정을 찾을 수 없습니다: {category}.{key} ({self.config_path})"
            )
        return selector

    def get_nonnegative_int(self, category: str, key: str) -> int:
        value = self.config.get(category, {}).get(key)
        if (
            isinstance(value, bool)
            or not isinstance(value, int)
            or value < 0
        ):
            raise ValueError(
                f"설정값은 0 이상의 정수여야 합니다: "
                f"{category}.{key} ({self.config_path})"
            )
        return value

    def get_wait_seconds(self, key: str) -> float:
        value = self.config.get("waits", {}).get(key)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value < 0
        ):
            raise ValueError(
                f"대기 시간은 0 이상의 숫자여야 합니다: waits.{key} ({self.config_path})"
            )
        return float(value)

    def get_wait_range(self, key: str) -> tuple[float, float]:
        value = self.config.get("waits", {}).get(key)
        if (
            not isinstance(value, list)
            or len(value) != 2
            or any(
                isinstance(item, bool)
                or not isinstance(item, (int, float))
                or not math.isfinite(item)
                or item < 0
                for item in value
            )
            or value[0] > value[1]
        ):
            raise ValueError(
                f"대기 범위는 [최소, 최대] 숫자 2개여야 합니다: "
                f"waits.{key} ({self.config_path})"
            )
        return float(value[0]), float(value[1])
