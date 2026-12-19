"""Inventory and file-level diagnostics, with no writes to the original directories."""

from collections import Counter
import hashlib
from pathlib import Path
import re

from ..contracts import stable_id, validate_record
from .readers import read_slides, read_srt

MEDIA = {".srt": "application/x-subrip", ".ppt": "application/vnd.ms-powerpoint",
         ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def record(kind, course, **fields):
    value = dict(record_type=kind, course_id=course, schema_version="1.0", **fields)
    validate_record(value)
    return value


def inspect(course: str, path: Path, root: Path, expected: str | None):
    relative = path.relative_to(root).as_posix()
    suffix = path.suffix.lower()
    kind = "sub" if suffix == ".srt" else "ppt"
    info = dict(course_id=course, path=relative, kind=kind, status="parsed", coverage="unknown")
    rows, issues, checksum = [], [], None
    try:
        checksum = digest(path)
        if expected and expected != checksum:
            raise ValueError("content changed since mapping review")
        if suffix == ".ppt":
            info.update(status="legacy_pending", reason="旧格式待转换或核重，未提取正文")
        elif kind == "ppt":
            rows = read_slides(path)
            images = [img for row in rows for img in row["images"]]
            info.update(pages=len(rows), text_pages=sum(bool(r["text"]) for r in rows),
                        no_text_pages=[r["page_no"] for r in rows if not r["text"]],
                        images=dict(Counter(img["status"] for img in images)),
                        image_only=[r["page_no"] for r in rows if r["state"] == "image_only"],
                        groups=sum(r["groups"] for r in rows),
                        unsupported_pages=[r["page_no"] for r in rows if r["unsupported"]])
            for row in rows:
                if not row["text"] or row["unsupported"] or any(
                    i["status"] != "decoded" for i in row["images"]
                ):
                    issues.append(dict(kind="slide_check", page_no=row["page_no"],
                                       state=row["state"], unsupported=row["unsupported"],
                                       images=[i for i in row["images"] if i["status"] != "decoded"]))
        else:
            rows, issues = read_srt(path)
            if not rows:
                raise ValueError("no usable timestamps")
            match = re.search(r"(\d{4}-\d\d-\d\d)第([\d-]+)节", path.name)
            info.update(entries=len(rows), first_ms=rows[0]["start_ms"], last_ms=rows[-1]["end_ms"],
                        date=match[1] if match else None, periods=match[2] if match else None,
                        recording_completeness="unknown", video="unavailable",
                        slide_visibility={"start": "unknown", "middle": "unknown", "end": "unknown"})
            if any(i["kind"] in {"invalid_id", "bad_timestamp", "reversed"} for i in issues):
                raise ValueError("invalid subtitle blocks require review")
        if digest(path) != checksum:
            raise ValueError("input changed during processing")
    except Exception as exc:
        # Isolate an unreadable archive, encoding or vendor-specific parser failure.
        info.update(status="failed", coverage="failed", reason=f"{type(exc).__name__}: {exc}")
    info["checks"] = dict(Counter(i["kind"] for i in issues))
    info["characters"] = sum(len(row["text"]) for row in rows)
    asset_id = stable_id("asset", course, [relative, checksum])
    info.update(asset_id=asset_id, sha256=checksum)
    asset = record("Asset", course, asset_id=asset_id, asset_kind=kind,
                   parent_asset_id=None, page_no=None, local_path=relative,
                   media_type=MEDIA[suffix], content_hash=checksum, available=bool(checksum))
    return asset, info, rows, issues
