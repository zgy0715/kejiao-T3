"""Resolve an explicitly reviewed, single-chapter selection against prepare-2."""

from datetime import date
from typing import Literal

from pydantic import Field

from ..contracts import stable_id, validate_bundle
from ..contracts.base import Coverage, Model, Text
from ..llm.cli import read
from ..llm.plan import digest
from .audit import _verified, _lines
from .inventory import record


class Selection(Model):
    course: Text
    chapter: Text
    dataset_version: Text
    segments: list[Text] = Field(min_length=1)
    purpose: Literal["learning", "experiment"]
    coverage: Coverage
    confirmed: bool
    checked_on: Text
    basis: Text
    development_overlap: bool


def frozen_input(data, root, plan_path, selection):
    spec = Selection.model_validate(selection)
    folder, quality = _verified(data, root, plan_path)
    date.fromisoformat(spec.checked_on)
    selected = set(spec.segments)
    if (not spec.confirmed or spec.dataset_version != folder.name
            or len(selected) != len(spec.segments)):
        raise ValueError("unconfirmed, stale or duplicate segment selection")
    coverage = spec.coverage.model_dump()
    partial_learning = spec.purpose == "learning" and "partial" in coverage.values()
    states = {"complete", "partial"} if partial_learning else {"complete"}
    sources = {k for k, status in coverage.items() if status in states}
    if not sources or (spec.purpose == "experiment" and len(sources) != 2):
        raise ValueError("insufficient confirmed sources for this purpose")
    chapter = f"chapter:{spec.course}:{spec.chapter}"
    parts = {part["segment_id"]: part for row in quality["files"] for part in row.get("segments", [])
             if part["segment_id"] in selected and part["chapter_ids"] == [chapter]}
    if set(parts) != selected or ("ppt" in sources and any(not p["pages"] for p in parts.values())):
        raise ValueError("unknown, unpaired or cross-chapter segment")
    pages = [p for part in parts.values() for p in part["pages"]] if "ppt" in sources else []
    wanted = {(p["asset_id"], n) for p in pages for n in range(p["first"], p["last"] + 1)}
    trial_pages = {(p["asset_id"], n) for row in quality["files"] for seg in row.get("segments", [])
                   if seg["trial"] for p in seg["pages"] for n in range(p["first"], p["last"] + 1)}
    if not spec.development_overlap and (wanted & trial_pages or any(p["trial"] for p in parts.values())):
        raise ValueError("selection overlaps development materials")
    mapped, seen, chunks, offsets = set(), set(), [], {}
    for c, m in zip(_lines(folder, "chunks.jsonl"), _lines(folder, "offsets.jsonl"), strict=True):
        if c["chunk_id"] != m["chunk_id"]:
            raise ValueError("offset order mismatch")
        if c["source_kind"] not in sources or c["chapter_ids"] != [chapter]:
            continue
        if c["source_kind"] == "ppt":
            key = (c["asset_id"], c["source_spans"][0]["page_no"])
            if key not in wanted:
                continue
            mapped.add(key)
        else:
            if m["segment_id"] not in selected:
                continue
            seen.add(m["segment_id"])
        chunks.append(c)
        offsets[c["chunk_id"]] = m
    if mapped != wanted or ("sub" in sources and seen != selected):
        raise ValueError("selected page or segment has no usable text")
    assets = {c["asset_id"] for c in chunks}
    records = [a for a in read(folder / "assets.json") if a["asset_id"] in assets]
    if "sub" in sources:
        for lecture in read(folder / "lectures.json"):
            segments = [s for s in lecture["segments"] if s["segment_id"] in selected]
            if segments:
                ranges = [p for s in segments for p in parts[s["segment_id"]]["pages"] if "ppt" in sources]
                ids = sorted({r["asset_id"] for r in segments + ranges})
                records.append(dict(lecture, segments=segments, asset_ids=ids, page_ranges=ranges,
                                    coverage_status="complete", basis=spec.basis))
    fields = dict(purpose=spec.purpose, segment_ids=sorted(seen), page_ranges=pages,
                  coverage=coverage, excluded_spans=[], development_overlap=spec.development_overlap,
                  basis=f"{spec.checked_on} · {spec.basis}", manifest_hash=digest(records + chunks))
    protocol = REVIEWED_LEARNING if partial_learning else "frozen-1"
    scope = record("Scope", spec.course, **fields,
                   scope_id=stable_id("scope", spec.course, [protocol, fields]))
    bundle = [*records, scope, *chunks]
    validate_bundle(bundle)
    return bundle, offsets


