import pytest

from kg_pipeline.contracts import validate_bundle


def test_learning_card_and_answer_cannot_borrow_another_snapshot(samples):
    scope = samples["Scope"] | {"purpose": "learning"}
    ppt = samples["Snapshot"]
    merged = ppt | {"snapshot_type": "merged", "source_kind": None, "run_ids": [],
                    "snapshot_id": "snapshot:ds:merged", "input_snapshot_ids": [ppt["snapshot_id"]]}
    runs = [samples["Run"] | {"replicate_no": i, "run_id": f"run:ds:{i}"} for i in (1, 2, 3)]
    release = samples["Release"] | {"purpose": "learning"}
    core = [scope, *runs, ppt, merged, samples["Concept"], samples["Asset"], samples["Chunk"],
            samples["Evidence"], release]
    fact, card, answer = (samples[k] for k in ("FactBlock", "LearningCard", "Answer"))
    validate_bundle([*core, fact, card, answer])
    for bad in (fact | {"status": "failed"}, fact | {"text": "wrong quotation"},
                fact | {"concept_id": "concept:ds:other"}, fact | {"source_snapshot_id": "snapshot:ds:other"}):
        with pytest.raises(ValueError):
            validate_bundle([*core, bad, card])
    for bad in (answer | {"snapshot_id": "snapshot:ds:other"}, answer | {"evidence_ids": ["evidence:ds:other"]}):
        with pytest.raises(ValueError):
            validate_bundle([*core, bad])
    with pytest.raises(ValueError):
        validate_bundle([*core, card])
    with pytest.raises(ValueError):
        validate_bundle([*core, samples["Review"]])
