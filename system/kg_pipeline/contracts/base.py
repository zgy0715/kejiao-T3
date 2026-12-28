"""Shared constraints. All persisted records explicitly identify their schema."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, ValidationInfo

SLUG = r"[a-z][a-z0-9_-]*"
Text = Annotated[str, Field(pattern=r"\S")]
Hash = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]
Source = Literal["ppt", "sub"]
Purpose = Literal["trial", "learning", "experiment"]
CoverageState = Literal["complete", "partial", "unknown", "failed"]
Round = Annotated[int, Field(ge=1, le=3)]
State = Literal["pending", "running", "complete", "failed", "incomplete", "cancelled"]
Stage = Literal["extraction", "synonym", "explanation", "relation", "fact", "x01",
                "card_generation", "answer_generation", "answer_validation"]


def timestamp(value: str) -> str:
    if datetime.fromisoformat(value).tzinfo is None:
        raise ValueError("timestamp must include its UTC offset")
    return value


Timestamp = Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)$",
                                 json_schema_extra={"format": "date-time"}), AfterValidator(timestamp)]


def ref(prefix: str):
    def same_course(value: str, info: ValidationInfo) -> str:
        if info.context and value.split(":")[1] != info.context["course_id"]:
            raise ValueError("reference belongs to another course")
        return value

    return Annotated[str, Field(pattern=rf"^{prefix}:{SLUG}:[a-zA-Z0-9._-]+$"),
                     AfterValidator(same_course)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Record(Model):
    schema_version: Literal["1.0"]
    course_id: Annotated[str, Field(pattern=f"^{SLUG}$")]


class Coverage(Model):
    ppt: CoverageState
    sub: CoverageState
