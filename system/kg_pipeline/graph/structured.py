"""Freeze graph-6 input units and typed object receipts against original materials."""

from hashlib import sha256
from collections import defaultdict
from bisect import bisect_right
from itertools import combinations
from pathlib import Path
import re
from typing import Annotated, Literal

from pydantic import Field, model_validator

from ..contracts.base import Hash, Model, Text, ref
from ..llm.plan import digest
from ..preparation.inventory import digest as file_hash
from ..preparation.segments import trace
from ..preparation.structured.audit import _verify_subtitles
from ..preparation.structured.slides import read_structured_slides
from ..teaching.segments import inspect_excerpt

POLICY = "graph-6-input-1"
PROOF_POLICY = "structured-proof-1"


class ObjectLocation(Model):
    part: Text
    page_no: Annotated[int, Field(ge=1)]
    xml_path: list[Annotated[int, Field(ge=0)]]
    xml_sha256: Hash


class ObjectProof(Model):
    schema_version: Literal["structured-proof-1"]
    course_id: Text
    asset_id: ref("asset")
    chunk_id: ref("chunk")
    source_sha256: Hash
    object_id: Hash
    locator: ObjectLocation
    kind: Literal["formula", "table", "code", "connector", "chart", "formatted_text"]
    representation: dict
    representation_hash: Hash

    @model_validator(mode="after")
    def check_identity(self):
        expected = sha256(f"{self.source_sha256}|{self.locator.part}|{self.locator.xml_path}".encode()).hexdigest()
        if (self.object_id != expected or digest(self.representation) != self.representation_hash
                or any(v.split(":")[1] != self.course_id for v in (self.asset_id, self.chunk_id))):
            raise ValueError("structured proof identity differs")
        return self


def _representation(obj, page_objects):
    kind = obj["kind"]
    if obj["status"] != "parsed":
        return None
    if kind == "formula":
        return kind, {"latex": obj["latex"], "raw_math_text": obj["raw_math_text"]}
    if kind == "table":
        return kind, {"rows": [{ "cells": [dict(text=c["text"], locator=c["locator"],
                                grid_span=c["grid_span"], row_span=c["row_span"],
                                horizontal_merge=c["horizontal_merge"], vertical_merge=c["vertical_merge"])
                                for c in row]} for row in obj["rows"]]}
    if kind == "code":
        return kind, {"text": obj["text"], "language_hint": obj["language_hint"]}
    if kind == "connector":
        data = {key: obj[key] for key in ("start_connection", "end_connection", "start_arrow", "end_arrow")}
        for end in ("start", "end"):
            sid = obj[end + "_connection"]["shape_id"]
            matches = [p for p in page_objects if p["kind"] in ("shape", "code", "image", "group", "frame")
                       and p.get("shape_id") == sid]
            if len(matches) == 1:
                shape = matches[0]
                data[end + "_endpoint"] = dict(object_id=shape["object_id"], text=shape.get("text"),
                                               locator=shape["locator"])
        return kind, data
    if kind == "chart":
        return kind, {"series": obj["series"]}
    if kind == "paragraph" and obj["formatted"] != obj["text"]:
        return "formatted_text", {"text": obj["text"], "formatted": obj["formatted"]}
    return None


def _proof(chunk, asset, obj, page_objects):
    result = _representation(obj, page_objects)
    if result is None:
        return None
    kind, representation = result
    data = dict(schema_version=PROOF_POLICY, course_id=chunk["course_id"], asset_id=asset["asset_id"],
                chunk_id=chunk["chunk_id"], source_sha256=asset["content_hash"], object_id=obj["object_id"],
                locator=obj["locator"], kind=kind, representation=representation,
                representation_hash=digest(representation))
    return ObjectProof.model_validate(data).model_dump()


def _verify_source(asset, report, root):
    if (report["status"] != "parsed" or report["course_id"] != asset["course_id"]
            or report["asset_id"] != asset["asset_id"] or report["source_sha256"] != asset["content_hash"]
            or report["file"] != Path(asset["local_path"]).as_posix()):
        raise ValueError("structured report does not match source asset")
    path = (root / report["file"]).resolve()
    if not path.is_relative_to(root) or file_hash(path) != asset["content_hash"]:
        raise ValueError("structured source original differs")
    data = report["data"]
    if asset["asset_kind"] == "ppt":
        fresh = read_structured_slides(path)
        if fresh != data:
            raise ValueError("structured slide report differs from original")
        return {p["page_no"]: p for p in fresh["pages"]}
    _verify_subtitles(path, data)
    return data


