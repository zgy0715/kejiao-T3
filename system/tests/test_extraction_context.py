"""Check complete-passage guidance and explicitly selected adjacent relation evidence."""

import json
from copy import deepcopy

import pytest

from kg_pipeline.contracts import stable_id
from kg_pipeline.graph import Lexicon, build, extraction_plan
from kg_pipeline.graph.cli import verify_graph
from kg_pipeline.graph.snapshot import content_digest
from kg_pipeline.graph.structured import prepare_structured_input
from kg_pipeline.graph.structured import seal
from kg_pipeline.llm.plan import diagnostic_trial_bundle
from test_graph6 import CONFIG, _reply, make_materials


CONTEXT = CONFIG.model_copy(update={"prompt_version": "graph-6.5"})


def test_context_plan_joins_only_explicit_adjacent_anchors_and_preserves_conditions(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path,
        "甲树\n以关键码为结点的树，满足如下条件：\n若左子树非空，则其关键码较小。\n若右子树非空，则其关键码较大。")
    frozen = prepare_structured_input(bundle, offsets, report, root)
    plan = extraction_plan(bundle, CONTEXT, offsets, structured=frozen)
    assert plan.config.prompt_version == "graph-6.5"
    task = next(task for task in plan.tasks if task.source == "ppt" and task.lane == "relations")
    content = json.loads(task.body["messages"][1]["content"])
    assert content["complete_passages"]
    assert all(unit["kind"] == "text" for unit in content["units"])
    raw = dict(items=[["M1", "甲树", "T1"], ["M2", "左子树", "T3"], ["M3", "右子树", "T4"]],
               relations=[["M1", "contains", "M2", "T2:T3", "若左子树非空", "positive", []],
                          ["M1", "contains", "M3", "T4", "若右子树非空", "positive", []]])
    checked = task.validate(raw)
    edge, = checked.relations
    assert edge.span_ref == "T2:T3" and edge.selected_units == ["T1", "T2", "T3"]
    assert edge.quote.startswith("甲树\n") and edge.condition == "若左子树非空"
    assert checked.candidate_rejections[-1]["reason"] == "discontinuous_evidence"
    raw["relations"] = [["M1", "contains", "M2", "T2:T3", "若右子树非空", "positive", []]]
    assert not task.validate(raw).relations


