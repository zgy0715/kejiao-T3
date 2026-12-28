"""Validate independently selected reference anchors, explanations and supplementary evidence."""

from collections import Counter
from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter, ValidationError

from ..contracts.base import Model, Text
from ..llm.engine import ProviderError
from .extraction import Citation, locate
from .structured_reply import (DetailKind, Envelope, NamedStructuredDetail, StructuredEdge,
                               StructuredExtraction, StructuredItem, _selection, check_relation, inspect_role)

LocalId = Annotated[str, Field(pattern=r"^M[1-9][0-9]*$")]
REFERENCES = TypeAdapter(list[Text])
MISSING_FIELDS = TypeAdapter(list[DetailKind])


class NamedIndependentItem(Model):
    id: LocalId
    name: Text
    implicit: bool = False
    role: Literal["explained", "reference", "mention"]
    name_evidence: list[Text]
    primary_explanation: Any = Field(default_factory=list)
    details: Any = Field(default_factory=list)
    missing: Any = Field(default_factory=list)


class IndependentItem(StructuredItem):
    local_id: LocalId
    name_literal: Citation
    name_selected_units: list[Text]
    primary_selected_units: Any
    primary_error: str | None


class IndependentEdge(StructuredEdge):
    head_ref: LocalId
    tail_ref: LocalId


class IndependentExtraction(StructuredExtraction):
    items: list[IndependentItem]
    relations: list[IndependentEdge]


def select_name(chunk, offsets, entry, name, references):
    literal, objects = _selection(chunk, offsets, entry, references)
    if objects:
        raise ProviderError("name_requires_text_only")
    if name not in literal["quote"]:
        raise ProviderError("unsupported_name")
    return literal


def select_primary(chunk, offsets, entry, name, name_literal, name_refs, primary_refs, original_role):
    """Return the effective citation and role without assigning any new explanation evidence."""
    error = None
    try:
        references = REFERENCES.validate_python(primary_refs, strict=True)
        if not references:
            if original_role == "explained":
                raise ProviderError("missing_primary_explanation")
            literal, objects, selected = name_literal, [], name_refs
        else:
            literal, objects = _selection(chunk, offsets, entry, references)
            name_start = name_literal["start"] + name_literal["quote"].index(name)
            if not (literal["start"] <= name_start and
                    name_start + len(name) <= literal["start"] + len(literal["quote"])):
                raise ProviderError("primary_name_anchor_mismatch")
            selected = references
    except (ValidationError, ProviderError) as exc:
        error = exc.code if isinstance(exc, ProviderError) else "invalid_primary_schema"
        literal, objects, selected = name_literal, [], name_refs

    role = "mention" if error and original_role == "explained" else original_role
    proof = locate(chunk, offsets, Citation.model_validate(literal))
    role, diagnostics = inspect_role(chunk, proof, entry, role, objects)
    if error and original_role == "explained":
        diagnostics["disposition"] = "missing_or_invalid_primary"
    return literal, objects, selected, role, diagnostics, error


def check_independent(chunk, offsets, entry, data, *, single_name_anchor=False):
    proposed = Envelope.model_validate(data)
    result = IndependentExtraction(items=[], relations=[], candidate_rejections=[])
    endpoints = {}
    counts = Counter(row.get("id") for row in proposed.items
                     if isinstance(row, dict) and isinstance(row.get("id"), str))

    def reject(kind, index, raw, error, **context):
        reason = error.code if isinstance(error, ProviderError) else "invalid_" + kind + "_schema"
        result.candidate_rejections.append(dict(kind=kind, index=index, candidate=raw,
                                                reason=reason, **context))

    for index, raw in enumerate(proposed.items):
        try:
            row = NamedIndependentItem.model_validate(raw)
            if counts[row.id] != 1:
                raise ProviderError("duplicate_endpoint_id")
            if single_name_anchor and len(row.name_evidence) != 1:
                raise ProviderError("single_name_anchor_required")
            name_literal = select_name(chunk, offsets, entry, row.name, row.name_evidence)
        except (ValidationError, ProviderError) as exc:
            reject("item", index, raw, exc)
            continue

        literal, objects, units, role, diagnostics, error = select_primary(
            chunk, offsets, entry, row.name, name_literal, row.name_evidence,
            row.primary_explanation, row.role)
        if error:
            reject("primary_explanation", index, row.primary_explanation, ProviderError(error))

        details = []
        if not isinstance(row.details, list):
            reject("detail", index, row.details, ProviderError("invalid_detail_schema"))
        else:
            for i, raw_detail in enumerate(row.details):
                try:
                    detail = NamedStructuredDetail.model_validate(raw_detail)
                    text, detail_objects = _selection(chunk, offsets, entry, detail.evidence, literal=False)
                    details.append(dict(kind=detail.kind, literal=text, object_refs=detail_objects,
                                        selected_units=detail.evidence, status="pending_review"))
                except (ValidationError, ProviderError) as exc:
                    reject("detail", index, raw_detail, exc, detail_index=i)
        try:
            missing = MISSING_FIELDS.validate_python(row.missing, strict=True)
        except ValidationError as exc:
            reject("missing", index, row.missing, exc)
            missing = []

        endpoints[row.id] = len(result.items)
        result.items.append(IndependentItem(local_id=row.id, name=row.name, implicit=row.implicit,
            name_literal=Citation.model_validate(name_literal), name_selected_units=row.name_evidence,
            primary_selected_units=row.primary_explanation, primary_error=error,
            role=role, details=[], **literal, original_role=row.role, diagnostics=diagnostics,
            object_refs=objects, selected_units=units, typed_details=details, missing=missing))

    for index, raw in enumerate(proposed.relations):
        try:
            row, edge = check_relation(chunk, offsets, entry, raw, endpoints)
            result.relations.append(IndependentEdge(**edge.model_dump(), head_ref=row.head, tail_ref=row.tail))
        except (ValidationError, ProviderError) as exc:
            reject("relation", index, raw, exc)
    if (proposed.items or proposed.relations) and not result.items:
        raise ProviderError("no_grounded_items")
    return result