def _text_units(chunk, offsets, subtitle=None):
    from .extraction import boundaries

    text = chunk["text"]
    points = boundaries(text)
    units = {f"T{i}": dict(kind="text", start=a, end=b)
             for i, (a, b) in enumerate(zip(points, points[1:]), 1)}
    groups = set()
    if chunk["source_kind"] == "ppt":
        # Try short introductions and adjacent titles. The checker only proposes an exact
        # range in this original chunk, and never assigns it to an extraction round.
        if len(chunk["source_spans"]) == 1:
            origin = chunk["source_spans"][0]
            if origin["original_text"] == text:
                for i, start in enumerate(points[:-1]):
                    if not text[start:].strip():
                        continue
                    for stop in points[i + 1:i + 4]:
                        if not text[start:stop].strip():
                            continue
                        proof = trace(chunk, offsets, start, stop)
                        diagnosis = inspect_excerpt(chunk, proof)
                        candidate = diagnosis["candidate"]
                        if candidate:
                            span, = candidate["original_spans"]
                            a, b = span["start"] - origin["start"], span["end"] - origin["start"]
                            if 0 <= a < b <= len(text) and text[a:b] == candidate["quote"]:
                                groups.add((a, b))
    else:
        by_entry = {}
        for span, (a, b) in zip(chunk["source_spans"], offsets["offsets"], strict=True):
            by_entry.setdefault(span["entry_id"], []).append((span, a, b))
        originals = {r["entry_id"]: r for r in subtitle["entries"]}
        for group in subtitle["groups"]:
            ids = group["entry_ids"]
            if len(ids) < 2 or not all(i in by_entry for i in ids):
                continue
            pieces = [p for i in ids for p in by_entry[i]]
            if len({tuple(group["chapter_ids"]), tuple(chunk["chapter_ids"])}) != 1:
                continue
            if any(parts[0][0]["start"] != 0 or parts[-1][0]["end"] != len(originals[i]["text"])
                   or any(x[0]["end"] != y[0]["start"] for x, y in zip(parts, parts[1:]))
                   for i in ids for parts in [by_entry[i]]):
                continue
            if all(x[2] == y[1] for x, y in zip(pieces, pieces[1:])):
                groups.add((pieces[0][1], pieces[-1][2]))
    for i, (a, b) in enumerate(sorted(groups), 1):
        units[f"D{i}"] = dict(kind="complete_range", start=a, end=b)
    return units


def prepare_structured_input(bundle, offsets, report, root):
    """Verify the selected original assets and freeze source-local structured units."""
    from .extraction import identity_offsets

    if report.get("policy") != "structured-1":
        raise ValueError("expected structured-1 report")
    root = Path(root).resolve()
    assets = {r["asset_id"]: r for r in bundle if r["record_type"] == "Asset"}
    entries, verified = {}, {}
    reports = {f["asset_id"]: f for f in report["files"] if f.get("asset_id")}
    for chunk in (c for c in bundle if c["record_type"] == "Chunk"):
        cid, aid = chunk["chunk_id"], chunk["asset_id"]
        asset = assets[aid]
        if aid not in verified:
            if aid not in reports:
                raise ValueError("source absent from structured report")
            verified[aid] = _verify_source(asset, reports[aid], root)
        mapping = offsets[cid] if offsets is not None else identity_offsets(chunk)
        trace(chunk, mapping, 0, len(chunk["text"]))
        src = verified[aid]
        proofs = {}
        if chunk["source_kind"] == "ppt":
            for span in chunk["source_spans"]:
                page = src[span["page_no"]]
                if page["legacy_text"][span["start"]:span["end"]] != span["original_text"]:
                    raise ValueError("structured page excerpt differs from original input")
                # Whole-page literal coverage is a conservative object inclusion rule.
                # Partial page chunks retain their text; they cannot borrow unselected objects.
                if span["start"] == 0 and span["end"] == len(page["legacy_text"]):
                    for obj in page["objects"]:
                        proof = _proof(chunk, asset, obj, page["objects"])
                        if proof:
                            proofs[f"O{len(proofs)+1}"] = proof
        else:
            raw = {r["entry_id"]: r for r in src["entries"]}
            for span in chunk["source_spans"]:
                row = raw[span["entry_id"]]
                if (row["text"][span["start"]:span["end"]] != span["original_text"]
                        or row["start_ms"] != span["start_ms"] or row["end_ms"] != span["end_ms"]):
                    raise ValueError("structured subtitle excerpt differs from original input")
        entries[cid] = dict(chunk_id=cid, asset_id=aid, course_id=chunk["course_id"],
                            source=chunk["source_kind"], source_sha256=asset["content_hash"],
                            text_hash=sha256(chunk["text"].encode()).hexdigest(),
                            offsets_hash=digest(mapping), offsets=mapping,
                            units=_text_units(chunk, mapping, src if chunk["source_kind"]=="sub" else None),
                            objects=proofs)
    return seal(entries)


