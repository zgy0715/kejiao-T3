"""Original mentions, canonical identities and source-local assertions."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .base import Model, Record, Source, Text, ref
from .materials import PageSpan, SubtitleSpan

RelationType = Literal["contains", "prerequisite", "contrasts", "applied_in"]
RunRefs = Annotated[list[ref("run")], Field(max_length=3)]


class Mention(Record):
    record_type: Literal["Mention"]
    mention_id: ref("mention")
    run_id: ref("run")
    chunk_id: ref("chunk")
    raw_name: Text
    context: Text
    spans: Annotated[list[PageSpan | SubtitleSpan], Field(min_length=1)]
    concept_id: ref("concept") | None


class CandidateScore(Model):
    left: ref("mention")
    right: ref("mention")
    method: Literal["dictionary", "character", "embedding"]
    score: Annotated[float, Field(ge=-1, le=1)]


class Mapping(Record):
    record_type: Literal["Mapping"]
    mapping_version: ref("mapping")
    candidate_scores: list[CandidateScore]
    decisions: list[ref("decision")]
    redirects: dict[ref("concept"), ref("concept")]
    encoder_revision: Text

    @model_validator(mode="after")
    def reject_cycles(self):
        resolved = set()
        for node in self.redirects:
            path = set()
            while node in self.redirects and node not in resolved:
                if node in path:
                    raise ValueError("circular concept redirect")
                path.add(node)
                node = self.redirects[node]
            resolved.update(path)
        return self


class Concept(Record):
    record_type: Literal["Concept"]
    concept_id: ref("concept")
    canonical_name: Text
    aliases: list[Text]
    mentions: list[ref("mention")]
    chapter_assignments: list[ref("chapter")]
    present_in_runs: list[ref("run")]


class SourceConcept(Record):
    record_type: Literal["SourceConcept"]
    source_concept_id: ref("source_concept")
    concept_id: ref("concept")
    source_kind: Source
    role: Literal["explained", "reference"]
    explained_runs: RunRefs
    endpoint_runs: RunRefs
    evidence_ids: Annotated[list[ref("evidence")], Field(min_length=1)]
    decision_ids: list[ref("decision")]
    naming_basis: Text
    mention_chapters: list[ref("chapter")]

    @model_validator(mode="after")
    def check_role(self):
        for runs in (self.explained_runs, self.endpoint_runs):
            if len(set(runs)) != len(runs):
                raise ValueError("a run can contribute only once to each role")
        votes = self.explained_runs if self.role == "explained" else self.endpoint_runs
        if len(votes) < 2:
            raise ValueError("source role requires at least two supporting runs")
        return self


class Relation(Record):
    record_type: Literal["Relation"]
    relation_id: ref("relation")
    head_id: ref("concept")
    type: RelationType
    tail_id: ref("concept")
    source_kind: Source
    conditions: list[Text]
    occurrence_chapters: list[ref("chapter")]
    evidence_ids: Annotated[list[ref("evidence")], Field(min_length=1)]
    decision_ids: list[ref("decision")]
    present_in_runs: RunRefs

    @model_validator(mode="after")
    def check_edge(self):
        if self.head_id == self.tail_id:
            raise ValueError("self loop")
        if len(self.present_in_runs) != len(set(self.present_in_runs)):
            raise ValueError("duplicate relation votes")
        return self
