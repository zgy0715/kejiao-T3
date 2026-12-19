import pytest

from kg_pipeline.contracts import validate_bundle, validate_record


def test_comparison_needs_compatible_complete_source_snapshots(samples):
    scope = samples["Scope"] | {"coverage": {"ppt": "complete", "sub": "complete"},
                                "segment_ids": ["segment:ds:1"]}
    runs = [samples["Run"] | {"source_kind": source, "run_id": f"run:ds:{source}{i}",
                              "replicate_no": i} for source in ("ppt", "sub") for i in (1, 2, 3)]
    ppt = samples["Snapshot"] | {"run_ids": [r["run_id"] for r in runs[:3]]}
    sub = ppt | {"source_kind": "sub", "snapshot_id": "snapshot:ds:sub",
                 "run_ids": [r["run_id"] for r in runs[3:]]}
    records = [samples["Comparison"], *runs, ppt]
    validate_bundle([scope, *records, sub])
    for change in ({"stage": "stable"}, {"status": "incomplete"}, {"mapping_version": "mapping:ds:2"},
                   {"policy_version": "v2"}, {"source_kind": "ppt"}, {"run_ids": ppt["run_ids"]},
                   {"scope_id": "scope:ds:other"}, {"dataset_version": "v2"}, {"model": "other"},
                   {"chapter_ids": ["chapter:ds:other"]}, {"run_ids": sub["run_ids"][:2]}):
        with pytest.raises(ValueError):
            validate_bundle([scope, *records, sub | change])
    for invalid in ([samples["Scope"], *records, sub], [scope, *records],
                    [scope, *records, sub, sub], [scope, *records, sub, samples["Release"] | {
                        "purpose": "experiment", "comparison_ids": ["comparison:ds:1"],
                        "comparison_unavailable_reason": None,
                        "snapshot_ids": [ppt["snapshot_id"], sub["snapshot_id"]]}]):
        with pytest.raises(ValueError):
            validate_bundle(invalid)
    with pytest.raises(ValueError):
        validate_record(ppt | {"snapshot_type": "merged"})
