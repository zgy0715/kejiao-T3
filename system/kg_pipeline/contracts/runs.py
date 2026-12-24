"""Model execution, individual requests and independent decisions."""

from datetime import datetime
from typing import Literal

from pydantic import NonNegativeInt, PositiveInt, model_validator

from .base import Hash, Model, Record, Round, Source, Stage, State, Text, Timestamp, ref


class Usage(Model):
    input_tokens: NonNegativeInt
    output_tokens: NonNegativeInt


def check_times(start, finish):
    if finish and (not start or datetime.fromisoformat(finish) < datetime.fromisoformat(start)):
        raise ValueError("invalid execution interval")


class Run(Record):
    record_type: Literal["Run"]
    run_id: ref("run")
    experiment_id: ref("experiment")
    group_no: PositiveInt
    scope_id: ref("scope")
    dataset_version: Text
    replicate_no: Round
    source_kind: Source
    config_hash: Hash
    prompt_hash: Hash
    model: Text
    status: State
    started_at: Timestamp | None
    finished_at: Timestamp | None
    token_usage: Usage
    request_attempts: NonNegativeInt

    @model_validator(mode="after")
    def check_run(self):
        check_times(self.started_at, self.finished_at)
        if self.status == "complete" and not self.finished_at:
            raise ValueError("completed run requires a finishing time")
        return self


class Revalidation(Model):
    policy: Literal["graph-5-candidate-2"]
    reviewed_at: Timestamp
    rejected_ref: Text
    rejected_hash: Hash
    response_hash: Hash
    finish_reason: Literal["stop", "legacy_unrecorded"]
    candidate_rejections: PositiveInt


class Request(Record):
    record_type: Literal["Request"]
    request_id: ref("request")
    stage: Stage
    object_key: Text
    run_id: ref("run") | None
    decision_id: ref("decision") | None
    vote_no: Round
    input_hash: Hash
    config_hash: Hash
    status: State
    accepted_attempt_id: ref("attempt") | None
    revalidation: Revalidation | None = None

    @model_validator(mode="after")
    def check_binding(self):
        if (self.status == "complete") != bool(self.accepted_attempt_id):
            raise ValueError("only completed requests have an accepted attempt")
        if self.revalidation and (self.stage != "extraction" or self.status != "complete"):
            raise ValueError("offline revalidation requires a completed extraction request")
        if bool(self.run_id) != (self.stage == "extraction") or bool(self.run_id) == bool(self.decision_id):
            raise ValueError("bind extraction to a run and downstream votes to a decision")
        return self


class Attempt(Record):
    record_type: Literal["Attempt"]
    attempt_id: ref("attempt")
    request_id: ref("request")
    provider_request_id: Text | None
    started_at: Timestamp
    finished_at: Timestamp | None
    usage: Usage
    response_ref: Text | None
    error: Text | None
    cache_hit: bool

    @model_validator(mode="after")
    def check_attempt(self):
        check_times(self.started_at, self.finished_at)
        return self


class Vote(Model):
    request_id: ref("request")
    verdict: Text
    evidence_ids: list[ref("evidence")]
    reason: Text


class Decision(Record):
    record_type: Literal["Decision"]
    decision_id: ref("decision")
    stage: Stage
    scope_id: ref("scope")
    target_id: Text
    input_refs: list[Text]
    evidence_hash: Hash
    policy_version: Text
    request_ids: list[ref("request")]
    votes: list[Vote]
    verdict: Text | None
    reason: Text

    @model_validator(mode="after")
    def check_votes(self):
        requests = set(self.request_ids)
        votes = {v.request_id for v in self.votes}
        if self.stage == "extraction" or len(requests) > 3 or len(requests) != len(self.request_ids):
            raise ValueError("invalid decision requests")
        if len(votes) != len(self.votes) or not votes <= requests:
            raise ValueError("each vote must use a distinct listed request")
        if self.verdict and len(votes) != 3 and self.stage not in ("answer_generation", "answer_validation"):
            raise ValueError("missing votes must not yield a decision")
        return self
