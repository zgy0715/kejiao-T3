"""Bind independently selected relationship candidates to original endpoint and span IDs."""

from typing import Any

from pydantic import Field

from .quality_reply import CompactExtraction, check_compact_relations
from .structured import condition_hints, indexed_pairs
from .structured_reply import Envelope


class PairEnvelope(Envelope):
    pair_relations: list[Any] = Field(default_factory=list)
    no_relation: list[str] = Field(default_factory=list)


class PairExtraction(CompactExtraction):
    pair_review: dict


def check_pair_relations(chunk, offsets, entry, data):
    reply = PairEnvelope.model_validate(data)
    candidates = indexed_pairs(chunk, entry)
    conditions = condition_hints(chunk, entry)
    items, relations = list(reply.items), list(reply.relations)
    used_ids = {row[0] for row in items if isinstance(row, list) and row}
    by_name = {(row[1], row[2]): row[0] for row in items if isinstance(row, list) and len(row) == 3}
    positive = set()

    def endpoint(name, anchor):
        key = (name, anchor)
        if key not in by_name:
            number = len(used_ids) + 1
            while f"M{number}" in used_ids:
                number += 1
            ref = f"M{number}"
            used_ids.add(ref)
            by_name[key] = ref
            items.append([ref, name, anchor])
        return by_name[key]

    for row in reply.pair_relations:
        if (not isinstance(row, list) or len(row) != 7 or any(type(v) is not str for v in row[:6])
                or not isinstance(row[6], list)):
            raise ValueError("invalid indexed relationship row")
        ref, kind, direction, span, condition, polarity, objects = row
        if ref not in candidates or direction not in {"LR", "RL"}:
            raise ValueError("unknown pair or direction")
        candidate = candidates[ref]
        left = endpoint(candidate["left"], candidate["left_anchor"])
        right = endpoint(candidate["right"], candidate["right_anchor"])
        head, tail = (left, right) if direction == "LR" else (right, left)
        span = candidate["span"] if span == ref else span
        condition = conditions[condition]["text"] if condition in conditions else condition
        relations.append([head, kind, tail, span, condition, polarity, objects])
        positive.add(ref)
    negative = set(reply.no_relation)
    if len(negative) != len(reply.no_relation) or not negative <= candidates.keys() or positive & negative:
        raise ValueError("overlapping or unknown indexed relationship assessments")
    reviewed = positive | negative
    checked = check_compact_relations(chunk, offsets, entry, dict(items=items, relations=relations),
                                      contextual=True, closed_range=True)
    return PairExtraction(**checked.model_dump(), pair_review=dict(raw=data, proposed=sorted(positive),
                          rejected=sorted(negative), unreviewed=sorted(candidates.keys() - reviewed),
                          omitted_fields=sorted({"pair_relations", "no_relation"} - data.keys())))
