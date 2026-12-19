"""Map candidate teaching ranges without deriving labels from the other source."""

from collections import defaultdict

from ..contracts import stable_id, validate_bundle
from .inventory import record


def chapters(course, slug):
    return [f"chapter:{course}:{slug}"] if slug else []


def split_lecture(rows, parts):
    """Slice by the original SRT entry number, retaining unassigned intervals."""
    positions = {int(row["entry_id"]): i for i, row in enumerate(rows)}
    offset = 0
    for part in parts:
        last = part.last if part.last is not None else int(rows[-1]["entry_id"])
        if part.first not in positions or last not in positions:
            raise ValueError("teaching boundary missing in SRT")
        begin, end = positions[part.first], positions[last] + 1
        if begin < offset or end <= begin:
            raise ValueError("overlapping or reversed teaching ranges")
        if begin > offset:
            yield None, rows[offset:begin]
        yield part, rows[begin:end]
        offset = end
    if offset < len(rows):
        yield None, rows[offset:]


def groups(rows, mapped):
    """Unknown chapters are never concatenated, nor are distant or missing entries."""
    block = []
    for row in rows:
        if block and (not mapped or not row["text"].strip() or not block[-1]["text"].strip()
                      or row["start_ms"] - block[-1]["end_ms"] >= 120_000
                      or int(row["entry_id"]) != int(block[-1]["entry_id"]) + 1):
            yield block
            block = []
        block.append(row)
    if block:
        yield block


def map_lectures(files, plan, version):
    lectures, parts, trials = [], {}, []
    page_links = defaultdict(list)
    for (course, name), (asset, info, rows, _) in files.items():
        if asset["asset_kind"] != "sub" or info["status"] != "parsed":
            continue
        spec = plan.courses[course]
        aid = asset["asset_id"]
        lecture_id = stable_id("lecture", course, [info["date"], info["periods"], name])
        segments, ranges, details, sources = [], [], [], [aid]
        for part, entries in split_lecture(rows, spec.lectures.get(name, [])):
            chapter_ids = chapters(course, part.chapter if part else None)
            first, last = entries[0], entries[-1]
            sid = stable_id("segment", course, [aid, first["entry_id"], last["entry_id"], version])
            segment = dict(segment_id=sid, asset_id=aid, chapter_ids=chapter_ids,
                           start_ms=first["start_ms"], end_ms=last["end_ms"])
            pages = []
            for deck, start, end in part.pages if part else []:
                target = files.get((course, deck))
                if not target or target[1]["status"] != "parsed" or end > target[1].get("pages", 0):
                    raise ValueError(f"missing deck or invalid candidate pages: {deck}")
                deck_id = target[0]["asset_id"]
                pages.append(dict(asset_id=deck_id, first=start, last=end))
                if deck_id not in sources:
                    sources.append(deck_id)
                for page in range(start, end+1):
                    page_links[deck_id, page].append(dict(lecture_id=lecture_id, segment_id=sid))
            details.append(dict(segment_id=sid, first=first["entry_id"], last=last["entry_id"],
                                chapter_ids=chapter_ids, pages=pages,
                                basis=part.basis if part else "教学边界未核实",
                                trial=bool(part and part.trial)))
            segments.append(segment)
            ranges.extend(pages)
            parts[sid] = entries
            if part and part.trial:
                trials.append((lecture_id, segment, pages))
        info.update(lecture_id=lecture_id, segments=details, mapping="candidate" if ranges else "pending",
                    note=spec.notes.get(name, ""))
        lectures.append(record("LectureMap", course, lecture_id=lecture_id, asset_ids=sources,
                               segments=segments, page_ranges=ranges, basis="候选映射，逐段依据见质量报告",
                               coverage_status="unknown", video_asset_id=None,
                               calibration_segments=[], checkpoints=[]))
    return lectures, parts, page_links, trials


def trial_records(trials, lectures, chunks, maps, assets, version):
    if not trials:
        return []
    if len({t[0] for t in trials}) != 1:
        raise ValueError("select just one development lecture per plan")
    lid = trials[0][0]
    lecture = next(item for item in lectures if item["lecture_id"] == lid)
    course = lecture["course_id"]
    selected = {t[1]["segment_id"] for t in trials}
    pages = [page for _, _, ranges in trials for page in ranges]
    slide_keys = {(p["asset_id"], n) for p in pages for n in range(p["first"], p["last"]+1)}
    sub_ids = {t[1]["asset_id"] for t in trials}
    ids = sub_ids | {p["asset_id"] for p in pages}
    subset, excluded = [], []
    for chunk, mapping in zip(chunks, maps, strict=True):
        if chunk["asset_id"] not in ids:
            continue
        if chunk["source_kind"] == "ppt":
            include = (chunk["asset_id"], chunk["source_spans"][0]["page_no"]) in slide_keys
        else:
            include = mapping["segment_id"] in selected
        if include:
            subset.append(chunk)
        else:
            for span in chunk["source_spans"]:
                excluded.append(dict(asset_id=chunk["asset_id"], reason="outside candidate range",
                                     span={k: v for k, v in span.items() if k != "original_text"}))
    if {c["source_kind"] for c in subset} != {"ppt", "sub"}:
        raise ValueError("trial requires text from both sources")
    scope = record("Scope", course, scope_id=stable_id("scope", course, [version, sorted(selected), pages]),
                   purpose="trial", segment_ids=sorted(selected), page_ranges=pages,
                   excluded_spans=excluded, coverage=dict(ppt="unknown", sub="unknown"),
                   basis="候选教学段与主题页段，仅供开发，未冻结", manifest_hash=version,
                   development_overlap=True)
    clipped = dict(lecture, asset_ids=sorted(ids), segments=[t[1] for t in trials], page_ranges=pages)
    result = [a for a in assets if a["asset_id"] in ids] + [clipped, scope, *subset]
    validate_bundle(result)
    return result
