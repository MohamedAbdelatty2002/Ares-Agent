"""Small, explicit user configuration; never reads API keys."""
import json
import math
import os
import tempfile
import tomllib
from dataclasses import asdict, dataclass
from pathlib import Path

PALETTE = tomllib.loads(Path(__file__).with_name("theme.toml").read_text())["palette"]


def atomic_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, filename = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
        os.replace(filename, path)
    finally:
        Path(filename).unlink(missing_ok=True)


@dataclass
class Settings:
    reduced_motion: bool = False
    ascii_only: bool = False
    budget: float = 5.0
    mode: str = "AUTO"
    demo_speed: float = 1.0
    learning: bool = False

    @classmethod
    def load(cls, directory: Path) -> "Settings":
        try:
            data = json.loads((directory / "config.json").read_text(encoding="utf-8"))
            values = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
            settings = cls(**values)
            for key in ("reduced_motion", "ascii_only", "learning"):
                if not isinstance(getattr(settings, key), bool):
                    raise ValueError("Invalid boolean setting")
            if settings.mode not in {"AUTO", "ECO", "FAST", "PRECISION", "MAX", "MANUAL"}:
                raise ValueError("Invalid mode")
            if not math.isfinite(settings.budget) or settings.budget <= 0:
                raise ValueError("Invalid budget")
            if not math.isfinite(settings.demo_speed) or settings.demo_speed <= 0:
                raise ValueError("Invalid speed")
            return settings
        except (OSError, ValueError, TypeError, AttributeError):
            return cls()

    def save(self, directory: Path) -> None:
        atomic_json(directory / "config.json", asdict(self))
