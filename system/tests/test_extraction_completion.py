"""Verify the public graph-6.3 planning, source construction and replay interfaces."""

import json
from copy import deepcopy

import pytest

from kg_pipeline.contracts import stable_id
from kg_pipeline.graph import Lexicon, build, extraction_plan
from kg_pipeline.graph.cli import verify_graph
from kg_pipeline.graph.snapshot import content_digest
from kg_pipeline.graph.structured import prepare_structured_input
from kg_pipeline.llm.engine import ProviderError
from test_graph6 import CONFIG, make_materials, _reply
from test_independent_evidence import response


COMPLETION = CONFIG.model_copy(update={"prompt_version": "graph-6.3"})


def test_compact_teaching_singleton_anchor_recovery_preserves_literal_validation(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path, "层级法是逐步比较记录表元素的方法。\n另一个对象。")
    frozen = prepare_structured_input(bundle, offsets, report, root)
    config = CONFIG.model_copy(update={"prompt_version": "graph-6.10"})
    task = next(t for t in extraction_plan(bundle, config, offsets, structured=frozen).tasks
                if t.source == "ppt" and t.lane == "teaching")
    payload = response(["T1"])
    payload["relations"] = []
    payload["items"] = [payload["items"][0]]
    canonical = task.validate(payload)
    payload["items"][0]["name_evidence"] = "T1"
    original = deepcopy(payload)
    assert task.validate(payload).model_dump() == canonical.model_dump()
    assert payload == original
    for invalid in ("T999", "T2", "T1:T2", "O1"):
        payload["items"][0]["name_evidence"] = invalid
        with pytest.raises(ProviderError, match="no_grounded_items"):
            task.validate(payload)
    payload["items"][0]["name_evidence"] = "T1"
    payload["items"].append(response(["T1"])["items"][1])
    assert [item.name for item in task.validate(payload).items] == ["记录表"]


def test_each_chunk_has_two_independent_three_round_requests(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path)
    frozen = prepare_structured_input(bundle, offsets, report, root)
    plan = extraction_plan(bundle, COMPLETION, offsets, structured=frozen)
    ppt = [task for task in plan.tasks if task.source == "ppt"]
    assert len(ppt) == 6
    assert len({task.request_id for task in ppt}) == 6
    assert len({task.run_id for task in ppt}) == 3
    assert {task.lane for task in ppt} == {"teaching", "relations"}
    for lane in ("teaching", "relations"):
        tasks = [task for task in ppt if task.lane == lane]
        assert {task.number for task in tasks} == {1, 2, 3}
        assert len({task.input_hash for task in tasks}) == 1
    assert len({task.body["messages"][0]["content"] for task in ppt}) == 2
    assert len({task.body["messages"][1]["content"] for task in ppt}) == 1
    assert json.loads(ppt[0].body["messages"][1]["content"])["objects"]
    assert plan.metadata["extraction_inputs"][ppt[0].chunk_id] == {
        task.lane: task.input_hash for task in ppt}


def test_object_reviews_and_relationships_have_independent_qualification(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path,
        "层级法是逐步比较记录表元素的方法，命中结束。")
    frozen = prepare_structured_input(bundle, offsets, report, root)
    plan = extraction_plan(bundle, COMPLETION, offsets, structured=frozen)
    teaching, relations = [next(t for t in plan.tasks if t.source == "ppt" and t.lane == lane)
                           for lane in ("teaching", "relations")]
    payload = response(["T1"])
    payload["items"][0]["details"] = [dict(kind="formula", evidence=["O1"])]
    payload["object_reviews"] = [dict(object="O1", status="selected", item="M1",
        evidence=["T1"], reason="公式附在方法原文中")]
    checked = teaching.validate(payload)
    assert not checked.relations
    assert checked.items[0].role == "explained"
    assert checked.object_reviews[0]["status"] == "selected"
    assert checked.object_reviews[0]["literal"]["quote"].startswith("层级法")
    assert checked.items[0].typed_details[0]["status"] == "pending_review"
    assert any(r["reason"] == "wrong_extraction_lane" for r in checked.candidate_rejections)

    payload.pop("object_reviews")
    for item in payload["items"]:
        item.update(role="reference", primary_explanation=[], details=[], missing=[])
    payload["relations"][0].update(condition_status="unspecified", polarity="positive")
    checked = relations.validate(payload)
    assert all(item.role == "reference" for item in checked.items)
    assert checked.relations[0].condition_status == "unspecified"
    payload["relations"][0]["polarity"] = "negative"
    checked = relations.validate(payload)
    assert not checked.relations
    assert any(r["reason"] == "nonpositive_relation" for r in checked.candidate_rejections)
    payload["relations"][0].update(polarity="positive", condition_status="explicit")
    checked = relations.validate(payload)
    assert not checked.relations
    assert any(r["reason"] == "condition_status_mismatch" for r in checked.candidate_rejections)


