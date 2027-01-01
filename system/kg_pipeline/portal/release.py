"""Only verified bundles are addressable. The current pointer is the last write."""

import re
from functools import lru_cache

from ..contracts import stable_id
from ..llm.plan import digest
from ..llm.storage import load, save
from ..research.export import verify
from ..research.fusion import Input, linked
from .cards import materialize
from .media import derived_assets, register


def publish(root, directory, review_path, media_path):
    try:
        report = verify(directory)
        inputs = [
            Input(load(directory / f"{s}.json"))
            for s in ("ppt", "sub")
            if (directory / f"{s}.json").is_file()
        ]
        comparison = report["comparison"]
        if report["purpose"] != "trial":
            reviewed = all(src.audit.get("frozen_plan", {}).get("protocol") == "frozen-learning-2" for src in inputs)
            states = {"complete", "partial"} if reviewed else {"complete"}
            planned = {k for k, v in report["coverage"].items() if v in states}
            if {src.kind for src in inputs} != planned:
                raise ValueError("incomplete frozen publication")
        snap = report["snapshot"]
        course = snap["course_id"]
        extra = [snap] + ([comparison] if comparison else [])
        review = None
        if review_path:
            review = load(review_path)
            if (
                not comparison
                or review["comparison_id"] != comparison["comparison_id"]
                or review_path.stem != digest(review)[:32]
                or sorted(r["candidate_id"] for r in review["reviews"]) != sorted(comparison["raw_diff"])
                or any(r["comparison_id"] != review["comparison_id"] for r in review["reviews"])
            ):
                raise ValueError("incompatible review")
            extra.extend(r for r in review["records"] if r.get("evidence_id") not in inputs[0].evidence)
            extra.extend(review["reviews"])
        records = [
            r
            for src in inputs
            for k in (
                "Snapshot",
                "Asset",
                "Chunk",
                "Evidence",
                "Concept",
                "SourceConcept",
                "Mention",
                "Run",
                "Decision",
            )
            for r in src.rows[k]
        ]
        bundle = dict(report=report, records=records, review=review, **materialize(report, inputs))
        bundle["media"] = register(root.parent / "raw", records, media_path, inputs)
        derived = list(derived_assets(bundle["media"], course))
        extra.extend(derived)
        records.extend(derived)
        release = dict(
            record_type="Release",
            schema_version="1.0",
            course_id=course,
            purpose=report["purpose"],
            scope_id=snap["scope_id"],
            coverage=report["coverage"],
            snapshot_ids=snap["input_snapshot_ids"] + [snap["snapshot_id"]],
            comparison_ids=[comparison["comparison_id"]] if comparison else [],
            comparison_unavailable_reason=report["unavailable"],
            created_at=snap["created_at"],
            review_ids=[r["review_id"] for r in review["reviews"]] if review else [],
            asset_ids=[r["asset_id"] for r in records if r["record_type"] == "Asset" and r["available"]],
        )
        rid = stable_id("release", course, [release, bundle])
        release["release_id"] = rid
        linked(inputs, extra + [release])
        bundle["release"] = release
        root.mkdir(parents=True, exist_ok=True)
        path = root / (rid.split(":")[-1] + ".json")
        if not path.exists():
            save(path, bundle)
        if read(root, rid) != bundle:
            raise ValueError("release collision")
        # Keep the pointer short enough for nested Windows workspaces.
        experiment = release["purpose"] == "experiment"
        if release["purpose"] == "learning":
            for chapter in snap["chapter_ids"]:
                save(root / _learning_pointer(course, chapter), rid)
        else:
            scope = digest(release["scope_id"])[:24] if experiment else "course"
            pointer = root / f"current-{course}-{release['purpose']}-{scope}.json"
            if experiment and pointer.exists() and read(root, load(pointer))["release"]["scope_id"] != release["scope_id"]:
                raise ValueError("experiment scope collision")
            save(pointer, rid)
        return release
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        raise ValueError("invalid publication input") from exc


@lru_cache(maxsize=32)
def _checked(path, rid, stamp):
    bundle = load(path)
    if not isinstance(bundle, dict) or not isinstance(bundle.get("release"), dict):
        raise ValueError("invalid release bundle")
    release = bundle.pop("release")
    actual = release.pop("release_id")
    if actual != rid or stable_id("release", release["course_id"], [release, bundle]) != rid:
        raise ValueError("changed release")
    release["release_id"] = rid
    bundle["release"] = release
    return bundle


def read(root, rid):
    if not isinstance(rid, str) or not re.fullmatch(r"release:[a-z0-9_-]+:[0-9a-f]{64}", rid):
        raise FileNotFoundError
    path = root / (rid.split(":")[-1] + ".json")
    stat = path.stat()
    return _checked(path, rid, (stat.st_mtime_ns, stat.st_size, stat.st_ino))


def _learning_pointer(course, chapter):
    return f"current-{course}-learning-{digest(chapter)[:24]}.json"


def learning_chapters(root):
    """Resolve active chapter publications; the original course pointer is a fallback."""
    legacy, scoped = {}, {}
    for path in sorted(root.glob("current-*-learning-*.json")):
        bundle = read(root, load(path))
        release = bundle["release"]
        if release["purpose"] != "learning":
            raise ValueError("learning pointer purpose mismatch")
        chapters = bundle["report"]["snapshot"]["chapter_ids"]
        course = release["course_id"]
        if path.name == f"current-{course}-learning-course.json":
            legacy.update({chapter: bundle for chapter in chapters})
        else:
            matched = [chapter for chapter in chapters if path.name == _learning_pointer(course, chapter)]
            if len(matched) != 1:
                raise ValueError("learning pointer chapter mismatch")
            scoped[matched[0]] = bundle
    return legacy | scoped


def current(root):
    bundles = list(learning_chapters(root).values())
    bundles.extend(read(root, load(p)) for p in sorted(root.glob("current-*.json")) if "-learning-" not in p.name)
    unique = {bundle["release"]["release_id"]: bundle for bundle in bundles}
    return sorted(unique.values(), key=lambda b: (b["release"]["course_id"], b["release"]["purpose"],
                                                   b["report"]["snapshot"]["chapter_ids"]))
