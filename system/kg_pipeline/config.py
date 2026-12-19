"""Only read configuration from this project and the current process."""

import logging
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
with (ROOT / "pyproject.toml").open("rb") as project:
    VERSION = tomllib.load(project)["project"]["version"]


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    port: int = 5050
    log_level: str = "INFO"


def load_settings(root: Path = ROOT) -> Settings:
    local = dotenv_values(root / ".env.local", interpolate=False)
    values = {**local, **os.environ}
    directory = (values.get("KG_DATA_DIR", "data") or "").strip()
    if not directory:
        raise ValueError("KG_DATA_DIR cannot be empty")
    try:
        port = int(values.get("KG_PORT", "5050"))
    except (ValueError, TypeError):
        raise ValueError("KG_PORT must be an integer") from None
    if not 1 <= port <= 65535:
        raise ValueError("KG_PORT must be between 1 and 65535")
    level = (values.get("KG_LOG_LEVEL") or "INFO").upper()
    if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        raise ValueError("Invalid KG_LOG_LEVEL")
    return Settings((root / directory).resolve(), port, level)


def configure_logging(settings: Settings) -> None:
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
