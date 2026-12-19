"""Build non-overlapping blocks from one teaching segment, retaining original coordinates."""

import hashlib
import re

from ..contracts import stable_id, validate_record

FILLER = re.compile(r"(?:呃+|嗯+|唔+|啊+)[。？！…，,.!?]*")
PUNCTUATION = "。！？；?!;"


def _clean(row, rules, edits):
    text = row["text"]
    location = {k: v for k, v in row.items() if k != "text"}
    if FILLER.fullmatch(text.strip()):
        edits.append(dict(location, start=0, end=len(text), before=text, after="",
                          reason="standalone vocal filler", action="filler"))
        return []
    hits = []
    for rule in rules:
        for match in re.finditer(re.escape(rule["variant"]), text):
            hits.append((match.start(), match.end(), rule))
    hits.sort(key=lambda hit: (hit[0], -hit[1]))
    pieces, cursor = [], 0
    for start, end, rule in hits:
        if start < cursor:
            continue
        nearby = text[max(0, start-32):start] + text[end:end+32]
        clear = (any(word in nearby for word in rule["context"])
                 and not any(word in nearby for word in rule["block"])
                 and not any(s < end and e > start and other is not rule for s, e, other in hits))
        original = text[start:end]
        value = rule["term"] if clear else original
        edits.append(dict(location, start=start, end=end, before=original, after=value,
                          action="corrected" if clear else "ambiguous", rule=rule["variant"],
                          reason=rule["reason"] if clear else "context missing, blocked or ambiguous"))
        if start > cursor:
            pieces.append((cursor, start, text[cursor:start]))
        pieces.append((start, end, value))
        cursor = end
    if cursor < len(text):
        pieces.append((cursor, len(text), text[cursor:]))
    return pieces


def _subtitle_units(rows, rules, edits):
    unit, size = [], 0
    for row in rows:
        if not row["text"].strip():
            continue
        for start, end, value in _clean(row, rules, edits):
            if not value or (len(value) != end-start and len(value) > 600):
                raise ValueError("invalid replacement length")
            # A length-changing replacement is indivisible in the source map.
            if len(value) != end-start and size + len(value) > 600:
                yield unit
                unit, size = [], 0
            while value:
                length = min(600-size, len(value))
                stop = next((i+1 for i in range(max(0, 349-size), length)
                             if value[i] in PUNCTUATION), length) if len(value) == end-start else length
                last = end if stop == len(value) else start + stop
                unit.append((row, start, last, value[:stop]))
                size += stop
                value, start = value[stop:], last
                if size == 600 or (size >= 350 and unit[-1][3][-1] in PUNCTUATION):
                    yield unit
                    unit, size = [], 0
    if unit:
        yield unit


def _blocks(rows, kind, rules, edits):
    if kind == "ppt":
        for row in rows:
            text, start = row["text"], 0
            while start < len(text):
                end = min(start + 4000, len(text))
                if end < len(text):
                    boundary = text.rfind("\n", start, end)
                    if boundary >= start:
                        end = boundary + 1
                if text[start:end].strip():
                    yield [[(row, start, end, text[start:end])]]
                start = end
        return
    block, size = [], 0
    for unit in _subtitle_units(rows, rules, edits):
        length = sum(len(piece[3]) for piece in unit)
        if size + length > 3500:
            yield block
            block, size = [], 0
        block.append(unit)
        size += length
    if block:
        yield block


def make_chunks(rows, course, asset_id, kind, version, chapters, rules):
    """Return (Chunk, offset map) pairs plus a separate edit ledger."""
    chunks, edits = [], []
    for block in _blocks(rows, kind, rules, edits):
        spans, offsets, texts = [], [], []
        length = 0
        for unit in block:
            for row, start, end, value in unit:
                position = {k: v for k, v in row.items() if k != "text"}
                spans.append(dict(position, start=start, end=end, original_text=row["text"][start:end]))
                offsets.append([length, length + len(value)])
                texts.append(value)
                length += len(value)
        identity = [version, asset_id, chapters, spans]
        chunk_id = stable_id("chunk", course, identity)
        chunk = dict(record_type="Chunk", schema_version="1.0", course_id=course, asset_id=asset_id,
                     chunk_id=chunk_id, dataset_version=version, source_kind=kind, chapter_ids=chapters,
                     text="".join(texts), source_spans=spans)
        validate_record(chunk)
        mapping = dict(chunk_id=chunk_id, offsets=offsets,
                       text_hash=hashlib.sha256(chunk["text"].encode()).hexdigest(),
                       unit_lengths=[sum(len(p[3]) for p in unit) for unit in block])
        chunks.append((chunk, mapping))
    return chunks, [dict(item, asset_id=asset_id) for item in edits]


def trace(chunk, mapping, start: int, end: int):
    """Resolve a half-open clean range. Return raw text, never the corrected spelling."""
    if (mapping["chunk_id"] != chunk["chunk_id"] or type(start) is not int or type(end) is not int
            or hashlib.sha256(chunk["text"].encode()).hexdigest() != mapping["text_hash"]
            or not 0 <= start < end <= len(chunk["text"])):
        raise ValueError("invalid chunk or clean interval")
    spans, texts, times, pages = [], [], [], []
    cursor = 0
    for (left, right), source in zip(mapping["offsets"], chunk["source_spans"], strict=True):
        if left != cursor or right <= left:
            raise ValueError("discontinuous map")
        cursor = right
        if right <= start or end <= left:
            continue
        raw = source["original_text"]
        lo, hi = max(start-left, 0), min(end-left, right-left)
        if len(raw) != right-left:
            lo, hi = 0, len(raw)
        position = {k: v for k, v in source.items() if k not in ("start", "end", "original_text")}
        if "page_no" in position:
            if position["page_no"] not in pages:
                pages.append(position["page_no"])
        elif position not in times:
            times.append(position)
        spans.append(dict(position, start=source["start"]+lo, end=source["start"]+hi))
        texts.append(raw[lo:hi])
    if cursor != len(chunk["text"]) or not "".join(texts).strip():
        raise ValueError("unmapped or blank quotation")
    quote = "".join(texts)
    evidence = dict(record_type="Evidence", schema_version="1.0", course_id=chunk["course_id"],
                    evidence_id=stable_id("evidence", chunk["course_id"], [chunk["chunk_id"], spans]),
                    chunk_id=chunk["chunk_id"], asset_id=chunk["asset_id"], quote=quote,
                    original_spans=spans, page_refs=pages, time_refs=times, valid=True, score=None,
                    invalid_reason=None, locator_version="offsets-1",
                    locator_method="exact" if quote == chunk["text"][start:end] else "normalized")
    validate_record(evidence)
    return evidence