def seal(entries):
    sources = {s: digest({cid: e for cid, e in entries.items() if e["source"] == s})
               for s in sorted({e["source"] for e in entries.values()})}
    return dict(policy=POLICY, chunks=entries, sources=sources,
                manifest_hash=digest([POLICY, sources]))


def validate_entry(entry, chunk, asset, mapping=None):
    cid = chunk["chunk_id"]
    if (entry["chunk_id"] != cid or entry["asset_id"] != chunk["asset_id"]
            or entry["course_id"] != chunk["course_id"] or entry["source"] != chunk["source_kind"]
            or entry["source_sha256"] != asset["content_hash"]
            or entry["text_hash"] != sha256(chunk["text"].encode()).hexdigest()
            or entry["offsets_hash"] != digest(entry["offsets"])
            or mapping is not None and entry["offsets_hash"] != digest(mapping)):
        raise ValueError("structured input chunk differs")
    trace(chunk, entry["offsets"], 0, len(chunk["text"]))
    pages = {s["page_no"] for s in chunk["source_spans"] if "page_no" in s}
    intervals = []
    for key, unit in entry["units"].items():
        a, b = unit["start"], unit["end"]
        if type(a) is not int or type(b) is not int or not 0 <= a < b <= len(chunk["text"]):
            raise ValueError("invalid structured text unit")
        if unit["kind"] == "text" and key.startswith("T"):
            intervals.append((a, b))
        elif not (unit["kind"] == "complete_range" and key.startswith("D")):
            raise ValueError("invalid structured unit kind")
    cursor = 0
    for a, b in sorted(intervals):
        if a != cursor:
            raise ValueError("text units do not exactly cover chunk")
        cursor = b
    if cursor != len(chunk["text"]):
        raise ValueError("text units do not exactly cover chunk")
    hints = entry.get("literal_names", [])
    if not isinstance(hints, list) or len({row["name"] for row in hints}) != len(hints):
        raise ValueError("invalid literal name hints")
    for row in hints:
        if not row["name"].strip() or not row["anchors"] or len(set(row["anchors"])) != len(row["anchors"]):
            raise ValueError("invalid literal name anchors")
        for ref in row["anchors"]:
            unit = entry["units"].get(ref, {})
            if unit.get("kind") != "text" or row["name"] not in chunk["text"][unit["start"]:unit["end"]]:
                raise ValueError("name hint outside source text")
    for key, raw in entry["objects"].items():
        obj = ObjectProof.model_validate(raw)
        if (not key.startswith("O") or obj.chunk_id != cid or obj.asset_id != chunk["asset_id"]
                or obj.course_id != chunk["course_id"] or obj.locator.page_no not in pages
                or obj.source_sha256 != asset["content_hash"] or chunk["source_kind"] != "ppt"):
            raise ValueError("structured object outside chunk")


def validate_input(bundle, offsets, prepared):
    expected = seal(prepared["chunks"])
    if expected != prepared:
        raise ValueError("structured manifest changed")
    assets = {r["asset_id"]: r for r in bundle if r["record_type"] == "Asset"}
    chunks = {c["chunk_id"]: c for c in bundle if c["record_type"] == "Chunk"}
    if set(chunks) != set(prepared["chunks"]):
        raise ValueError("structured manifest covers a different chunk set")
    for cid, chunk in chunks.items():
        validate_entry(prepared["chunks"][cid], chunk, assets[chunk["asset_id"]], offsets[cid])


