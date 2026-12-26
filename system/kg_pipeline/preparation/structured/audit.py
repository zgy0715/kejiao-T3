"""Run and verify independent, local document reports for an entire course plan."""

from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile, BadZipFile
import xml.etree.ElementTree as ET
from pptx.exc import PythonPptxError
from lxml.etree import XMLSyntaxError

from ...contracts import stable_id
from ..inventory import digest
from ..pipeline import verify_positions
from ..plan import Plan
from ..readers import read_slides, read_srt
from . import POLICY
from .slides import A, M, P, plain_text, read_structured_slides
from .subtitles import read_structured_subtitles


def _verify_slides(path, data):
    """Re-read the legacy projection and resolve each independently recorded XML path."""
    legacy = read_slides(path)
    if len(data["pages"]) != len(legacy):
        raise ValueError("slide count changed")
    checks = Counter()
    resource_hashes = {}
    with ZipFile(path) as package:
        for page, old in zip(data["pages"], legacy, strict=True):
            if page["page_no"] != old["page_no"] or page["legacy_text"] != old["text"]:
                raise ValueError(f"legacy text mismatch on page {page['page_no']}")
            checks["legacy_text_matches"] += 1
            root = ET.fromstring(package.read(page["part"]))

            def resolve(locator):
                if locator["part"] != page["part"] or locator["page_no"] != page["page_no"]:
                    raise ValueError("XML locator crossed a page")
                node = root
                for index in locator["xml_path"]:
                    node = node[index]
                if sha256(ET.tostring(node)).hexdigest() != locator["xml_sha256"]:
                    raise ValueError("XML locator hash mismatch")
                checks["verified_xml_locations"] += 1
                return node

            for obj in page["objects"]:
                node = resolve(obj["locator"])
                if obj["kind"] == "paragraph":
                    a, b = obj["legacy_span"]
                    if obj["text"] != page["legacy_text"][a:b] or obj["text"] != plain_text(node):
                        raise ValueError("paragraph excerpt differs")
                if obj["kind"] == "formula":
                    if obj["raw_math_text"] != "".join(n.text or "" for n in node.iter(M + "t")):
                        raise ValueError("formula tokens differ")
                if obj["kind"] == "code":
                    body = node.find(P + "txBody")
                    if body is None or obj["text"] != "\n".join(plain_text(p) for p in body.iter(A + "p")):
                        raise ValueError("code excerpt differs")
                if obj["kind"] == "table":
                    for row in obj["rows"]:
                        for cell in row:
                            node = resolve(cell["locator"])
                            if cell["text"] != "\n".join(plain_text(p) for p in node.iter(A + "p")):
                                raise ValueError("table excerpt differs")
                for res in obj.get("resources", []) + obj.get("preview_resources", []):
                    if res["status"] != "located":
                        continue
                    part = res["part"]
                    if part not in resource_hashes:
                        with package.open(part) as stream:
                            h = sha256()
                            while block := stream.read(1 << 20):
                                h.update(block)
                        resource_hashes[part] = h.hexdigest()
                    if resource_hashes[part] != res["sha256"]:
                        raise ValueError("embedded part hash mismatch")
                    checks["verified_resource_refs"] += 1
    if digest(path) != data["source_sha256"]:
        raise ValueError("slide file changed")
    return dict(checks)


def _verify_subtitles(path, data):
    originals, issues = read_srt(path)
    if originals != data["entries"] or issues != data["issues"]:
        raise ValueError("raw subtitle entries changed")
    entries = {r["entry_id"]: r for r in originals}
    order = []
    verified_chunks = 0
    for group in data["groups"]:
        rows = [entries[n] for n in group["entry_ids"]]
        order.extend(group["entry_ids"])
        if (group["start_ms"], group["end_ms"]) != (rows[0]["start_ms"], rows[-1]["end_ms"]):
            raise ValueError("subtitle group time differs")
        pairs = [(p["chunk"], p["offsets"]) for p in group["mapped_chunks"]]
        verify_positions(rows, pairs)
        verified_chunks += len(pairs)
        by_cue = defaultdict(list)
        for chunk, offsets in pairs:
            for span, (left, right) in zip(chunk["source_spans"], offsets["offsets"], strict=True):
                by_cue[span["entry_id"]].append(chunk["text"][left:right])
        if group["reading_text"] != "\n".join("".join(by_cue[r["entry_id"]]) for r in rows
                                                  if by_cue[r["entry_id"]]):
            raise ValueError("reading text differs from offset map")
    if order != [r["entry_id"] for r in originals]:
        raise ValueError("subtitle groups lost, duplicated or reordered cues")
    for edit in data["edits"]:
        row = entries[edit["entry_id"]]
        if (row["text"][edit["start"]:edit["end"]] != edit["before"]
                or row["start_ms"] != edit["start_ms"] or row["end_ms"] != edit["end_ms"]):
            raise ValueError("subtitle edit differs from original")
    if digest(path) != data["source_sha256"]:
        raise ValueError("subtitle file changed")
    return dict(verified_subtitle_entries=len(originals), verified_subtitle_chunks=verified_chunks)


