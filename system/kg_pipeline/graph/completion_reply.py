"""Independent teaching and relation replies, with source-local object coverage receipts."""

from collections import Counter
from decimal import Decimal, DecimalException, InvalidOperation, localcontext
import operator
import re
from typing import Annotated, Any, Literal

from pydantic import Field, ValidationError

from ..contracts.base import Model, Text
from ..llm.engine import ProviderError
from .independent_reply import (IndependentEdge, IndependentExtraction, NamedIndependentItem,
                                check_independent, select_name)
from .structured_reply import Envelope, NamedStructuredEdge, _selection, check_relation


class TeachingEnvelope(Envelope):
    object_reviews: list[Any] = Field(default_factory=list)


class Cell(Model):
    object: str | None = None
    row: Annotated[int, Field(ge=1)]
    column: Annotated[int, Field(ge=1)]


class Calculation(Model):
    operation: Literal["sum", "count"]
    inputs: list[Cell]
    result: Cell


class TableFilter(Model):
    input_object: Text
    output_object: Text
    column: Annotated[int, Field(ge=1)]
    condition: Text
    evidence: list[Text]


class ObjectReview(Model):
    object: Text
    status: Literal["selected", "unrelated", "insufficient"]
    reason: Text
    item: str | None = None
    evidence: list[Text] = Field(default_factory=list)
    cells: list[Cell] = Field(default_factory=list)
    calculation: Calculation | None = None
    filter: TableFilter | None = None


class RelationCandidate(NamedStructuredEdge):
    condition_status: Literal["explicit", "unspecified"]
    polarity: Literal["positive", "negative", "uncertain"]


class CompletionEdge(IndependentEdge):
    condition_status: Literal["explicit", "unspecified"]
    polarity: Literal["positive"]


class CompletionExtraction(IndependentExtraction):
    relations: list[CompletionEdge]
    object_reviews: list[dict] = Field(default_factory=list)


def reject(result, kind, index, raw, error):
    reason = error.code if isinstance(error, ProviderError) else "invalid_" + kind + "_schema"
    result.candidate_rejections.append(dict(kind=kind, index=index, candidate=raw, reason=reason))


def cell_proof(entry, default, cell):
    ref = cell.object or default
    obj = entry["objects"].get(ref)
    if not obj or obj["kind"] != "table":
        raise ProviderError("cell_requires_table")
    rows = obj["representation"]["rows"]
    if cell.row > len(rows) or cell.column > len(rows[cell.row - 1]["cells"]):
        raise ProviderError("unknown_table_cell")
    raw = rows[cell.row - 1]["cells"][cell.column - 1]
    if raw["horizontal_merge"] or raw["vertical_merge"]:
        raise ProviderError("ambiguous_merged_cell")
    return dict(object=ref, object_id=obj["object_id"], row=cell.row, column=cell.column,
                text=raw["text"], locator=raw["locator"])


def calculate(entry, ref, calculation):
    inputs = [cell_proof(entry, ref, cell) for cell in calculation.inputs]
    result = cell_proof(entry, ref, calculation.result)
    keys = {(cell["object"], cell["row"], cell["column"]) for cell in inputs}
    if not inputs or len(keys) != len(inputs) or (result["object"], result["row"], result["column"]) in keys:
        raise ProviderError("invalid_calculation_cells")
    outcome = dict(operation=calculation.operation, inputs=inputs, result=result, status="pending_review")
    try:
        expected = Decimal(result["text"].strip())
        values = [Decimal(cell["text"].strip()) for cell in inputs] if calculation.operation == "sum" else []
        if not expected.is_finite() or not all(value.is_finite() for value in values):
            raise InvalidOperation
        if values:
            precision = max(v.adjusted() for v in values) - min(v.as_tuple().exponent for v in values) + len(str(len(values))) + 2
            if precision > 200 or any(abs(v.adjusted()) > 200 for v in values):
                raise InvalidOperation
            with localcontext() as context:
                context.prec = max(28, precision)
                computed = sum(values, Decimal(0))
        else:
            if any(not cell["text"].strip() or cell["text"].strip().upper() == "NULL" for cell in inputs):
                raise InvalidOperation
            computed = Decimal(len(inputs))
    except DecimalException:
        return outcome | {"computed": None, "matches": None}
    return outcome | {"computed": str(computed), "matches": computed == expected}


