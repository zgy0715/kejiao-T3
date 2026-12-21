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
    sources = {k for k, status in coverage.items() if status == "complete"}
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
    scope = record("Scope", spec.course, **fields,
                   scope_id=stable_id("scope", spec.course, ["frozen-1", fields]))
    bundle = [*records, scope, *chunks]
    validate_bundle(bundle)
    return bundle, offsets