def add_literal_hints(bundle, prepared, names):
    """Bind only literal occurrences of development vocabulary to original T anchors."""
    terms = {name.strip() for name in names if 2 <= len(name.strip()) <= 30
             or len(name.strip()) == 1 and "\u4e00" <= name.strip() <= "\u9fff"}
    patterns = [re.compile(re.escape(term), re.I) for term in sorted(terms)]
    entries = {}
    for chunk in (row for row in bundle if row["record_type"] == "Chunk"):
        entry = prepared["chunks"][chunk["chunk_id"]]
        hits = defaultdict(set)
        units = sorted((unit["start"], unit["end"], ref) for ref, unit in entry["units"].items()
                       if unit["kind"] == "text")
        starts = [start for start, _, _ in units]
        for pattern in patterns:
            for match in pattern.finditer(chunk["text"]):
                _, end, ref = units[bisect_right(starts, match.start()) - 1]
                if match.end() <= end:
                    hits[match.group()].add(ref)
        ranked = sorted(hits, key=lambda name: (-len(hits[name]), -len(name), name))[:72]
        names_in_chunk = [dict(name=name, anchors=sorted(hits[name], key=lambda ref: int(ref[1:]))) for name in ranked]
        entries[chunk["chunk_id"]] = dict(entry, literal_names=names_in_chunk)
    return seal(entries)


def literal_pairs(entry, chunk=None):
    """Nearby name pairs are review candidates, never assertions or votes."""
    pairs = []
    text = chunk["text"] if chunk else None
    for left, right in combinations(entry.get("literal_names", []), 2):
        options = []
        for a in left["anchors"]:
            for b in right["anchors"]:
                i, j = int(a[1:]), int(b[1:])
                if abs(i-j) > 6:
                    continue
                lo, hi = sorted((i,j))
                cue = 0
                if text is not None:
                    start,end = entry["units"][f"T{lo}"]["start"],entry["units"][f"T{hi}"]["end"]
                    passage = text[start:end]
                    # A shorter string embedded only in a longer term is not a distinct occurrence.
                    lspans = [m.span() for m in re.finditer(re.escape(left["name"]), passage)]
                    rspans = [m.span() for m in re.finditer(re.escape(right["name"]), passage)]
                    if not any(x[1]<=y[0] or y[1]<=x[0] for x in lspans for y in rspans):
                        continue
                    cue = int(bool(re.search(r"是|称为|属于|基于|用于|用|包含|构成|包括|比较|需要", passage)))
                options.append((-cue,abs(i-j),i,j))
        if not options:
            continue
        rank,distance,a,b = min(options)
        lo,hi = sorted((a,b))
        pairs.append((rank,distance,lo,dict(left=left["name"],right=right["name"],left_anchor=f"T{a}",right_anchor=f"T{b}",span=f"T{lo}" if lo==hi else f"T{lo}:T{hi}")))
    pairs.sort(key=lambda x:(x[0],x[1],x[2],x[3]["left"],x[3]["right"]))
    return [row for _,_,_,row in pairs[:50]]


def indexed_pairs(chunk, entry):
    return {f"P{i}": row for i, row in enumerate(literal_pairs(entry, chunk), 1)}


def condition_hints(chunk, entry):
    """Exact, optional condition phrases. Selection and semantic qualification remain independent."""
    candidates = {}
    pattern = re.compile(r"(?:若|如果|当|只有|只要|满足条件)[^，。；：\n]{1,40}|在[^，。；：\n]{1,32}?(?:中|时)|只能(?:对|用于)[^，。；：\n]{1,38}")
    for ref, unit in entry["units"].items():
        if unit["kind"] != "text":
            continue
        passage = chunk["text"][unit["start"]:unit["end"]]
        for match in pattern.finditer(passage):
            candidates.setdefault(match.group(), ref)
    return {f"C{i}": dict(text=text, anchor=ref) for i, (text, ref) in enumerate(candidates.items(), 1)}


def relation_windows(chunk, entry):
    """Suggest explicit contiguous ranges around a referring sentence, without selecting evidence."""
    text = chunk["text"]
    units = sorted(((ref, unit) for ref, unit in entry["units"].items() if unit["kind"] == "text"),
                   key=lambda pair: pair[1]["start"])
    complete = [unit for unit in entry["units"].values() if unit["kind"] == "complete_range"]
    pattern = r"^\s*(?:(?:那么|所以|因此|然后|而|接下来|这里|同时)[，、：:\s]*){0,2}(?:它|其|该|这个|这种|这类|这样|上述|this\b|that\b|it\b)"
    ranges = []
    for i, (ref, unit) in enumerate(units):
        if i == 0 or not re.match(pattern, text[unit["start"]:unit["end"]], re.I):
            continue
        previous = units[i - 1][1]["start"]
        start = max((row["start"] for row in complete if row["end"] == unit["start"]), default=previous)
        first = next(key for key, row in units[:i] if row["start"] <= start < row["end"])
        ranges.append(f"{first}:{ref}")
    return ranges


