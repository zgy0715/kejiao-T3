"""Public validation interface for offline course records."""

from typing import Annotated

from pydantic import Field, TypeAdapter

from .base import Record
from .graph import Concept, Mapping, Mention, Relation, SourceConcept
from .identity import count_votes, judgment_ids, relation_key, stable_id
from .learning import Answer, Demonstration, FactBlock, LearningCard
from .materials import Asset, Chunk, Evidence, LectureMap, Scope
from .publication import Comparison, Release, Review, Snapshot
from .runs import Attempt, Decision, Request, Run

__all__ = ["validate_record", "validate_bundle", "record_schema", "count_votes",
           "relation_key", "stable_id", "judgment_ids"]

_RECORD = TypeAdapter(Annotated[
    Asset | Chunk | Evidence | LectureMap | Scope | Run | Request | Attempt | Decision
    | Concept | Mapping | Mention | Relation | SourceConcept | Snapshot | Comparison
    | Release | Review | LearningCard | FactBlock | Demonstration | Answer,
    Field(discriminator="record_type"),
])


def validate_record(data: dict) -> Record:
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return _RECORD.validate_python(data, context={"course_id": data.get("course_id")})


def record_schema() -> dict:
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **_RECORD.json_schema()}


def validate_bundle(data: list[dict]) -> list[Record]:
    from .bundle import check_links

    if not isinstance(data, list) or not data:
        raise ValueError("expected a non-empty array of records")
    records = [validate_record(item) for item in data]
    check_links(records)
    return records
