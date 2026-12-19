"""Stable IDs use immutable keys supplied by the caller, never display names."""

import hashlib
import json
import re
from typing import get_args

from pydantic import PositiveInt

from .base import SLUG, Hash, Model, Stage, Text, ref
from .graph import RelationType
from .runs import Run


def stable_id(kind: str, course_id: str, identity: object) -> str:
    if not re.fullmatch(SLUG, kind) or not re.fullmatch(SLUG, course_id):
        raise ValueError("invalid type or course namespace")
    payload = json.dumps(identity, sort_keys=True, allow_nan=False, separators=(",", ":"),
                         ensure_ascii=False)
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"{kind}:{course_id}:{digest}"


def relation_key(head: str, kind: str, tail: str) -> tuple[str, str, str]:
    pattern = rf"concept:({SLUG}):[a-zA-Z0-9._-]+"
    left, right = re.fullmatch(pattern, head), re.fullmatch(pattern, tail)
    if not left or not right or left[1] != right[1] or head == tail:
        raise ValueError("two distinct concept IDs in one course required")
    if kind not in get_args(RelationType):
        raise ValueError("unknown relation type")
    if kind == "contrasts" and head > tail:
        head, tail = tail, head
    return head, kind, tail


class JudgmentInput(Model):
    course_id: Text
    experiment_id: ref("experiment")
    group_no: PositiveInt
    scope_id: ref("scope")
    stage: Stage
    object_key: Text
    input_hash: Hash
    evidence_ids: list[ref("evidence")]
    policy_version: Text
    prompt_hash: Hash
    config_hash: Hash
    model: Text
    provider: Text
    model_revision: Text | None


def judgment_ids(**fields) -> tuple[str, list[str]]:
    """Return a decision ID and three request IDs, independent of retry state."""
    item = JudgmentInput.model_validate(fields, context={"course_id": fields.get("course_id")})
    if item.stage == "extraction":
        raise ValueError("extraction uses run identity, not downstream judgment IDs")
    key = item.model_dump()
    return stable_id("decision", item.course_id, key), [
        stable_id("request", item.course_id, key | {"vote_no": number}) for number in (1, 2, 3)
    ]


def check_rounds(runs: list[Run]) -> None:
    groups = {(r.course_id, r.experiment_id, r.group_no, r.scope_id, r.source_kind,
               r.dataset_version, r.config_hash, r.prompt_hash, r.model) for r in runs}
    if len(groups) != 1 or len(runs) != 3 or len({r.run_id for r in runs}) != 3:
        raise ValueError("expected three independent runs of one source and configuration")
    if {r.replicate_no for r in runs if r.status == "complete"} != {1, 2, 3}:
        raise ValueError("all three rounds must be complete")


def count_votes(runs: list[dict], occurrences: list[str]) -> int:
    """One already-normalized assertion, one source, one full set of runs."""
    parsed = [Run.model_validate(r, context={"course_id": r.get("course_id")}) for r in runs]
    check_rounds(parsed)
    seen = set(occurrences)
    if not seen.issubset(r.run_id for r in parsed):
        raise ValueError("occurrence outside the selected runs")
    return len(seen)