REVIEWED_LEARNING = "frozen-learning-2"


def freeze_learning_materials(data, root, plan_path, bundle, offsets, *, checked_on, basis, coverage):
    """Verify an explicitly selected local learning scope against unchanged prepared originals.

    Partial coverage is preserved for a source whose selected materials are usable but whose
    complete teaching coverage is not established. A new immutable learning identity binds the
    exact selected pages, subtitle positions, exclusions and review basis.
    """
    from collections import defaultdict
    from .pipeline import verify_positions

    date.fromisoformat(checked_on)
    if not basis.strip():
        raise ValueError("learning scope needs a review basis")
    folder, report = _verified(data, root, plan_path)
    validate_bundle(bundle)
    old, = [row for row in bundle if row["record_type"] == "Scope"]
    materials = [row for row in bundle if row["record_type"] != "Scope"]
    chunks = [row for row in materials if row["record_type"] == "Chunk"]
    assets = {row["asset_id"]: row for row in materials if row["record_type"] == "Asset"}
    registered = {row["asset_id"]: row for row in read(folder / "assets.json")}
    if any(registered.get(aid) != asset for aid, asset in assets.items()):
        raise ValueError("learning asset differs from verified preparation")
    coverage = Coverage.model_validate(coverage).model_dump()
    selected_sources = {row["source_kind"] for row in chunks}
    if (selected_sources != {kind for kind, status in coverage.items() if status in {"complete", "partial"}}
            or any(coverage[k] == "complete" and old["coverage"][k] != "complete" for k in selected_sources)
            or set(offsets) != {row["chunk_id"] for row in chunks}):
        raise ValueError("learning selection or confirmed coverage differs")
    originals = defaultdict(dict)
    for row in _lines(folder, "originals.jsonl"):
        aid = row["asset_id"]
        if aid not in assets:
            continue
        key = row.get("page_no", row.get("entry_id"))
        fields = ("page_no", "text") if "page_no" in row else ("entry_id", "start_ms", "end_ms", "text")
        originals[aid][key] = {field: row[field] for field in fields}
    for chunk in chunks:
        rows = originals[chunk["asset_id"]]
        verify_positions(list(rows.values()), [(chunk, offsets[chunk["chunk_id"]])])
    for exclusion in old["excluded_spans"]:
        span = exclusion["span"]
        raw = originals[exclusion["asset_id"]].get(span.get("page_no", span.get("entry_id")))
        if not raw or not 0 <= span["start"] < span["end"] <= len(raw["text"]):
            raise ValueError("learning exclusion outside verified original")
    # Verify selected segment ranges lie within a registered teaching interval of the same chapter.
    known = [segment for lecture in read(folder / "lectures.json") for segment in lecture["segments"]]
    for lecture in (row for row in materials if row["record_type"] == "LectureMap"):
        for segment in lecture["segments"]:
            if segment["segment_id"] not in old["segment_ids"]:
                continue
            if not any(s["asset_id"] == segment["asset_id"] and s["chapter_ids"] == segment["chapter_ids"]
                       and s["start_ms"] <= segment["start_ms"] <= segment["end_ms"] <= s["end_ms"] for s in known):
                raise ValueError("learning segment outside verified teaching candidate")
    fields = {k: v for k, v in old.items() if k not in {"record_type", "schema_version", "course_id", "scope_id"}}
    fields.update(purpose="learning", coverage=coverage, basis=f"{checked_on} · {basis}",
                  manifest_hash=digest(materials), development_overlap=True)
    scope = record("Scope", old["course_id"], **fields,
                   scope_id=stable_id("scope", old["course_id"], [REVIEWED_LEARNING, fields]))
    result = [*materials, scope]
    validate_bundle(result)
    return result