def test_context_relations_remain_independent_and_replayable(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path,
        "甲树\n以关键码为结点的树，满足如下条件：\n若左子树非空，则其关键码较小。\n若右子树非空，则其关键码较大。")
    frozen = prepare_structured_input(bundle, offsets, report, root)
    ppt_ids = {row["chunk_id"] for row in bundle if row["record_type"] == "Chunk" and row["source_kind"] == "ppt"}
    ordinary_subset = [row for row in bundle if row["record_type"] != "Chunk" or row["chunk_id"] in ppt_ids]
    selected_offsets = {cid: offsets[cid] for cid in ppt_ids}
    selected_frozen = seal({cid: frozen["chunks"][cid] for cid in ppt_ids})
    with pytest.raises(ValueError, match="planned sources"):
        extraction_plan(ordinary_subset, CONTEXT, selected_offsets, structured=selected_frozen)
    bundle = diagnostic_trial_bundle(bundle, ppt_ids)
    offsets, frozen = selected_offsets, selected_frozen
    diagnostic = extraction_plan(bundle, CONTEXT, offsets, structured=frozen)
    assert diagnostic.metadata["protocol"] == "diagnostic-trial-1" and len(diagnostic.tasks) == 6
    assert {task.source for task in diagnostic.tasks} == {"ppt"}
    rounds = {"relations": 0, "teaching": 0}

    def send(body, timeout):
        data = json.loads(body["messages"][1]["content"])
        if "units" not in data:
            return _reply(dict(verdict="support", reason="合成原文", evidence_ids=list(data["evidence"])))
        if "恰好七个值" in body["messages"][0]["content"]:
            if not data["objects"]:
                return _reply(dict(items=[], relations=[]))
            rounds["relations"] += 1
            span = "T2:T3" if rounds["relations"] <= 2 else "T3"
            return _reply(dict(items=[["M1", "甲树", "T1"], ["M2", "左子树", "T3"]],
                relations=[["M1", "contains", "M2", span, "若左子树非空", "positive", []]]))
        if not data["objects"]:
            return _reply(dict(items=[], relations=[], object_reviews=[]))
        rounds["teaching"] += 1
        return _reply(dict(items=[], relations=[], object_reviews=[]))

    lexicon = Lexicon(model="fixture", revision="1", tokenizer="whole", vectors={"甲树":[1.,0.], "左子树":[0.,1.]})
    output = tmp_path / "output"
    result = build(bundle, CONTEXT, lexicon, output, send, offsets=offsets, structured=frozen)
    graph = result["graphs"]["ppt"]
    assert graph["purpose"] == "trial" and set(result["graphs"]) == {"ppt"}
    assert rounds == {"relations": 3, "teaching": 3}
    assert graph["counts"] == dict(K=0, R=2, V=2, E=1, with_reference=1)
    edge, = [row for row in graph["records"] if row["record_type"] == "Relation"]
    assert len(edge["present_in_runs"]) == 2 and edge["conditions"] == ["若左子树非空"]
    assert verify_graph(graph)["policy_version"] == "source-2"
    assert build(bundle, CONTEXT, lexicon, output, offsets=offsets, structured=frozen)["graphs"] == result["graphs"]
    reviews = []

    def reassess(body, timeout):
        data = json.loads(body["messages"][1]["content"])
        assert "units" not in data and "对于结构定义" in body["messages"][0]["content"]
        reviews.append(data)
        return _reply(dict(verdict="support", reason="合成原文", evidence_ids=list(data["evidence"])))

    updated = build(bundle, CONTEXT, lexicon, output, reassess, offsets=offsets,
                    structured=frozen, relation_prompt="direction-4")
    assert len(reviews) == 3 and rounds == {"relations": 3, "teaching": 3}
    assert updated["graphs"]["ppt"]["counts"] == graph["counts"]
    assert verify_graph(updated["graphs"]["ppt"])["policy_version"] == "source-2"
    from kg_pipeline.research import analyze
    report = analyze(updated["graphs"]["ppt"])
    assert len(report["nodes"]) == 2 and len(report["edges"]) == 1 and report["comparison"] is None
    assert build(bundle, CONTEXT, lexicon, output, offsets=offsets, structured=frozen)["graphs"] == result["graphs"]
    forged = deepcopy(graph)
    forged["audit"]["edges"][0]["span_ref"] = "T1:T4"
    snap = forged["records"][-1]
    digest = content_digest(forged)
    snap.update(content_hash=digest, snapshot_id=stable_id("snapshot", "ds", ["ppt", digest]))
    with pytest.raises(ValueError, match="span"):
        verify_graph(forged)


def test_continuation_offers_complete_adjacent_teaching_text_without_crossing_topic(tmp_path):
    lesson = "入表法将记录添加到目标表。指定表的名称。填写属性名称。按顺序填写相应的值。接下来讲删除法。"
    root, bundle, offsets, report = make_materials(tmp_path, sub_text=lesson)
    frozen = prepare_structured_input(bundle, offsets, report, root)
    cid = next(row["chunk_id"] for row in bundle if row["record_type"] == "Chunk" and row["source_kind"] == "sub")
    entry = frozen["chunks"][cid]
    entry["units"]["D1"] = dict(kind="complete_range", start=0, end=entry["units"]["T2"]["end"])
    frozen = seal(frozen["chunks"])
    cfg = CONFIG.model_copy(update={"prompt_version":"graph-6.6"})
    task = next(t for t in extraction_plan(bundle,cfg,offsets,structured=frozen).tasks
                if t.source=="sub" and t.lane=="teaching")
    data = json.loads(task.body["messages"][1]["content"])
    option, = data["extended_passages"]
    assert option["evidence"] == ["D1", "T3", "T4"]
    assert option["text"] == lesson[:lesson.index("接下来")]
    raw = dict(items=[dict(id="M1", name="入表法", role="explained", name_evidence=["T1"],
                           primary_explanation=option["evidence"], details=[], missing=[])],
               relations=[], object_reviews=[])
    checked = task.validate(raw)
    assert checked.items[0].role == "explained" and checked.items[0].quote == option["text"]
