"""Exercise graph-6.4 through the normal planning and source replay interfaces."""

import json
from copy import deepcopy

import pytest

from kg_pipeline.contracts import stable_id
from kg_pipeline.graph import Lexicon, build, extraction_plan
from kg_pipeline.graph.cli import verify_graph
from kg_pipeline.graph.snapshot import content_digest
from kg_pipeline.graph.structured import prepare_structured_input
from test_graph6 import CONFIG, _reply, make_materials


QUALITY = CONFIG.model_copy(update={"prompt_version": "graph-6.4"})


def test_compact_relations_require_a_single_anchor_and_explicit_contiguous_span(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path,
        "层级法是一种查找方法。\n它用于记录表，要求输入有序。\n另一个主题。")
    frozen = prepare_structured_input(bundle, offsets, report, root)
    plan = extraction_plan(bundle, QUALITY, offsets, structured=frozen)
    tasks = [task for task in plan.tasks if task.source == "ppt" and task.lane == "relations"]
    assert plan.config.prompt_version == "graph-6.4" and len(tasks) == 3
    assert len({task.input_hash for task in tasks}) == 1
    body = json.loads(tasks[0].body["messages"][1]["content"])
    assert "T1:T2" in body["relation_windows"]
    raw = dict(items=[["M1", "层级法", "T1"], ["M2", "记录表", "T2"]],
               relations=[["M1", "applied_in", "M2", "T1:T2", "输入有序", "positive", []]])
    checked = tasks[0].validate(raw)
    edge, = checked.relations
    assert edge.span_ref == "T1:T2" and edge.selected_units == ["T1", "T2"]
    assert edge.quote == "层级法是一种查找方法。\n它用于记录表，要求输入有序。\n"
    assert edge.condition_status == "explicit" and edge.condition == "输入有序"
    raw["relations"][0][3] = "T2"
    rejected = tasks[0].validate(raw)
    assert not rejected.relations
    assert rejected.candidate_rejections[-1]["reason"] == "missing_relation_endpoint_context"
    raw["relations"][0][3] = "T1:T99"
    assert not tasks[0].validate(raw).relations
    raw["relations"][0][3] = "T1:T2"
    raw["relations"][0][5] = "negative"
    assert not tasks[0].validate(raw).relations
    raw["relations"][0].append("extra")
    with pytest.raises(ValueError):
        tasks[0].validate(raw)


def test_quality_build_preserves_strict_rounds_and_replay(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path,
        "层级法\n层级法是逐步比较记录表元素的方法，命中结束。\n它用于记录表。")
    frozen = prepare_structured_input(bundle, offsets, report, root)
    rounds = {"teaching": 0, "relations": 0}

    def send(body, timeout):
        data = json.loads(body["messages"][1]["content"])
        if "units" not in data:
            return _reply(dict(verdict="support", reason="合成原文支持", evidence_ids=list(data["evidence"])))
        if "恰好七个值" in body["messages"][0]["content"]:
            if not data["objects"]:
                return _reply(dict(items=[], relations=[]))
            rounds["relations"] += 1
            return _reply(dict(items=[["M1", "层级法", "T2"], ["M2", "记录表", "T2"]],
                relations=[["M1", "applied_in", "M2", "T2:T3", "", "positive", []]]
                if rounds["relations"] <= 2 else []))
        if not data["objects"]:
            return _reply(dict(items=[], relations=[], object_reviews=[]))
        rounds["teaching"] += 1
        return _reply(dict(items=[dict(id="M1", name="层级法", role="explained",
            name_evidence=["T2"] if rounds["teaching"] <= 2 else ["T1"],
            primary_explanation=["T2"], details=[], missing=[])], relations=[], object_reviews=[]))

    lexicon = Lexicon(model="fixture", revision="1", tokenizer="whole",
                      vectors={"层级法": [1., 0.], "记录表": [0., 1.]})
    output = tmp_path / "output"
    result = build(bundle, QUALITY, lexicon, output, send, offsets=offsets, structured=frozen)
    graph = result["graphs"]["ppt"]
    assert rounds == {"teaching": 3, "relations": 3}
    assert graph["counts"] == dict(K=1, R=1, V=2, E=1, with_reference=1)
    assert verify_graph(graph)["policy_version"] == "source-2"
    assert all(row["span_ref"] == "T2:T3" for row in graph["audit"]["edges"])
    assert build(bundle, QUALITY, lexicon, output, offsets=offsets, structured=frozen)["graphs"] == result["graphs"]
    forged = deepcopy(graph)
    forged["audit"]["edges"][0]["span_ref"] = "T2"
    snap = forged["records"][-1]
    digest = content_digest(forged)
    snap.update(content_hash=digest, snapshot_id=stable_id("snapshot", "ds", ["ppt", digest]))
    with pytest.raises(ValueError, match="span"):
        verify_graph(forged)