def _file_summary(data):
    if "pages" in data:
        objects = [o for page in data["pages"] for o in page["objects"]]
        by_kind = Counter(o["kind"] for o in objects)
        by_state = defaultdict(Counter)
        for obj in objects:
            by_state[obj["kind"]][obj["status"]] += 1
        by_page = Counter(kind for page in data["pages"] for kind in {o["kind"] for o in page["objects"]})
        return dict(slides=len(data["pages"]), object_counts=dict(by_kind),
                    object_status={k: dict(v) for k, v in by_state.items()}, object_pages=dict(by_page),
                    baseline_pages=sum(any(o["kind"] == "paragraph" and o["formatted"] != o["text"]
                                           for o in p["objects"]) for p in data["pages"]))
    return dict(subtitle_entries=len(data["entries"]), subtitle_groups=len(data["groups"]),
                multi_cue_groups=sum(len(g["entry_ids"]) > 1 for g in data["groups"]),
                unknown_cue_entries=sum(len(g["entry_ids"]) for g in data["groups"] if not g["chapter_ids"]),
                subtitle_issues=dict(Counter(i["kind"] for i in data["issues"])),
                subtitle_edits=dict(Counter(e["action"] for e in data["edits"])))


def _report_file(root, path, course, spec, expected):
    name = path.relative_to(root).as_posix()
    kind = "sub" if path.suffix.lower() == ".srt" else "ppt"
    entry = dict(course_id=course, file=name, kind=kind, status="parsed")
    try:
        checksum = digest(path)
        aid = stable_id("asset", course, [name, checksum])
        entry.update(asset_id=aid, source_sha256=checksum)
        if expected and checksum != expected:
            raise ValueError("file differs from registered hash")
        if path.suffix.lower() == ".ppt":
            entry.update(status="legacy_pending", reason="legacy binary presentation needs local conversion")
        else:
            if kind == "ppt":
                data = read_structured_slides(path)
                entry["chapter"] = spec.decks.get(path.name)
                check = _verify_slides(path, data)
            else:
                data = read_structured_subtitles(path, course, asset_id=aid,
                         parts=spec.lectures.get(path.name, ()), rules=[t.model_dump() for t in spec.terms])
                check = _verify_subtitles(path, data)
            entry.update(data=data, summary=_file_summary(data), verification=check)
        if digest(path) != checksum:
            raise ValueError("source changed during audit")
    except (ValueError, OSError, KeyError, IndexError, ET.ParseError, BadZipFile,
            PythonPptxError, XMLSyntaxError) as exc:
        entry.update(status="failed", reason=f"{type(exc).__name__}: {exc}")
    return entry


def _aggregate(files):
    counts, kinds, pages, issue, edits = Counter(), Counter(), Counter(), Counter(), Counter()
    states = defaultdict(Counter)
    for entry in files:
        counts.update(entry.get("verification", {}))
        summary = entry.get("summary", {})
        for key, value in summary.items():
            if isinstance(value, int):
                counts[key] += value
        kinds.update(summary.get("object_counts", {}))
        pages.update(summary.get("object_pages", {}))
        issue.update(summary.get("subtitle_issues", {}))
        edits.update(summary.get("subtitle_edits", {}))
        for kind, values in summary.get("object_status", {}).items():
            states[kind].update(values)
    return dict(files=len(files), file_status=dict(Counter(f["status"] for f in files)),
                object_counts=dict(kinds), object_pages=dict(pages),
                object_status={k: dict(v) for k, v in states.items()}, subtitle_issues=dict(issue),
                subtitle_edits=dict(edits), **counts)


def audit_structure(root, plan_path):
    root, plan_path = Path(root).resolve(), Path(plan_path)
    plan = Plan.model_validate_json(plan_path.read_text(encoding="utf-8-sig"))
    files = [_report_file(root, path, course, plan.courses[course],
                          plan.hashes.get(path.relative_to(root).as_posix()))
             for course, path in plan.discover(root)]
    courses = {c: _aggregate([f for f in files if f["course_id"] == c]) for c in plan.courses}
    return dict(policy=POLICY, plan_sha256=digest(plan_path), courses=courses, files=files,
                summary=_aggregate(files))
