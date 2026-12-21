"""Register local copies beneath raw. Browser requests never contain a path."""

from functools import lru_cache
from pathlib import PureWindowsPath

from flask import abort, send_file
from pydantic import NonNegativeInt, PositiveInt, TypeAdapter

from ..contracts import stable_id
from ..contracts.base import Hash, Model, Text, ref
from ..contracts.materials import Calibration
from ..llm.storage import load
from ..preparation.inventory import digest


class File(Model):
    path: Text
    sha256: Hash
    asset_id: ref("asset")
    source_hash: Hash


class Page(File):
    page: PositiveInt


class Segment(Calibration):
    checks: list[list[NonNegativeInt]]

    def passed(self):
        times = [a for a, b in self.checks]
        return (
            self.verified
            and len(set(times)) >= 3
            and {3 * (t - self.start_ms) // (self.end_ms - self.start_ms) for t in times} == {0, 1, 2}
            and all(
                self.start_ms <= a < self.end_ms and abs(a + self.offset_ms - b) <= 2000
                for a, b in self.checks
            )
        )


class Movie(File):
    lecture: ref("lecture")
    duration_ms: PositiveInt
    segments: list[Segment]


@lru_cache(maxsize=128)
def checksum(path, stamp):
    return digest(path)


def local_path(raw, name):
    rel = PureWindowsPath(name)
    if rel.anchor or ".." in rel.parts or ":" in name:
        raise ValueError("use a relative path beneath raw")
    return (raw / name).resolve()


def checked(raw, name, expected):
    path = local_path(raw, name)
    if not path.is_relative_to(raw.resolve()) or not path.is_file():
        raise ValueError("unregistered media location")
    stat = path.stat()
    if checksum(path, (stat.st_mtime_ns, stat.st_size, stat.st_ino)) != expected:
        raise ValueError("media checksum mismatch")
    return path


def register(raw, records, manifest, inputs):
    assets = {r["asset_id"]: r for r in records if r["record_type"] == "Asset"}
    items = TypeAdapter(list[Page | Movie]).validate_python(load(manifest)) if manifest else []
    files, slots = {}, set()
    for aid, asset in assets.items():
        if (
            asset["asset_kind"] == "ppt"
            and asset["available"]
            and local_path(raw, asset["local_path"]).is_file()
        ):
            path = checked(raw, asset["local_path"], asset["content_hash"])
            if path.suffix.lower() in (".ppt", ".pptx"):
                files[aid] = dict(path=asset["local_path"], sha256=asset["content_hash"], kind="original")
    for item in items:
        asset = assets[item.asset_id]
        path = checked(raw, item.path, item.sha256)
        if item.source_hash != asset["content_hash"]:
            raise ValueError("media version mismatch")
        if isinstance(item, Page):
            valid = (
                asset["asset_kind"] == "ppt"
                and path.suffix.lower() == ".png"
                and any(
                    p["asset_id"] == item.asset_id and p["first"] <= item.page <= p["last"]
                    for p in inputs[0].scope["page_ranges"]
                )
            )
            slot = item.asset_id, item.page
            kind = "preview"
        else:
            lectures = next((src.audit.get("subtitle_lectures", {}) for src in inputs
                             if src.kind == "sub"), {})
            valid = (
                asset["asset_kind"] == "sub"
                and path.suffix.lower() == ".mp4"
                and lectures.get(item.asset_id) == item.lecture
            )
            if not valid:
                raise ValueError("video does not match registered subtitle lecture")
            slot = item.asset_id, item.lecture
            kind = "video"
            item.segments = [
                s for s in item.segments if s.passed() and all(b < item.duration_ms for _, b in s.checks)
            ]
            if not item.segments:
                continue
        if not valid or slot in slots:
            raise ValueError("media outside scope or duplicate")
        slots.add(slot)
        key = stable_id("asset", asset["course_id"], item.model_dump())
        files[key] = dict(item.model_dump(), kind=kind)
    return files


def derived_assets(files, course):
    for aid, item in files.items():
        if item["kind"] == "original":
            continue
        preview = item["kind"] == "preview"
        yield dict(
            record_type="Asset",
            schema_version="1.0",
            course_id=course,
            asset_id=aid,
            asset_kind=item["kind"],
            parent_asset_id=item["asset_id"] if preview else None,
            page_no=item.get("page"),
            media_type="image/png" if preview else "video/mp4",
            available=True,
            local_path=item["path"],
            content_hash=item["sha256"],
        )


def locate(files, proof):
    aid = proof["asset_id"]
    pages = {
        str(x["page"]): k
        for k, x in files.items()
        if x["kind"] == "preview" and x["asset_id"] == aid and x["page"] in proof["page_refs"]
    }
    result = dict(
        original_id=aid if aid in files else None,
        preview_ids=pages,
        preview_id=next(iter(pages.values()), None),
        video_asset_id=None,
        targets=[],
    )
    for t in proof["time_refs"]:
        options = []
        for key, movie in files.items():
            if movie["kind"] != "video" or movie["asset_id"] != aid:
                continue
            for s in movie["segments"]:
                target = t["start_ms"] + s["offset_ms"]
                if (
                    s["start_ms"] <= t["start_ms"] < t["end_ms"] <= s["end_ms"]
                    and 0 <= target < movie["duration_ms"]
                ):
                    options.append(
                        dict(
                            video_asset_id=key,
                            target_ms=target,
                            play_ms=max(0, target - 2000),
                            lecture=movie["lecture"],
                            entry_id=t["entry_id"],
                        )
                    )
        if len(options) == 1:
            result["targets"].extend(options)
    if len(result["targets"]) == 1:
        result.update(result["targets"][0])
    return result


def serve(raw, files, aid):
    if aid not in files:
        abort(404)
    item = files[aid]
    path = checked(raw, item["path"], item["sha256"])
    mime = {"video": "video/mp4", "preview": "image/png", "original": "application/octet-stream"}
    response = send_file(
        path, conditional=True, mimetype=mime[item["kind"]], as_attachment=item["kind"] == "original"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response
