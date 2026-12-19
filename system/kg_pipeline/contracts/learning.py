"""Student-facing facts stay separate from demonstrations and generated answers."""

from typing import Literal

from pydantic import Field, JsonValue, model_validator

from .base import Record, Text, ref


class LearningCard(Record):
    record_type: Literal["LearningCard"]
    snapshot_id: ref("snapshot")
    concept_id: ref("concept")
    kind: Text
    summary_block_id: ref("block")
    blocks: list[ref("block")]
    ranking_inputs: dict[ref("relation"), float]
    missing_fields: list[Text]

    @model_validator(mode="after")
    def check_summary(self):
        if self.summary_block_id not in self.blocks:
            raise ValueError("summary must reference a block on this card")
        return self


class FactBlock(Record):
    record_type: Literal["FactBlock"]
    block_id: ref("block")
    concept_id: ref("concept")
    source_snapshot_id: ref("snapshot")
    kind: Literal["quote", "fact", "demo"]
    text: Text
    conditions: list[Text]
    evidence_ids: list[ref("evidence")]
    decision_ids: list[ref("decision")]
    demo_id: ref("demo") | None
    status: Literal["pending", "verified", "rejected", "failed"]

    @model_validator(mode="after")
    def check_fact(self):
        if (self.kind == "demo") != bool(self.demo_id):
            raise ValueError("only demonstration blocks reference a demo")
        if self.status == "verified":
            if self.kind != "demo" and not self.evidence_ids:
                raise ValueError("verified course content requires evidence")
            if self.kind == "fact" and not self.decision_ids:
                raise ValueError("rewrites require verification records")
        return self


class Demonstration(Record):
    record_type: Literal["Demonstration"]
    demo_id: ref("demo")
    rule_evidence_ids: list[ref("evidence")]
    input: JsonValue
    steps: list[JsonValue]
    expected: JsonValue
    verifier_version: Text
    status: Literal["pending", "verified", "failed"]


class Answer(Record):
    record_type: Literal["Answer"]
    question_id: ref("question")
    release_id: ref("release")
    snapshot_id: ref("snapshot")
    concept_context: list[ref("concept")]
    validation_status: Literal["verified", "partial", "fallback"]
    fallback_reason: Text | None
    answer_text: str
    evidence_ids: list[ref("evidence")]
    config_version: Text = Field(alias="model_config")

    @model_validator(mode="after")
    def check_fallback(self):
        if self.validation_status == "fallback":
            if self.answer_text or not self.fallback_reason:
                raise ValueError("fallback must clear generated text and explain why")
        elif not self.answer_text.strip() or not self.evidence_ids or self.fallback_reason:
            raise ValueError("answer requires text and evidence")
        return self