def test_table_cells_and_computation_retain_original_positions(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path,
        "层级法是逐步比较记录表元素的方法，命中结束。",
        table=[["输入", "结果"], ["2", "5"], ["3", ""]])
    frozen = prepare_structured_input(bundle, offsets, report, root)
    task = next(t for t in extraction_plan(bundle, COMPLETION, offsets, structured=frozen).tasks
                if t.source == "ppt" and t.lane == "teaching")
    data = json.loads(task.body["messages"][1]["content"])
    table = next(obj for obj in data["objects"] if obj["kind"] == "table")
    assert table["representation"]["rows"][1]["cells"][0] == {
        "column": 1, "text": "2", "grid_span": 1, "row_span": 1, "merged": False}
    ref = table["id"]
    raw = response(["T1"])
    raw["relations"] = []
    raw["object_reviews"] = [dict(object=ref, item="M1", status="selected", reason="合成例表",
        evidence=["T1"], cells=[dict(row=2, column=1)], calculation=dict(operation="sum",
            inputs=[dict(row=2, column=1), dict(row=3, column=1)], result=dict(row=2, column=2)))]
    selected, = task.validate(raw).object_reviews
    assert selected["cells"][0]["text"] == "2"
    assert selected["cells"][0]["locator"]
    assert selected["calculation"]["computed"] == "5" and selected["calculation"]["matches"] is True
    assert selected["qualification"] == "pending_review"
    raw["object_reviews"][0]["calculation"]["inputs"].pop()
    mismatched, = task.validate(raw).object_reviews
    assert mismatched["calculation"]["matches"] is False
    raw["object_reviews"][0]["cells"][0]["row"] = 99
    invalid = task.validate(raw)
    assert not invalid.object_reviews
    assert any(r["reason"] == "unknown_table_cell" for r in invalid.candidate_rejections)


def test_filter_uses_actual_condition_and_excludes_boundary(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path,
        "层级法是逐步比较记录表元素的方法，命中结束。\n筛选条件 SUM(B)>10。",
        tables=[[['A', 'SUM(B)'], ['2', '12'], ['3', '10'], ['4', '5']],
                [['A', 'SUM(B)'], ['2', '12']]])
    frozen = prepare_structured_input(bundle, offsets, report, root)
    task = next(t for t in extraction_plan(bundle, COMPLETION, offsets, structured=frozen).tasks
                if t.source == "ppt" and t.lane == "teaching")
    obj = [o["id"] for o in json.loads(task.body["messages"][1]["content"])["objects"] if o["kind"] == "table"]
    raw = response(["T1"])
    raw["relations"] = []
    raw["object_reviews"] = [dict(object=obj[0], item="M1", status="selected", reason="合成筛选",
        evidence=["T1"], filter=dict(input_object=obj[0], output_object=obj[1], column=2,
                                    condition="SUM(B)>10", evidence=["T2"]))]
    selected, = task.validate(raw).object_reviews
    assert selected["filter"]["selected_rows"] == [2]
    assert selected["filter"]["matches"] is True
    for changed in ("SUM(B)>=10", "SUM(B)>1"):
        raw["object_reviews"][0]["filter"]["condition"] = changed
        invalid = task.validate(raw)
        assert not invalid.object_reviews
        assert any(r["reason"] == "unlocated_filter_condition" for r in invalid.candidate_rejections)


@pytest.mark.parametrize("relation_rounds,expected", [(1, 0), (2, 1)])
def test_completed_graph_counts_only_specialized_relation_rounds(tmp_path, relation_rounds, expected):
    root, bundle, offsets, report = make_materials(tmp_path,
        "层级法是逐步比较记录表元素的方法，命中结束。")
    frozen = prepare_structured_input(bundle, offsets, report, root)
    rounds = dict(teaching=0, relations=0)

    def send(body, timeout):
        data = json.loads(body["messages"][1]["content"])
        if "units" not in data:
            return _reply(dict(verdict="support", reason="合成依据", evidence_ids=list(data["evidence"])))
        if not data["objects"]:
            return _reply(dict(items=[], relations=[]))
        if "polarity" in body["messages"][0]["content"]:
            rounds["relations"] += 1
            raw = response([])
            for item in raw["items"]:
                item.update(role="reference", details=[], primary_explanation=[], missing=[])
            raw["relations"][0].update(polarity="positive", condition_status="unspecified")
            if rounds["relations"] > relation_rounds:
                raw["relations"] = []
        else:
            rounds["teaching"] += 1
            raw = response(["T1"])
            raw["items"] = raw["items"][:1]
            raw["items"][0]["details"] = [dict(kind="formula", evidence=["O1"])]
            raw["object_reviews"] = []
        return _reply(raw)

    lexicon = Lexicon(model="fixture", revision="1", tokenizer="whole",
                     vectors={"层级法": [1., 0.], "记录表": [0., 1.]})
    output = tmp_path / "output"
    partial = build(bundle, COMPLETION, lexicon, output, send, offsets=offsets, structured=frozen, limit=1)
    assert partial["status"] == "incomplete" and not partial["graphs"]
    result = build(bundle, COMPLETION, lexicon, output, send, offsets=offsets, structured=frozen)
    graph = result["graphs"]["ppt"]
    assert rounds == dict(teaching=3, relations=3)
    assert graph["counts"]["K"] == 1 and graph["counts"]["E"] == expected
    assert verify_graph(graph)["policy_version"] == "source-2"
    receipts = graph["audit"]["extraction_receipts"]
    assert len(receipts) == 6
    assert all(r["coverage"]["O1"]["status"] == ("selected" if r["lane"] == "teaching" else "unprocessed")
               for r in receipts.values())
    assert build(bundle, COMPLETION, lexicon, output, offsets=offsets, structured=frozen)["graphs"] == result["graphs"]
    if expected:
        edge, = [r for r in graph["records"] if r["record_type"] == "Relation"]
        assert len(edge["present_in_runs"]) == 2

    forged = deepcopy(graph)
    receipt = next(r for r in forged["audit"]["extraction_receipts"].values() if r["lane"] == "relations")
    receipt["coverage"]["O1"]["status"] = "selected"
    snap = forged["records"][-1]
    hash_value = content_digest(forged)
    snap.update(content_hash=hash_value, snapshot_id=stable_id("snapshot", "ds", ["ppt", hash_value]))
    with pytest.raises(ValueError, match="coverage"):
        verify_graph(forged)
