import pytest

from kg_pipeline.contracts import stable_id, relation_key, count_votes


def test_canonical_keys_keep_run_group_source_and_direction_isolated(samples):
    a, b = "concept:ds:a", "concept:ds:b"
    assert stable_id("concept", "ds", {"k": 1, "x": 2}) == stable_id("concept", "ds", {"x": 2, "k": 1})
    assert stable_id("concept", "db", "a") != stable_id("concept", "ds", "a")
    assert relation_key(a, "contrasts", b) == relation_key(b, "contrasts", a)
    assert relation_key(a, "contains", b) != relation_key(b, "contains", a)
    for bad in ((a, "contains", a), (a, "like", b), (a, "applied_in", "concept:db:b")):
        with pytest.raises(ValueError):
            relation_key(*bad)
    runs = [samples["Run"] | {"run_id": f"run:ds:{n}", "replicate_no": n} for n in (1, 2, 3)]
    assert count_votes(runs, ["run:ds:1"] * 2) == 1
    assert count_votes(runs, ["run:ds:1"] * 2 + ["run:ds:2"] + ["run:ds:3"] * 2) == 3
    for change in ({"group_no": 2}, {"status": "incomplete"}, {"source_kind": "sub"},
                   {"replicate_no": 1}, {"scope_id": "scope:ds:other"}, {"model": "changed"}):
        with pytest.raises(ValueError):
            count_votes([*runs[:2], runs[2] | change], ["run:ds:1", "run:ds:3"])
    with pytest.raises(ValueError):
        count_votes(runs[:2], ["run:ds:1"])
    with pytest.raises(ValueError):
        count_votes(runs, ["run:ds:4"])