def filter_table(chunk, offsets, entry, selection):
    literal, objects = _selection(chunk, offsets, entry, selection.evidence)
    expression = re.escape(selection.condition.strip())
    if objects or not re.search(r"(?<![A-Za-z0-9_.])" + expression + r"(?![A-Za-z0-9_.%])", literal["quote"]):
        raise ProviderError("unlocated_filter_condition")
    match = re.fullmatch(r"\s*(.+?)\s*(>=|<=|<>|!=|==|>|<|=)\s*([+-]?\d+(?:\.\d+)?)\s*", selection.condition)
    if not match:
        raise ProviderError("unsupported_filter_condition")
    name, comparison, number = match.groups()
    compare = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le,
               "=": operator.eq, "==": operator.eq, "!=": operator.ne, "<>": operator.ne}[comparison]
    if selection.input_object == selection.output_object:
        raise ProviderError("filter_requires_distinct_tables")

    def rows(ref):
        obj = entry["objects"].get(ref)
        if not obj or obj["kind"] != "table":
            raise ProviderError("filter_requires_table")
        return [[cell_proof(entry, ref, Cell(row=i, column=j)) for j, _ in enumerate(row["cells"], 1)]
                for i, row in enumerate(obj["representation"]["rows"], 1)]

    inputs, outputs = rows(selection.input_object), rows(selection.output_object)
    if not inputs or not outputs or any(len(r) != len(inputs[0]) for r in inputs + outputs):
        raise ProviderError("filter_table_shape")
    column = selection.column - 1
    if column >= len(inputs[0]) or inputs[0][column]["text"].strip() != name.strip():
        raise ProviderError("filter_column_mismatch")
    outcome = dict(literal=literal, inputs=inputs, outputs=outputs, status="pending_review")
    try:
        threshold = Decimal(number)
        values = [Decimal(row[column]["text"].strip()) for row in inputs[1:]]
        if not all(v.is_finite() for v in values):
            raise InvalidOperation
        selected = [index for index, value in enumerate(values, 2) if compare(value, threshold)]
    except DecimalException:
        return outcome | {"selected_rows": None, "matches": None}
    texts = lambda rows: [[cell["text"] for cell in row] for row in rows]
    expected = [inputs[0], *[inputs[i - 1] for i in selected]]
    return outcome | {"selected_rows": selected, "matches": texts(expected) == texts(outputs)}


def object_review(chunk, offsets, entry, raw, names):
    row = ObjectReview.model_validate(raw)
    obj = entry["objects"].get(row.object)
    if not obj:
        raise ProviderError("unknown_object_review")
    literal = None
    if row.item or row.evidence or row.status == "selected":
        if row.item not in names or not row.evidence:
            raise ProviderError("object_review_requires_anchor")
        literal = select_name(chunk, offsets, entry, names[row.item], row.evidence)
    if row.status != "selected" and (row.cells or row.calculation or row.filter):
        raise ProviderError("unselected_object_has_cells")
    cells = [cell_proof(entry, row.object, cell) for cell in row.cells]
    if any(cell["object"] != row.object for cell in cells) or len({(c["row"], c["column"]) for c in cells}) != len(cells):
        raise ProviderError("invalid_object_cell_selection")
    calculation = calculate(entry, row.object, row.calculation) if row.calculation else None
    if calculation and row.object not in {c["object"] for c in [*calculation["inputs"], calculation["result"]]}:
        raise ProviderError("calculation_does_not_reference_object")
    filtered = filter_table(chunk, offsets, entry, row.filter) if row.filter else None
    if filtered and row.object not in {row.filter.input_object, row.filter.output_object}:
        raise ProviderError("filter_does_not_reference_object")
    return dict(raw=row.model_dump(), object=row.object, kind=obj["kind"], status=row.status,
                literal=literal, cells=cells, calculation=calculation, filter=filtered, qualification="pending_review")


def check_teaching(chunk, offsets, entry, data, *, single_name_anchor=False):
    envelope = TeachingEnvelope.model_validate(data)
    try:
        checked = check_independent(chunk, offsets, entry, dict(items=envelope.items, relations=[]),
                                    single_name_anchor=single_name_anchor)
    except ProviderError as exc:
        if not single_name_anchor or exc.code != "no_grounded_items":
            raise
        # Preserve previously accepted replies. For an entirely rejected compact reply,
        # a single literal text reference has the same meaning as its one-element list.
        items = []
        for raw in envelope.items:
            anchor = raw.get("name_evidence") if isinstance(raw, dict) else None
            if isinstance(anchor, str) and re.fullmatch(r"[TD][1-9][0-9]*", anchor):
                raw = raw | {"name_evidence": [anchor]}
            items.append(raw)
        if items == envelope.items:
            raise
        checked = check_independent(chunk, offsets, entry, dict(items=items, relations=[]),
                                    single_name_anchor=True)
    result = CompletionExtraction(**checked.model_dump())
    for i, raw in enumerate(envelope.relations):
        reject(result, "relation", i, raw, ProviderError("wrong_extraction_lane"))
    names = {item.local_id: item.name for item in result.items}
    counts = Counter(r.get("object") for r in envelope.object_reviews
                     if isinstance(r, dict) and isinstance(r.get("object"), str))
    for i, raw in enumerate(envelope.object_reviews):
        try:
            review = object_review(chunk, offsets, entry, raw, names)
            if counts[review["object"]] != 1:
                raise ProviderError("duplicate_object_review")
            result.object_reviews.append(review)
        except (ValidationError, ProviderError) as exc:
            reject(result, "object_review", i, raw, exc)
    return result


