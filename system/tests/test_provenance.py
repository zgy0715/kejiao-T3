import pytest

from kg_pipeline.contracts import validate_record


def test_merged_assertions_preserve_distinct_source_evidence(samples):
    ppt = samples["Snapshot"]
    source = {"source_snapshot_id": ppt["snapshot_id"], "source_record_id": "relation:ds:1",
              "present_in_runs": ppt["run_ids"][:2], "evidence_ids": ["evidence:ds:1"]}
    other = {"source_snapshot_id": "snapshot:ds:sub", "source_record_id": "relation:ds:2",
             "present_in_runs": ["run:ds:4", "run:ds:5"], "evidence_ids": ["evidence:ds:2"]}
    merged = ppt | {"snapshot_type": "merged", "source_kind": None, "run_ids": [],
                    "input_snapshot_ids": [ppt["snapshot_id"], "snapshot:ds:sub"],
                    "snapshot_id": "snapshot:ds:merged",
                    "provenance": [{"object_id": "relation:ds:merged", "sources": [source, other]}]}
    assert len(validate_record(merged).provenance[0].sources) == 2
    for bad in (source, other | {"source_snapshot_id": "snapshot:ds:outside"},
                other | {"evidence_ids": []}, other | {"present_in_runs": ["run:ds:4"] * 2}):
        with pytest.raises(ValueError):
            validate_record(merged | {"provenance": [{"object_id": "relation:ds:merged",
                                                      "sources": [source, bad]}]})
