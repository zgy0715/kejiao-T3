import json

import pytest

from kg_pipeline.contracts import stable_id
from kg_pipeline.llm import Config, execute
from kg_pipeline.portal.course_bridge_review import review_and_teach, reviewed_direction, review_plans, resolve_review


@pytest.mark.parametrize("reverse_verdict", ["contradict", "support"])
def test_direction_review_keeps_sources_separate_and_requires_rejection_of_reverse(tmp_path, reverse_verdict):
    def ident(kind, label):
        return stable_id(kind, "ds", label)

    parent, child = ident("concept", "parent"), ident("concept", "child")
    good, reverse = ident("relation", "good"), ident("relation", "reverse")
    ppt, sub = ident("snapshot", "ppt"), ident("snapshot", "sub")
    ep, es = ident("evidence", "ppt"), ident("evidence", "sub")
    cp, cs = ident("chunk", "ppt"), ident("chunk", "sub")
    text = "乙树是甲树的一种。"
    def source(kind, snapshot, evidence):
        return dict(source=kind, source_snapshot_id=snapshot, present_in_runs=[ident("run", "1"), ident("run", "2")],
                    groups=[dict(condition="", evidence_ids=[evidence])])
    bundle = dict(release=dict(release_id=ident("release", "r"), scope_id=ident("scope", "s"), course_id="ds", purpose="learning"),
                  nodes=[dict(id=parent, names={"ppt": ["甲树"], "sub": ["甲树"]}),
                         dict(id=child, names={"ppt": ["乙树"], "sub": ["乙树"]})],
                  report=dict(edges=[dict(id=good, key=[parent,"contains",child], conflicts=["opposite_direction"], sources=[source("ppt",ppt,ep)]),
                                     dict(id=reverse, key=[child,"contains",parent], conflicts=["opposite_direction"], sources=[source("sub",sub,es)])]),
                  records=[dict(record_type="Snapshot", snapshot_id=ppt, source_kind="ppt"),
                           dict(record_type="Snapshot", snapshot_id=sub, source_kind="sub"),
                           dict(record_type="Chunk", chunk_id=cp, source_kind="ppt"),
                           dict(record_type="Chunk", chunk_id=cs, source_kind="sub"),
                           dict(record_type="Evidence", evidence_id=ep, chunk_id=cp, valid=True, quote=text),
                           dict(record_type="Evidence", evidence_id=es, chunk_id=cs, valid=True, quote=text)])
    config = Config(account="review", experiment="direction", provider="synthetic", model="fixture", prompt_version="graph-6.10",
                    budget_cny="5", input_token_cap=20000, input_cny_per_million="1", output_cny_per_million="1")
    root = tmp_path / "runs"
    plans, groups = review_plans(bundle, good, config)
    assert {p.metadata["source_kind"] for p in plans} == {"ppt", "sub"}
    assert all(len(p.tasks) == 3 for p in plans)
    calls = []
    def send(body, timeout):
        payload = json.loads(body["messages"][1]["content"])
        calls.append(payload)
        assert len(payload["evidence"]) == 1
        if "first" in payload["target"]:
            parent_first = payload["target"]["first"] == ["甲树"]
            if reverse_verdict == "support" and len(calls) > 3:
                parent_first = not parent_first
            output = dict(direction="first_to_second" if parent_first else "second_to_first",
                          evidence_ids=list(payload["evidence"]), reason="fixture")
        elif "claim" in payload["target"]:
            output = dict(verdict="support", evidence_ids=list(payload["evidence"]), reason="fixture")
        else:
            output = dict(facts=[dict(section="relation", text=text, evidence=[dict(id="E1",highlight=text)], conditions=[])])
        return dict(usage=dict(prompt_tokens=50, completion_tokens=10), choices=[dict(finish_reason="stop", message=dict(content=json.dumps(
            output)))])
    execute(plans[0], root, send)
    with pytest.raises(ValueError):
        resolve_review(bundle, good, config, root)
    execute(plans[1], root, send)
    if reverse_verdict == "support":
        with pytest.raises(ValueError, match="opposite direction remains unresolved"):
            resolve_review(bundle, good, config, root)
        return
    approved, selected = resolve_review(bundle, good, config, root)
    assert approved == {("ppt", "", ep)}
    target, = selected.values()
    assert target["owner_id"] == good and target["evidence"] == {ep: text}
    assert len(calls) == 6 and bundle["report"]["edges"][0]["conflicts"] == ["opposite_direction"]
    teaching_config = config.model_copy(update={"experiment": "direction-teaching"})
    result = review_and_teach(tmp_path, bundle, good, config, teaching_config, send)
    assert result == reviewed_direction(tmp_path, bundle, good)
    assert result[0] == approved and len(result[1]) == 1 and len(calls) == 10
    fact = result[1][0]
    assert fact["source"] == "ppt" and fact["citations"] == [dict(evidence_id=ep,highlight=text)]
