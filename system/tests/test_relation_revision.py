from copy import deepcopy

import pytest

from kg_pipeline.graph.relation_revision import prepare, qualify
from kg_pipeline.llm.plan import digest


def test_revision_requires_independent_extraction_and_condition_confirmation():
    key = ("head", "contains", "tail")
    rows = [dict(run_id=f"r{i}", chunk_id="page", condition=condition, evidence_id=f"e{i}", object_refs=[])
            for i, condition in enumerate(("定义甲的性质", "", "定义乙的性质"), 1)]
    evidence = {r["evidence_id"]: {"quote": r["condition"] + "原文"} for r in rows}
    names = {"head": ["上位类"], "tail": ["下位类"]}
    spec = dict(key=list(key), chunks=["page"], condition="")
    candidates, objects = prepare("ds", "ppt", {key: rows}, [spec], names, evidence, {})
    assert len(objects) == 2
    def vote(target, value):
        obj = objects[target]
        refs = list(obj["evidence"])
        return dict(stage="fact", target_id=target, policy_version="teaching-fact-1", evidence_hash=digest(obj),
                    input_refs=refs, votes=[dict(verdict=value,evidence_ids=refs) for _ in range(3)],
                    verdict="support" if value=="support" else "conflict")
    decisions = {k: vote(k,"support") for k in objects}
    groups = qualify(candidates, objects, decisions)
    (_, (_, condition, qualified)), = groups.items()
    assert condition == "" and len({r["run_id"] for r in qualified}) == 3
    assert rows[0]["condition"] == "定义甲的性质"
    rejected = {k: vote(k,"contradict") for k in objects}
    assert qualify(candidates, objects, rejected) == {}
    forged = deepcopy(decisions)
    next(iter(forged.values()))["votes"].pop()
    with pytest.raises(ValueError):
        qualify(candidates, objects, forged)
    with pytest.raises(ValueError):
        prepare("ds", "ppt", {key: rows[:1]}, [spec], names, evidence, {})