def qualified_relation(chunk, offsets, entry, raw, endpoints):
    row = RelationCandidate.model_validate(raw)
    if row.polarity != "positive":
        raise ProviderError("nonpositive_relation")
    if bool(row.condition.strip()) != (row.condition_status == "explicit"):
        raise ProviderError("condition_status_mismatch")
    original = row.model_dump(exclude={"condition_status", "polarity"})
    _, edge = check_relation(chunk, offsets, entry, original, endpoints)
    return CompletionEdge(**edge.model_dump(), head_ref=row.head, tail_ref=row.tail,
                          condition_status=row.condition_status, polarity=row.polarity)


def check_relations(chunk, offsets, entry, data):
    envelope = Envelope.model_validate(data)
    candidates, positions = [], []
    rejected = CompletionExtraction(items=[], relations=[], candidate_rejections=[])
    counts = Counter(row.get("id") for row in envelope.items if isinstance(row, dict) and isinstance(row.get("id"), str))
    for i, raw in enumerate(envelope.items):
        try:
            row = NamedIndependentItem.model_validate(raw)
            if counts[row.id] != 1:
                raise ProviderError("duplicate_endpoint_id")
            if row.role == "explained" or row.implicit or row.primary_explanation != [] or row.details != [] or row.missing != []:
                raise ProviderError("wrong_extraction_lane")
            candidates.append(raw)
            positions.append(i)
        except (ValidationError, ProviderError) as exc:
            reject(rejected, "item", i, raw, exc)
    checked = check_independent(chunk, offsets, entry, dict(items=candidates, relations=[]))
    result = CompletionExtraction(**checked.model_dump())
    for rejection in result.candidate_rejections:
        rejection["index"] = positions[rejection["index"]]
    result.candidate_rejections.extend(rejected.candidate_rejections)
    if (envelope.items or envelope.relations) and not result.items:
        raise ProviderError("no_grounded_items")
    endpoints = {item.local_id: i for i, item in enumerate(result.items)}
    for i, raw in enumerate(envelope.relations):
        try:
            result.relations.append(qualified_relation(chunk, offsets, entry, raw, endpoints))
        except (ValidationError, ProviderError) as exc:
            reject(result, "relation", i, raw, exc)
    return result


def coverage(entry, items, edges, reviews):
    """One request's actual uses and independent diagnostic assessments, never new votes."""
    reviewed = {row["object"]: row for row in reviews}
    result = {}
    for ref, obj in entry["objects"].items():
        uses = []
        for item in items:
            if ref in item["object_refs"]:
                uses.append(dict(kind="primary", mention_id=item["mention_id"]))
            for i, detail in enumerate(item["typed_details"]):
                if ref in detail["object_refs"]:
                    uses.append(dict(kind="detail", mention_id=item["mention_id"], detail=i))
        for i, edge in enumerate(edges):
            if ref in edge["object_refs"]:
                uses.append(dict(kind="relation", index=i))
        row = reviewed.get(ref)
        if row and row["status"] == "selected":
            uses.append(dict(kind="object_review", local_id=row["raw"]["item"]))
        for review in reviews:
            calculation = review["calculation"]
            if calculation and any(c["object"] == ref for c in [*calculation["inputs"], calculation["result"]]):
                uses.append(dict(kind="calculation", review_object=review["object"]))
            filtered = review["raw"]["filter"]
            if filtered and ref in {filtered["input_object"], filtered["output_object"]}:
                uses.append(dict(kind="filter", review_object=review["object"]))
        status = "selected" if uses else row["status"] if row else "unprocessed"
        result[ref] = dict(kind=obj["kind"], status=status, uses=uses,
                           assessment=row["status"] if row else None)
    return result
