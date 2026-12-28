"""Decode compact independent relation rows against the frozen original text."""

import re

from pydantic import ValidationError

from ..contracts.base import Text
from ..llm.engine import ProviderError
from .completion_reply import CompletionEdge, CompletionExtraction, check_relations, qualified_relation, reject
from .structured_reply import Envelope


class CompactEdge(CompletionEdge):
    span_ref: Text


class CompactExtraction(CompletionExtraction):
    relations: list[CompactEdge]


def span_units(entry, span):
    if span in entry["units"]:
        return [span]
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


def endpoint_row(raw):
    if not isinstance(raw, list) or len(raw) != 3 or any(type(value) is not str for value in raw):
        raise ValueError("compact endpoint row must contain three strings")
    local_id, name, anchor = raw
    return dict(id=local_id, name=name, name_evidence=[anchor], role="reference")


def check_compact_relations(chunk, offsets, entry, data):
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
            refs = span_units(entry, span) + objects
            candidate = dict(head=head, tail=tail, type=kind, basis="所选连续原文", evidence=refs,
                             condition=condition, condition_status="explicit" if condition.strip() else "unspecified",
                             polarity=polarity)
            edge = qualified_relation(chunk, offsets, entry, candidate, endpoints)
            if any(result.items[end].name not in edge.quote for end in (edge.head, edge.tail)):
                raise ProviderError("missing_relation_endpoint_context")
            result.relations.append(CompactEdge.model_validate(edge.model_dump() | {
                "span_ref": span, "basis": edge.quote}))
        except (ValidationError, ProviderError) as exc:
            reject(result, "relation", index, raw, exc)
    return result
