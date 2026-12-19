import pytest

from kg_pipeline.contracts import validate_record, validate_bundle


def test_grounding_uses_original_unicode_offsets_and_same_source(samples):
    asset, chunk, proof = (samples[name] for name in ("Asset", "Chunk", "Evidence"))
    chunk.update(text="清洗后", source_spans=[
        {"page_no": 1, "start": 9, "end": 13, "original_text": "甲🧩乙丙"}])
    span = {"page_no": 1, "start": 10, "end": 12}
    proof.update(original_spans=[span], quote="🧩乙")
    validate_bundle([proof, chunk, asset])
    for change in ({"quote": "甲乙"}, {"page_refs": [2]}, {"original_spans": [span | {"end": 14}]},
                   {"original_spans": [span | {"start": 12}]}, {"quote": " "},
                   {"locator_method": "fuzzy", "score": 0.69}, {"asset_id": "asset:ds:other"}):
        with pytest.raises(ValueError):
            validate_bundle([proof | change, chunk, asset])
    with pytest.raises(ValueError):
        validate_bundle([proof, chunk, asset | {"asset_kind": "sub"}])
    validate_record(proof | {"valid": False, "invalid_reason": "not_found", "quote": ""})
    with pytest.raises(ValueError):
        validate_record(proof | {"locator_method": "page_scope"})
