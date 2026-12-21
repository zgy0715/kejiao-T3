"""Read-only chapter inventory. A mapped page is not proof of teaching coverage."""

from collections import Counter, defaultdict
import json
import re

from ..contracts import stable_id
from ..graph import extraction_plan
from ..llm import Config, estimate
from ..llm.cli import read
from .inventory import digest
from .pipeline import REVISION
from .plan import Plan


def _verified(data, root, plan_path):
    pointer = read(data / "manifests/prepared.json")
    version = pointer.get("dataset_version") if isinstance(pointer, dict) else None
    if not isinstance(version, str) or not re.fullmatch("[a-f0-9]{24}", version):
        raise ValueError("invalid prepared dataset version")
    folder = data / "processed" / version
    index = folder / "checksums.json"
    if digest(index) != pointer.get("checksums_hash"):
        raise ValueError("prepared checksums changed")
    checks = read(index)
    for name in ("quality.json", "plan.json", "lectures.json", "assets.json", "trial.json",
                 "chunks.jsonl", "offsets.jsonl", "originals.jsonl", "issues.jsonl", "edits.jsonl",
                 "quality.md"):
        if not isinstance(checks, dict) or digest(folder / name) != checks.get(name):
            raise ValueError(f"prepared file changed: {name}")
    plan = Plan.model_validate_json(plan_path.read_text("utf-8-sig"))
    root = root.resolve()
    hashes = {p.relative_to(root).as_posix(): digest(p) for _, p in plan.discover(root)}
    expected = stable_id("dataset", "local", [REVISION, plan.model_dump(), hashes]).split(":")[-1]
    report = read(folder / "quality.json")
    if (expected[:24] != version or expected != report["manifest_hash"]
            or report["dataset_version"] != version or pointer.get("revision") != REVISION
            or report["status"] != "prepared"):
        raise ValueError("sources or plan changed; review and prepare again")
    return folder, report


def _lines(folder, name):
    with (folder / name).open(encoding="utf8") as stream:
        for line in stream:
            yield json.loads(line)


def _trial(folder, selected):
    bundle = read(folder / "trial.json")
    if not bundle:
        return None
    scope, = [r for r in bundle if r["record_type"] == "Scope"]
    if not set(scope["segment_ids"]) <= selected:
        return None  # Never attribute the active pilot to a different chapter.
    ids = {c["chunk_id"] for c in bundle if c["record_type"] == "Chunk"}
    maps = {m["chunk_id"]: m for m in _lines(folder, "offsets.jsonl") if m["chunk_id"] in ids}
    plan = extraction_plan(bundle, Config(), maps)
    return dict(scope_id=scope["scope_id"], coverage=scope["coverage"], **estimate(plan))


def audit_chapter(data, root, plan_path, course, chapter):
    folder, report = _verified(data, root, plan_path)
    cid = f"chapter:{course}:{chapter}"
    files = [r for r in report["files"] if r["course_id"] == course]
    decks = {r["asset_id"]: r for r in files if cid in r.get("chapter_ids", [])}
    intervals = {s["segment_id"]: s for row in read(folder / "lectures.json") for s in row["segments"]}
    issues = defaultdict(list)
    for issue in _lines(folder, "issues.jsonl"):
        issues[issue.pop("asset_id")].append(issue)

    page_links = defaultdict(set)
    selected, lectures = {}, []
    trial_pages = set()
    for row in files:
        segments, other = [], []
        for seg in row.get("segments", []):
            if cid not in seg["chapter_ids"]:
                other.append([seg["first"], seg["last"]])
                continue
            sid = seg["segment_id"]
            interval = intervals[sid]
            selected[sid] = dict(seg, start_ms=interval["start_ms"], end_ms=interval["end_ms"],
                                 chunks=0, shared_with_trial=False)
            segments.append(selected[sid])
            for pages in seg["pages"]:
                for page in range(pages["first"], pages["last"] + 1):
                    key = pages["asset_id"], page
                    page_links[key].add(sid)
                    if seg["trial"]:
                        trial_pages.add(key)
        if segments:
            lectures.append(dict(lecture_id=row["lecture_id"], asset_id=row["asset_id"],
                                 date=row["date"], periods=row["periods"], video=row["video"],
                                 segments=segments, other_ranges=other, issues=issues[row["asset_id"]]))
    if not decks and not lectures:
        raise ValueError("chapter not found in prepared course")
    slides = []
    for aid, row in decks.items():
        numbers = range(1, row["pages"] + 1)
        slides.append(dict(asset_id=aid, pages=row["pages"], text_pages=row["text_pages"],
                           unmapped_pages=[n for n in numbers if (aid, n) not in page_links],
                           shared_pages=[n for n in numbers if len(page_links.get((aid, n), ())) > 1],
                           review_pages=[i["page_no"] for i in issues[aid]]))
    for key in trial_pages:
        for sid in page_links[key]:
            if not selected[sid]["trial"]:
                selected[sid]["shared_with_trial"] = True
    for mapping in _lines(folder, "offsets.jsonl"):
        if mapping.get("segment_id") in selected:
            selected[mapping["segment_id"]]["chunks"] += 1
    unpaired = sum(s["chunks"] for s in selected.values() if not s["pages"])
    chunks = Counter(ppt=0, sub=0)
    for c in _lines(folder, "chunks.jsonl"):
        if cid in c["chapter_ids"] and (c["source_kind"] == "sub" or
                (c["asset_id"], c["source_spans"][0]["page_no"]) in page_links):
            chunks[c["source_kind"]] += 1
    return dict(dataset_version=report["dataset_version"], chapter_id=cid, status="candidate",
                decks=slides, lectures=lectures, chapter_chunks=dict(chunks),
                unpaired_sub_chunks=unpaired, trial=_trial(folder, selected.keys()))
