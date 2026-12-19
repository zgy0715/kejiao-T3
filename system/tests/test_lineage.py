import json
from pathlib import Path

import pytest

from kg_pipeline.contracts import validate_bundle, validate_record, judgment_ids


def test_independent_judgment_keys_bind_object_evidence_order_and_config(samples):
    context = dict(experiment_id="experiment:ds:x", group_no=1, course_id="ds", scope_id="scope:ds:1",
                   stage="relation", object_key="relation:ds:1", input_hash="a"*64,
                   evidence_ids=["evidence:ds:1", "evidence:ds:2"], policy_version="1",
                   prompt_hash="b"*64, config_hash="c"*64, model="test", provider="test",
                   model_revision="1")
    decision, requests = judgment_ids(**context)
    assert judgment_ids(**dict(reversed(context.items()))) == (decision, requests)
    assert len(set(requests)) == 3
    for change in ({"object_key": "relation:ds:2"}, {"config_hash": "e"*64},
                   {"evidence_ids": context["evidence_ids"][::-1]}, {"group_no": 2}):
        other, votes = judgment_ids(**(context | change))
        assert decision != other and not set(requests).intersection(votes)


def test_cross_entry_subtitle_fixture_can_be_replayed():
    fixture = Path(__file__).parents[1] / "schemas/examples/subtitles.json"
    asset, chunk, quote = json.loads(fixture.read_text("utf-8"))
    validate_bundle([asset, chunk, quote])
    for value in (1.25, -1, 1500):
        with pytest.raises(ValueError):
            validate_record(chunk | {"source_spans": [chunk["source_spans"][0] | {"start_ms": value}]})
    quote["time_refs"][0]["end_ms"] += 1
    quote["original_spans"][0]["end_ms"] += 1
    with pytest.raises(ValueError):
        validate_bundle([asset, chunk, quote])
