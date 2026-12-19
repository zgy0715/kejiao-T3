import json
from pathlib import Path

from jsonschema import Draft202012Validator
import pytest

from kg_pipeline.contracts import record_schema, validate_record

ROOT = Path(__file__).parents[1]
EXAMPLES = ROOT / "schemas" / "examples"
EXPECTED = set("""Asset Scope LectureMap Chunk Evidence Mention Concept Mapping SourceConcept
                  Relation Run Request Attempt Decision Snapshot Comparison Release Review
                  FactBlock LearningCard Demonstration Answer""".split())


def test_each_record_has_a_publishable_schema_and_worked_examples():
    schema = record_schema()
    Draft202012Validator.check_schema(schema)
    assert json.loads((ROOT / "schemas/records.schema.json").read_text("utf-8")) == schema
    validator = Draft202012Validator(schema)
    valid = json.loads((EXAMPLES / "valid.json").read_text("utf-8"))
    invalid = json.loads((EXAMPLES / "invalid.json").read_text("utf-8"))
    assert set(valid) == set(invalid) == EXPECTED == set(schema["discriminator"]["mapping"])
    for name, data in valid.items():
        assert data["record_type"] == name
        validator.validate(data)
        assert validate_record(data).record_type == name
        assert not validator.is_valid(invalid[name]), name
        with pytest.raises(ValueError):
            validate_record(invalid[name])