def extended_passages(chunk, entry):
    """Offer bounded original subtitle continuations, for independent selection by each round."""
    if chunk["source_kind"] != "sub":
        return []
    text = chunk["text"]
    sentences = {u["start"]: (key, u) for key, u in entry["units"].items() if u["kind"] == "text"}
    result = []
    for key, unit in entry["units"].items():
        if unit["kind"] != "complete_range":
            continue
        refs, end = [key], unit["end"]
        for _ in range(6):
            if end not in sentences:
                break
            ref, next_unit = sentences[end]
            sentence = text[end:next_unit["end"]].strip()
            if (len(sentence) <= 3 or next_unit["end"] - unit["start"] > 420
                    or re.search(r"接下来(?:讲|我们|还有)|下一个(?:问题|主题)|下一(?:节|章)|另一个问题", sentence[:55])):
                break
            refs.append(ref)
            end = next_unit["end"]
            if "谢谢" in sentence or "一会再讲" in sentence:
                break
        if len(refs) > 1:
            result.append(dict(evidence=refs, text=text[unit["start"]:end]))
    return result


def render(chunk, entry, *, compact_tables=False, contextual_ranges=False, preferred_passages=False,
           extended_context=False, literal_context=False, indexed_context=False):
    import json

    def representation(obj):
        value = obj["representation"]
        if compact_tables and obj["kind"] == "table":
            return {"rows": [dict(row=i, cells=[dict(column=j, text=cell["text"],
                grid_span=cell["grid_span"], row_span=cell["row_span"],
                merged=bool(cell["horizontal_merge"] or cell["vertical_merge"]))
                for j, cell in enumerate(row["cells"], 1)]) for i, row in enumerate(value["rows"], 1)]}
        return value

    text = chunk["text"]
    rendered = dict(units=[dict(id=i, kind=u["kind"], text=text[u["start"]:u["end"]])
                                 for i, u in entry["units"].items()],
                           objects=[dict(id=i, kind=o["kind"], representation=representation(o))
                                    for i, o in entry["objects"].items()])
    if contextual_ranges:
        rendered["relation_windows"] = relation_windows(chunk, entry)
    if preferred_passages:
        complete = [unit for unit in rendered["units"] if unit["kind"] == "complete_range"]
        sentences = [unit for unit in rendered["units"] if unit["kind"] == "text"]
        endings = {entry["units"][unit["id"]]["end"]: unit["id"] for unit in sentences}
        continuations = defaultdict(list)
        for unit in complete:
            prior = endings.get(entry["units"][unit["id"]]["start"])
            if prior:
                continuations[prior].append(unit["id"])
        rendered = dict(complete_passages=complete, **(rendered | {"units": sentences}),
                        continuations=dict(continuations))
    if extended_context:
        rendered = dict(extended_passages=extended_passages(chunk, entry), **rendered)
    if literal_context:
        rendered["literal_names"] = entry.get("literal_names", [])
        rendered["literal_pairs"] = indexed_pairs(chunk, entry) if indexed_context else literal_pairs(entry, chunk)
        if indexed_context:
            rendered["condition_hints"] = condition_hints(chunk, entry)
    return json.dumps(rendered, ensure_ascii=False, separators=(",", ":"))


def stable_object_context(rows, entries):
    """Only objects selected with the same literal proof in two distinct runs are sent to judges."""
    by_proof, receipts = defaultdict(set), {}
    for row in rows:
        for ref in row["object_refs"]:
            proof = entries[row["chunk_id"]]["objects"][ref]
            key = (row["evidence_id"], proof["object_id"])
            by_proof[key].add(row["run_id"])
            first = receipts.setdefault(key, proof)
            if first["representation_hash"] != proof["representation_hash"]:
                raise ValueError("structured object representation changed across selections")
    context = defaultdict(list)
    for key, rounds in sorted(by_proof.items()):
        if len(rounds) >= 2:
            context[key[0]].append(receipts[key])
    return dict(context)
