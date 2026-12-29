"""Decode compact independent relation rows against the frozen original text."""

import re

from pydantic import ValidationError

from ..contracts.base import Text
from ..llm.engine import ProviderError
from .completion_reply import CompletionEdge, CompletionExtraction, check_relations, qualified_relation, reject
from .structured_reply import Envelope


class CompactEdge(CompletionEdge):
    span_ref: Text
    raw_condition: str | None = None


def trim_condition(condition):
    """Remove only outer sentence delimiters, never mathematical or lexical content."""
    return condition.strip().strip("，。；：、").strip()


class CompactExtraction(CompletionExtraction):
    relations: list[CompactEdge]


def contiguous_bounds(entry, refs):
    intervals = sorted((entry["units"][ref]["start"], entry["units"][ref]["end"]) for ref in refs)
    start, end = intervals[0]
    for left, right in intervals[1:]:
        if left > end:
            raise ProviderError("discontinuous_evidence")
        end = max(end, right)
    return start, end


def span_units(entry, span, *, contextual=False, closed_range=False):
    if span in entry["units"]:
        return [span]
    if contextual and re.fullmatch(r"D[1-9][0-9]*:D[1-9][0-9]*", span):
        refs = list(dict.fromkeys(span.split(":")))
        if any(ref not in entry["units"] for ref in refs):
            raise ProviderError("invalid_relation_span")
        if closed_range and len(refs) == 2:
            first, last = (entry["units"][ref] for ref in refs)
            if first["start"] > last["start"] or first["end"] > last["end"]:
                raise ProviderError("invalid_relation_span")
            refs += [key for key, unit in entry["units"].items() if unit["kind"] == "text"
                     and first["start"] <= unit["start"] and unit["end"] <= last["end"]]
        contiguous_bounds(entry, refs)
        return refs
    match = re.fullmatch(r"T([1-9][0-9]*):T([1-9][0-9]*)", span)
    if not match:
        raise ProviderError("invalid_relation_span")
    first, last = map(int, match.groups())
    if not 1 <= first <= last <= len(entry["units"]):
        raise ProviderError("invalid_relation_span")
    refs = [f"T{i}" for i in range(first, last + 1)]
    if any(ref not in entry["units"] for ref in refs):
        raise ProviderError("invalid_relation_span")
    return refs


def contextual_units(chunk, entry, span, anchors, *, closed_range=False):
    """Join only selected, contiguous originals from this independent relation reply."""
    refs = span_units(entry, span, contextual=True, closed_range=closed_range)
    start, end = contiguous_bounds(entry, refs)
    literal = chunk["text"][start:end]
    for name, anchor in anchors:
        if name not in literal and anchor not in refs:
            refs.append(anchor)
    contiguous_bounds(entry, refs)
    return sorted(refs, key=lambda ref: (entry["units"][ref]["start"], entry["units"][ref]["end"], ref))


def endpoint_row(raw):
    if not isinstance(raw, list) or len(raw) != 3 or any(type(value) is not str for value in raw):
        raise ValueError("compact endpoint row must contain three strings")
    local_id, name, anchor = raw
    return dict(id=local_id, name=name, name_evidence=[anchor], role="reference")


def check_compact_relations(chunk, offsets, entry, data, *, contextual=False, closed_range=False):
    envelope = Envelope.model_validate(data)
    items = [endpoint_row(raw) for raw in envelope.items]
    for raw in envelope.relations:
        if (not isinstance(raw, list) or len(raw) != 7 or any(type(value) is not str for value in raw[:6])
                or not isinstance(raw[6], list) or any(type(value) is not str for value in raw[6])):
            raise ValueError("compact relation row must contain six strings and an object array")
    checked = check_relations(chunk, offsets, entry, dict(items=items, relations=[]))
    result = CompactExtraction(**checked.model_dump())
    for rejection in result.candidate_rejections:
        if rejection["kind"] == "item":
            rejection["candidate"] = envelope.items[rejection["index"]]
    if envelope.relations and not result.items:
        raise ProviderError("no_grounded_items")
    endpoints = {item.local_id: i for i, item in enumerate(result.items)}
    for index, raw in enumerate(envelope.relations):
        head, kind, tail, span, condition, polarity, objects = raw
        try:
            if any(ref not in entry["objects"] for ref in objects):
                raise ProviderError("unknown_relation_object")
            if contextual:
                if head == tail or head not in endpoints or tail not in endpoints:
                    raise ProviderError("invalid_endpoint")
                selected = [result.items[endpoints[key]] for key in (head, tail)]
                anchors = [(item.name, item.name_selected_units[0]) for item in selected]
                refs = contextual_units(chunk, entry, span, anchors, closed_range=closed_range) + objects
            else:
                refs = span_units(entry, span) + objects
            candidate = dict(head=head, tail=tail, type=kind, basis="所选连续原文", evidence=refs,
                             condition=condition, condition_status="explicit" if condition.strip() else "unspecified",
                             polarity=polarity)
            edge = qualified_relation(chunk, offsets, entry, candidate, endpoints)
            if any(result.items[end].name not in edge.quote for end in (edge.head, edge.tail)):
                raise ProviderError("missing_relation_endpoint_context")
            fields = {"span_ref": span, "basis": edge.quote}
            if closed_range:
                trimmed = trim_condition(edge.condition)
                if bool(trimmed) != bool(edge.condition.strip()):
                    raise ProviderError("empty_relation_condition")
                fields.update(raw_condition=edge.condition, condition=trimmed)
            result.relations.append(CompactEdge.model_validate(edge.model_dump() | fields))
        except (ValidationError, ProviderError) as exc:
            reject(result, "relation", index, raw, exc)
    return result
