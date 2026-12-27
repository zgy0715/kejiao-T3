"""Validate graph-6 candidate references and record incomplete selections without adding votes."""

from typing import Any, Literal

from pydantic import ValidationError

from ..contracts.base import Model, Text
from ..contracts.graph import RelationType
from ..llm.engine import ProviderError
from ..teaching.segments import inspect_excerpt
from .extraction import Citation, Item, Edge, locate

DetailKind = Literal["definition", "condition", "method", "step", "termination",
                     "property", "formula", "code", "example"]


class NamedStructuredItem(Model):
    name: Text
    implicit: bool = False
    role: Literal["explained", "reference", "mention"]
    evidence: list[Text]
    details: list[Any]
    missing: list[DetailKind]


class NamedStructuredDetail(Model):
    kind: DetailKind
    evidence: list[Text]


class NamedStructuredEdge(Model):
    head: Text
    tail: Text
    type: RelationType
    condition: str
    basis: Text
    evidence: list[Text]


class Envelope(Model):
    items: list[Any]
    relations: list[Any]


class StructuredItem(Item):
    object_refs: list[str]
    selected_units: list[str]
    original_role: str
    diagnostics: dict
    typed_details: list[dict]
    missing: list[DetailKind]


class StructuredEdge(Edge):
    object_refs: list[str]
    selected_units: list[str]


class StructuredExtraction(Model):
    items: list[StructuredItem]
    relations: list[StructuredEdge]
    candidate_rejections: list[dict]


def _selection(chunk, offsets, entry, refs, *, literal=True):
    if not refs or len(set(refs)) != len(refs):
        raise ProviderError("invalid_evidence_units")
    intervals, objects = [], []
    for key in refs:
        if key in entry["units"]:
            unit = entry["units"][key]
            intervals.append((unit["start"], unit["end"]))
        elif key in entry["objects"]:
            objects.append(key)
        else:
            raise ProviderError("unknown_evidence_unit")
    if not intervals:
        if literal:
            raise ProviderError("literal_anchor_required")
        return None, objects
    intervals.sort()
    start, end = intervals[0]
    for left, right in intervals[1:]:
        if left > end:
            raise ProviderError("discontinuous_evidence")
        end = max(end, right)
    value = dict(start=start, quote=chunk["text"][start:end])
    try:
        locate(chunk, offsets, Citation.model_validate(value))
    except ValueError:
        raise ProviderError("unlocated_quote") from None
    return value, objects


def inspect_role(chunk, proof, entry, original_role, objects):
    diagnostics = inspect_excerpt(chunk, proof)
    if diagnostics["candidate"] is not None:
        diagnostics["candidate"]["status"] = "pending_review"
    issues = set(diagnostics["issues"])
    role = original_role
    if role == "explained" and issues.intersection({"title_only", "method_gap", "list_truncated"}):
        role = "mention"
    if role == "explained" and "formula_risk" in issues and not any(
            entry["objects"][o]["kind"] in {"formula", "formatted_text"} for o in objects):
        role = "mention"
    if role != original_role:
        diagnostics["disposition"] = "incomplete_explanation"
    return role, diagnostics


def check_relation(chunk, offsets, entry, raw, endpoints):
    row = NamedStructuredEdge.model_validate(raw)
    if row.head == row.tail or row.head not in endpoints or row.tail not in endpoints:
        raise ProviderError("invalid_endpoint")
    literal, objects = _selection(chunk, offsets, entry, row.evidence)
    condition = row.condition.strip()
    if condition and condition not in literal["quote"]:
        raise ProviderError("unlocated_condition")
    return row, StructuredEdge(head=endpoints[row.head], tail=endpoints[row.tail],
        type=row.type, condition=condition, basis=row.basis, **literal,
        object_refs=objects, selected_units=row.evidence)


def check_structured(chunk, offsets, entry, data):
    proposed = Envelope.model_validate(data)
    result = StructuredExtraction(items=[], relations=[], candidate_rejections=[])
    names = {}

    def reject(kind, index, raw, error, **context):
        reason = error.code if isinstance(error, ProviderError) else "invalid_" + kind + "_schema"
        result.candidate_rejections.append(dict(kind=kind, index=index, candidate=raw,
                                                reason=reason, **context))

    for index, raw in enumerate(proposed.items):
        try:
            row = NamedStructuredItem.model_validate(raw)
            literal, objects = _selection(chunk, offsets, entry, row.evidence)
            if row.name not in literal["quote"]:
                raise ProviderError("unsupported_name")
        except (ValidationError, ProviderError) as exc:
            reject("item", index, raw, exc)
            continue
        proof = locate(chunk, offsets, Citation.model_validate(literal))
        role, diagnostics = inspect_role(chunk, proof, entry, row.role, objects)
        details = []
        for i, raw_detail in enumerate(row.details):
            try:
                detail = NamedStructuredDetail.model_validate(raw_detail)
                detail_literal, detail_objects = _selection(chunk, offsets, entry, detail.evidence, literal=False)
                if not set(detail_objects) <= set(objects):
                    raise ProviderError("detail_outside_item")
                if detail_literal is not None and (
                        detail_literal["start"] < literal["start"]
                        or detail_literal["start"]+len(detail_literal["quote"]) > literal["start"]+len(literal["quote"])):
                    raise ProviderError("detail_outside_item")
                details.append(dict(kind=detail.kind, literal=detail_literal, object_refs=detail_objects,
                                    selected_units=detail.evidence, status="pending_review"))
            except (ValidationError, ProviderError) as exc:
                reject("detail", index, raw_detail, exc, detail_index=i)
        # Duplicate selections retain their own receipts, but endpoints use the first identity.
        names.setdefault(row.name, len(result.items))
        result.items.append(StructuredItem(name=row.name, implicit=row.implicit, role=role, details=[],
                          **literal, original_role=row.role, diagnostics=diagnostics, object_refs=objects,
                          selected_units=row.evidence, typed_details=details, missing=row.missing))
    for index, raw in enumerate(proposed.relations):
        try:
            _, edge = check_relation(chunk, offsets, entry, raw, names)
            result.relations.append(edge)
        except (ValidationError, ProviderError) as exc:
            reject("relation", index, raw, exc)
    if (proposed.items or proposed.relations) and not result.items:
        raise ProviderError("no_grounded_items")
    return result
