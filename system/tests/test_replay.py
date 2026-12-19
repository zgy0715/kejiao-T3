import pytest

from kg_pipeline.preparation.segments import make_chunks, trace
from kg_pipeline.preparation.pipeline import verify_positions


def test_round_trip_checks_against_registered_original_not_only_cached_copy():
    row = {"entry_id": "23", "start_ms": 1, "end_ms": 12, "text": "插入甲乙丙。"}
    rules = [dict(term="修正", aliases=[], variant="甲乙丙", context=["插入"], block=[], reason="demo")]
    pairs, edits = make_chunks([row], "ds", "asset:ds:demo", "sub", "v1", [], rules)
    chunk, mapping = pairs[0]
    assert trace(chunk, mapping, 2, 3)["quote"] == "甲乙丙"
    assert edits[0]["start"] == 2 and edits[0]["end"] == 5
    verify_positions([row], pairs)
    for change in ({"text": "插入甲乙丁。"}, {"entry_id": "24"}, {"end_ms": 13}):
        with pytest.raises(ValueError):
            verify_positions([row | change], pairs)
    with pytest.raises(ValueError):
        verify_positions([row], [(chunk | {"text": "X" + chunk["text"][1:]}, mapping)])
