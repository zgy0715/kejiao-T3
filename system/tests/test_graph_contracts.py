import pytest

from kg_pipeline.contracts import validate_bundle, validate_record


def test_source_edge_needs_same_source_evidence_and_two_distinct_endpoints(samples):
    a = samples["Concept"]
    b = a | {"concept_id": "concept:ds:b", "canonical_name": "乙"}
    edge = samples["Relation"]
    runs = [samples["Run"] | {"replicate_no": i, "run_id": f"run:ds:{i}"} for i in [1, 2]]
    records = [a, samples["Asset"], samples["Chunk"], samples["Evidence"], *runs]
    validate_bundle([*records, b, edge])
    with pytest.raises(ValueError):
        validate_bundle([*records, edge])
    for change in ({"source_kind": "sub"}, {"head_id": b["concept_id"]},
                   {"present_in_runs": ["run:ds:1"] * 2}, {"evidence_ids": ["evidence:ds:other"]}):
        with pytest.raises(ValueError):
            validate_bundle([*records, b, edge | change])
    for name, change in (
        ("SourceConcept", {"explained_runs": ["run:ds:1"]}),
        ("SourceConcept", {"role": "reference", "endpoint_runs": []}),
        ("SourceConcept", {"explained_runs": ["run:ds:1"] * 2}),
        ("Mapping", {"redirects": {"concept:ds:a": "concept:ds:b", "concept:ds:b": "concept:ds:a"}}),
        ("Answer", {"validation_status": "fallback", "fallback_reason": "unsupported"}),
        ("Answer", {"evidence_ids": []}),
        ("FactBlock", {"evidence_ids": []}),
        ("LearningCard", {"blocks": []}),
        ("Review", {"verdict": "ppt_support_found"}),
        ("Review", {"status": "failed"}),
        ("Release", {"comparison_unavailable_reason": None}),
        ("Scope", {"page_ranges": []}),
        ("LectureMap", {"segments": [{"asset_id": "asset:ds:deck", "segment_id": "segment:ds:a",
                                      "chapter_ids": [], "start_ms": 10, "end_ms": 1}]}),
    ):
        with pytest.raises(ValueError):
            validate_record(samples[name] | change)
