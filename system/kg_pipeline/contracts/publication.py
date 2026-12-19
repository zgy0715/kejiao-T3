"""Immutable snapshot metadata, comparison, review and release manifests."""

from typing import Literal

from pydantic import Field, NonNegativeInt, model_validator

from .base import Coverage, Hash, Model, Purpose, Record, Source, State, Text, Timestamp, ref


class SourceTrace(Model):
    source_snapshot_id: ref("snapshot")
    source_record_id: ref("source_concept") | ref("relation")
    present_in_runs: list[ref("run")] = Field(min_length=1, max_length=3)
    evidence_ids: list[ref("evidence")] = Field(min_length=1)


class Provenance(Model):
    object_id: ref("concept") | ref("relation")
    sources: list[SourceTrace] = Field(min_length=1)

    @model_validator(mode="after")
    def check_sources(self):
        if len({s.source_snapshot_id for s in self.sources}) != len(self.sources):
            raise ValueError("duplicate snapshot in source list")
        for trace in self.sources:
            if len(set(trace.present_in_runs)) != len(trace.present_in_runs):
                raise ValueError("duplicate run in source trace")
            if self.object_id.startswith("relation:") != trace.source_record_id.startswith("relation:"):
                raise ValueError("incompatible trace type")
        return self


class Snapshot(Record):
    record_type: Literal["Snapshot"]
    snapshot_id: ref("snapshot")
    source_kind: Source | None
    chapter_ids: list[ref("chapter")]
    snapshot_type: Literal["source", "merged"]
    stage: Literal["raw", "stable", "located", "verified", "final"]
    scope_id: ref("scope")
    dataset_version: Text
    run_ids: list[ref("run")]
    input_snapshot_ids: list[ref("snapshot")]
    provenance: list[Provenance] = Field(default_factory=list)
    mapping_version: ref("mapping")
    policy_version: Text
    config_hash: Hash
    prompt_hash: Hash
    model: Text
    layout_version: Text | None
    parent_snapshot_id: ref("snapshot") | None
    status: State
    created_at: Timestamp
    content_hash: Hash

    @model_validator(mode="after")
    def check_origin(self):
        if len(set(self.run_ids)) != len(self.run_ids) or len(set(self.input_snapshot_ids)) != len(self.input_snapshot_ids):
            raise ValueError("duplicate snapshot input")
        if len({p.object_id for p in self.provenance}) != len(self.provenance):
            raise ValueError("duplicate fused object")
        inputs = set(self.input_snapshot_ids)
        if any(s.source_snapshot_id not in inputs for p in self.provenance for s in p.sources):
            raise ValueError("source trace outside merged inputs")
        if self.snapshot_id == self.parent_snapshot_id or self.snapshot_id in self.input_snapshot_ids:
            raise ValueError("snapshot cannot derive from itself")
        if self.snapshot_type == "source":
            if not self.source_kind or self.input_snapshot_ids or not self.run_ids:
                raise ValueError("source snapshot requires source runs only")
            if self.stage == "final" and self.status == "complete" and len(set(self.run_ids)) != 3:
                raise ValueError("a complete final source requires three runs")
        elif self.source_kind or self.run_ids or not self.input_snapshot_ids:
            raise ValueError("merged snapshot requires input snapshots instead of source runs")
        return self


class Comparison(Record):
    record_type: Literal["Comparison"]
    comparison_id: ref("comparison")
    scope_id: ref("scope")
    ppt_snapshot_id: ref("snapshot")
    subtitle_snapshot_id: ref("snapshot")
    mapping_version: ref("mapping")
    raw_diff: list[ref("relation")]
    metrics: dict[Text, float | None]
    created_at: Timestamp


class Review(Record):
    record_type: Literal["Review"]
    review_id: ref("review")
    comparison_id: ref("comparison")
    candidate_id: ref("relation")
    decision_id: ref("decision") | None
    page_ids: list[ref("asset")]
    status: Literal["pending", "complete", "failed"]
    verdict: Literal["ppt_support_found", "ppt_support_not_found", "insufficient_evidence"] | None
    reason: Text
    quotes: list[ref("evidence")]
    vote_counts: dict[Text, NonNegativeInt]
    model: Text
    config_hash: Hash
    query_terms: list[Text]
    searched_at: Timestamp | None

    @model_validator(mode="after")
    def check_review(self):
        if bool(self.verdict) != (self.status == "complete"):
            raise ValueError("only completed reviews can have a verdict")
        if self.verdict in ("ppt_support_found", "ppt_support_not_found"):
            if not self.page_ids or not self.decision_id or sum(self.vote_counts.values()) != 3:
                raise ValueError("a substantive conclusion needs candidates and three votes")
            if self.verdict == "ppt_support_found" and not self.quotes:
                raise ValueError("PPT support requires a quote")
        return self


class Release(Record):
    record_type: Literal["Release"]
    release_id: ref("release")
    purpose: Purpose
    scope_id: ref("scope")
    snapshot_ids: list[ref("snapshot")]
    comparison_ids: list[ref("comparison")]
    review_ids: list[ref("review")]
    asset_ids: list[ref("asset")]
    coverage: Coverage
    comparison_unavailable_reason: Text | None
    created_at: Timestamp

    @model_validator(mode="after")
    def check_comparability(self):
        if not self.snapshot_ids or bool(self.comparison_ids) == bool(self.comparison_unavailable_reason):
            raise ValueError("provide snapshots and either a comparison or an exclusion reason")
        if self.purpose == "experiment" and not self.comparison_ids:
            raise ValueError("formal experiment requires a comparison")
        return self
