"""Explicit workspace creation and read-only inspection."""

from pathlib import Path

DATA_FOLDERS = (
    "manifests", "raw", "processed", "runs", "mappings", "snapshots",
    "indexes", "releases", "previews",
)


def initialize(data_dir: Path) -> None:
    for name in DATA_FOLDERS:
        (data_dir / name).mkdir(parents=True, exist_ok=True)


def missing_folders(data_dir: Path) -> list[str]:
    return [name for name in DATA_FOLDERS if not (data_dir / name).is_dir()]
