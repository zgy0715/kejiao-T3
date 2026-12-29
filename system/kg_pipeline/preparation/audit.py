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


def audit_courses(data, root, plan_path):
    """Inventory all verified preparation assets and count candidate coverage from original cues."""
    folder, report = _verified(data, root, plan_path)
    originals, issues = defaultdict(list), defaultdict(list)
    for row in _lines(folder, "originals.jsonl"):
        originals[row["asset_id"]].append(row)
    for row in _lines(folder, "issues.jsonl"):
        issues[row["asset_id"]].append(row)
    intervals = {segment["segment_id"]: segment for lecture in read(folder / "lectures.json")
                 for segment in lecture["segments"]}
    chunk_counts = Counter(row["asset_id"] for row in _lines(folder, "chunks.jsonl"))
    segment_chunks = Counter(row["segment_id"] for row in _lines(folder, "offsets.jsonl") if "segment_id" in row)
    courses = {}
    for course in sorted({row["course_id"] for row in report["files"]}):
        files = [row for row in report["files"] if row["course_id"] == course]
        decks = {row["asset_id"]: row for row in files if row["kind"] == "ppt" and row["status"] == "parsed"}
        chapter_ids = sorted({cid for row in files for cid in row.get("chapter_ids", [])}
                             | {cid for row in files for seg in row.get("segments", []) for cid in seg["chapter_ids"]})
        chapters = {cid: dict(ppt=dict(files=0, pages=0, text_pages=0, mapped_pages=0, shared_pages=0, decks=[]),
                              sub=dict(lectures=0, segments=0, entries=0, nonempty_entries=0, paired_entries=0,
                                       unpaired_entries=0, ranges=[]), coverage=dict(ppt="unknown", sub="unknown"))
                    for cid in chapter_ids}
        links, lecture_sets = defaultdict(set), defaultdict(set)
        totals = Counter(files=len(files), ppt_files=0, ppt_parsed=0, ppt_pages=0, ppt_text_pages=0,
                         subtitle_files=0, subtitle_entries=0, subtitle_nonempty_entries=0,
                         assigned_entries=0, unassigned_entries=0, paired_entries=0, unpaired_entries=0,
                         unclassified_ppt_pages=0, legacy_ppt_files=0, failed_files=0)
        file_rows, unassigned, unpaired = [], [], []
        for row in files:
            aid = row["asset_id"]
            item = dict(row, issues=issues[aid], chunks=chunk_counts[aid])
            file_rows.append(item)
            totals["failed_files"] += row["status"] == "failed"
            if row["kind"] == "ppt":
                totals["ppt_files"] += 1
                totals["legacy_ppt_files"] += row["status"] in ("legacy_pending", "legacy_unprocessed", "unsupported")
                if aid in decks:
                    totals["ppt_parsed"] += 1
                    totals["ppt_pages"] += row["pages"]
                    totals["ppt_text_pages"] += row["text_pages"]
                    if not row.get("chapter_ids"):
                        totals["unclassified_ppt_pages"] += row["pages"]
                continue
            totals["subtitle_files"] += 1
            if row["status"] != "parsed":
                continue
            cues = {int(cue["entry_id"]): cue for cue in originals[aid]}
            if len(cues) != row["entries"]:
                raise ValueError("subtitle inventory differs from prepared original count")
            totals["subtitle_entries"] += len(cues)
            totals["subtitle_nonempty_entries"] += sum(bool(cue["text"].strip()) for cue in cues.values())
            used = set()
            item["ranges"] = []
            for segment in row["segments"]:
                sid = segment["segment_id"]
                first, last = int(segment["first"]), int(segment["last"])
                selected = {n for n in cues if first <= n <= last}
                if used & selected or not selected:
                    raise ValueError("invalid or overlapping subtitle inventory ranges")
                used.update(selected)
                cids = segment["chapter_ids"]
                pages = segment["pages"]
                # A page link counts only when it belongs to this chapter and has been parsed.
                matched = {cid: [p for p in pages if p["asset_id"] in decks
                                 and cid in decks[p["asset_id"]]["chapter_ids"]] for cid in cids}
                interval = intervals[sid]
                details = dict(segment, lecture_id=row["lecture_id"], asset_id=aid, date=row["date"],
                               start_ms=interval["start_ms"], end_ms=interval["end_ms"], entries=len(selected),
                               nonempty_entries=sum(bool(cues[n]["text"].strip()) for n in selected),
                               chunks=segment_chunks[sid], paired=bool(cids and all(matched.values())))
                item["ranges"].append(details)
                if not cids:
                    totals["unassigned_entries"] += len(selected)
                    unassigned.append(details)
                    continue
                totals["assigned_entries"] += len(selected)
                totals["paired_entries" if details["paired"] else "unpaired_entries"] += len(selected)
                if not details["paired"]:
                    unpaired.append(details)
                for cid in cids:
                    sub = chapters[cid]["sub"]
                    lecture_sets[cid].add(row["lecture_id"])
                    sub["segments"] += 1
                    sub["entries"] += details["entries"]
                    sub["nonempty_entries"] += details["nonempty_entries"]
                    sub["paired_entries" if matched[cid] else "unpaired_entries"] += details["entries"]
                    sub["ranges"].append(details)
                    for page in matched[cid]:
                        for n in range(page["first"], page["last"] + 1):
                            links[page["asset_id"], n, cid].add(sid)
            if used != cues.keys():
                raise ValueError("subtitle inventory does not cover all prepared original entries")
        for cid, chapter in chapters.items():
            ppt = chapter["ppt"]
            for aid, deck in decks.items():
                if cid not in deck["chapter_ids"]:
                    continue
                pages = range(1, deck["pages"] + 1)
                mapped = [n for n in pages if links.get((aid, n, cid))]
                shared = [n for n in mapped if len(links[aid, n, cid]) > 1]
                ppt["files"] += 1
                ppt["pages"] += deck["pages"]
                ppt["text_pages"] += deck["text_pages"]
                ppt["mapped_pages"] += len(mapped)
                ppt["shared_pages"] += len(shared)
                ppt["decks"].append(dict(asset_id=aid, path=deck["path"], pages=deck["pages"],
                                         mapped_pages=mapped, shared_pages=shared,
                                         unmapped_pages=[n for n in pages if n not in mapped],
                                         review_pages=[i["page_no"] for i in issues[aid]]))
            chapter["sub"]["lectures"] = len(lecture_sets[cid])
        if (totals["assigned_entries"] + totals["unassigned_entries"] != totals["subtitle_entries"]
                or totals["paired_entries"] + totals["unpaired_entries"] != totals["assigned_entries"]):
            raise ValueError("course subtitle inventory counts do not reconcile")
        courses[course] = dict(totals=dict(totals), chapters={cid.rsplit(":", 1)[-1]: value for cid, value in chapters.items()},
                               files=file_rows, unassigned_ranges=unassigned, unpaired_ranges=unpaired)
    return dict(dataset_version=report["dataset_version"], status="candidate", courses=courses)
