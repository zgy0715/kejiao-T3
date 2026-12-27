"""Exercise graph-6.2 at planning, reply validation and final snapshot interfaces."""

import pytest

from copy import deepcopy
import json

from kg_pipeline.contracts import stable_id
from kg_pipeline.graph import Lexicon, build, extraction_plan
from kg_pipeline.graph.cli import verify_graph
from kg_pipeline.graph.snapshot import content_digest
from kg_pipeline.graph.structured import prepare_structured_input
from kg_pipeline.llm.engine import ProviderError
from test_graph6 import CONFIG, _reply, make_materials


TEXT = "层级法是逐步比较记录表元素的方法，命中结束。\n另一段介绍其他对象。\n层级法比较次数受输入规模影响。"
INDEPENDENT = CONFIG.model_copy(update={"prompt_version": "graph-6.2"})


def response(primary):
    return dict(items=[
        dict(id="M1", name="层级法", role="explained", name_evidence=["T1"],
             primary_explanation=primary,
             details=[dict(kind="property", evidence=["T3"]),
                      dict(kind="property", evidence=["T1", "T3"])], missing=[]),
        dict(id="M2", name="记录表", role="reference", name_evidence=["T1"],
             primary_explanation=[], details=[], missing=[])],
        relations=[dict(head="M1", tail="M2", type="applied_in", basis="合成材料明确用法",
                        condition="", evidence=["T1"])])


@pytest.mark.parametrize("primary,role,error", [
    (["T1"], "explained", None),
    (["T1", "T3"], "mention", "discontinuous_evidence"),
])
def test_independent_primary_and_detail_leave_grounded_endpoints_intact(tmp_path, primary, role, error):
    root, bundle, offsets, report = make_materials(tmp_path, TEXT)
    frozen = prepare_structured_input(bundle, offsets, report, root)
    prior = extraction_plan(bundle, CONFIG, offsets, structured=frozen)
    plan = extraction_plan(bundle, INDEPENDENT, offsets, structured=frozen)
    assert plan.config.prompt_version == "graph-6.2"
    assert plan.metadata["structured_selection_policy"] == "independent-evidence-1"
    assert [t.body["messages"][1] for t in prior.tasks] == [t.body["messages"][1] for t in plan.tasks]
    assert not {t.request_id for t in prior.tasks} & {t.request_id for t in plan.tasks}
    task = next(t for t in plan.tasks if t.source == "ppt")
    checked = task.validate(response(primary))
    first, second = checked.items
    assert first.local_id == "M1" and first.name_selected_units == ["T1"]
    assert first.primary_selected_units == primary and first.primary_error == error
    assert first.role == role and second.role == "reference"
    assert first.name_literal.quote.startswith("层级法是逐步比较")
    assert len(first.typed_details) == 1
    assert first.typed_details[0]["literal"]["quote"].startswith("层级法比较次数")
    assert first.typed_details[0]["status"] == "pending_review"
    assert checked.relations[0].head_ref == "M1" and checked.relations[0].tail_ref == "M2"
    assert (checked.relations[0].head, checked.relations[0].tail) == (0, 1)
    assert any(r["kind"] == "detail" and r["reason"] == "discontinuous_evidence"
               for r in checked.candidate_rejections)
    if error:
        assert any(r["kind"] == "primary_explanation" and r["reason"] == error
                   for r in checked.candidate_rejections)


def test_independent_primary_has_own_two_rounds_and_relation_survives_third_invalid_primary(tmp_path):
    text = "层级法\n层级法是逐步比较记录表元素的方法，命中结束。\n另一段为其他对象。\n层级法比较次数受输入规模影响。"
    root, bundle, offsets, report = make_materials(tmp_path, text)
    frozen = prepare_structured_input(bundle, offsets, report, root)
    rounds = 0
    checks = []

    def send(body, timeout):
        nonlocal rounds
        data = json.loads(body["messages"][1]["content"])
        if "units" in data:
            if not data["objects"]:
                return _reply(dict(items=[], relations=[]))
            rounds += 1
            raw = response(["T1", "T2"] if rounds < 3 else ["T1", "T4"])
            raw["items"][0]["details"] = [dict(kind="property", evidence=["T4"]),
                                           dict(kind="formula", evidence=["O1"])]
            raw["items"][1]["name_evidence"] = ["T2"]
            raw["relations"][0]["evidence"] = ["T2"]
            return _reply(raw)
        checks.append(data)
        assert "structured_evidence" not in data
        assert all("比较次数受输入规模影响" not in quote for quote in data["evidence"].values())
        return _reply(dict(verdict="support", reason="合成原文支持", evidence_ids=list(data["evidence"])))

    lex = Lexicon(model="fixture", revision="1", tokenizer="whole",
                  vectors={"层级法": [1., 0.], "记录表": [0., 1.]})
    result = build(bundle, INDEPENDENT, lex, tmp_path / "output", send,
                   offsets=offsets, structured=frozen)["graphs"]["ppt"]
    assert rounds == 3 and len(checks) == 6
    assert result["counts"] == dict(K=1, R=1, V=2, E=1, with_reference=1)
    assert verify_graph(result)["policy_version"] == "source-2"
    items = [r for r in result["audit"]["items"] if r["clean_name"] == "层级法"]
    assert sum(r["role"] == "explained" for r in items) == 2
    assert all(r["name_evidence_id"] != r["evidence_id"] for r in items if r["role"] == "explained")
    assert all(r["typed_details"][0]["status"] == "pending_review" for r in items)
    assert len({r["typed_details"][0]["evidence_id"] for r in items}) == 1
    assert all(r["typed_details"][1]["evidence_id"] is None for r in items)
    edge, = [r for r in result["records"] if r["record_type"] == "Relation"]
    assert len(edge["present_in_runs"]) == 3
    node, = [r for r in result["records"] if r["record_type"] == "SourceConcept" and r["role"] == "explained"]
    assert len(node["explained_runs"]) == 2
    from kg_pipeline.research.fusion import Input
    from kg_pipeline.research.recount import project
    projected, _, explain, threshold = project(Input(result), {"redirects": {}}, None, None, False)
    assert threshold == 2 and len(explain[node["concept_id"]]) == 2
    assert all("比较次数受输入规模影响" not in quote
               for obj in projected["explanation"].values() for quote in obj["evidence"].values())

    forged = deepcopy(result)
    bad = next(r for r in forged["audit"]["items"] if r["clean_name"] == "层级法" and r["primary_error"])
    bad["role"] = "explained"
    snap = forged["records"][-1]
    h = content_digest(forged)
    snap.update(content_hash=h, snapshot_id=stable_id("snapshot", "ds", ["ppt", h]))
    with pytest.raises(ValueError, match="primary|explanation"):
        verify_graph(forged)

    forged = deepcopy(result)
    forged["audit"]["edges"][0]["head_ref"] = "M2"
    snap = forged["records"][-1]
    h = content_digest(forged)
    snap.update(content_hash=h, snapshot_id=stable_id("snapshot", "ds", ["ppt", h]))
    with pytest.raises(ValueError, match="endpoint"):
        verify_graph(forged)


def test_invalid_primary_and_detail_cannot_move_the_name_anchor_or_invent_endpoint(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path, TEXT)
    frozen = prepare_structured_input(bundle, offsets, report, root)
    task = next(t for t in extraction_plan(bundle, INDEPENDENT, offsets, structured=frozen).tasks
                if t.source == "ppt")
    raw = response(["T3"])  # another occurrence, not the selected one in T1
    raw["items"][0]["details"] = "invalid detail list"
    raw["items"][0]["missing"] = ["定义"]
    checked = task.validate(raw)
    assert checked.items[0].primary_error == "primary_name_anchor_mismatch"
    assert checked.items[0].role == "mention" and checked.items[0].selected_units == ["T1"]
    assert checked.items[0].typed_details == [] and checked.items[0].missing == []
    assert len(checked.relations) == 1
    raw["items"][1]["name_evidence"] = ["T3"]
    checked = task.validate(raw)
    assert len(checked.items) == 1 and not checked.relations
    assert any(r["reason"] == "invalid_endpoint" for r in checked.candidate_rejections)
    raw["items"][1]["id"] = "M1"
    with pytest.raises(ProviderError, match="no_grounded_items"):
        task.validate(raw)


@pytest.mark.parametrize("case", ["support", "contradict", "different"])
def test_independent_name_only_endpoints_still_require_stable_condition_and_three_votes(tmp_path, case):
    text = "层级法在输入有序时用于记录表。\n层级法在边界有效时用于记录表。\n层级法在输入非空时用于记录表。"
    root, bundle, offsets, report = make_materials(tmp_path, text)
    frozen = prepare_structured_input(bundle, offsets, report, root)
    conditions = [("T1", "输入有序时"), ("T2", "边界有效时"), ("T3", "输入非空时")]
    rounds, judgments = 0, 0

    def send(body, timeout):
        nonlocal rounds, judgments
        data = json.loads(body["messages"][1]["content"])
        if "units" in data:
            if not data["objects"]:
                return _reply(dict(items=[], relations=[]))
            unit, condition = conditions[rounds if case == "different" else int(rounds == 2)]
            rounds += 1
            return _reply(dict(items=[
                dict(id="M1", name="层级法", role="explained", name_evidence=[unit],
                     primary_explanation=["T1", "T3"],
                     details=[dict(kind="definition", evidence=[unit])], missing=[]),
                dict(id="M2", name="记录表", role="reference", name_evidence=[unit],
                     primary_explanation=[], details=[], missing=[])],
                relations=[dict(head="M1", tail="M2", type="applied_in", basis="合成条件",
                                condition=condition, evidence=[unit])]))
        judgments += 1
        verdict = "contradict" if case == "contradict" and judgments == 3 else "support"
        return _reply(dict(verdict=verdict, reason="合成原文核验", evidence_ids=list(data["evidence"])))

    lex = Lexicon(model="fixture", revision="1", tokenizer="whole",
                  vectors={"层级法": [1., 0.], "记录表": [0., 1.]})
    graph = build(bundle, INDEPENDENT, lex, tmp_path / "output", send,
                  offsets=offsets, structured=frozen)["graphs"]["ppt"]
    assert rounds == 3 and judgments == (0 if case == "different" else 3)
    assert graph["counts"]["K"] == 0 and graph["counts"]["E"] == int(case == "support")
    assert verify_graph(graph)["policy_version"] == "source-2"
    if case == "support":
        relation, = [r for r in graph["records"] if r["record_type"] == "Relation"]
        assert relation["conditions"] == ["输入有序时"] and len(relation["present_in_runs"]) == 2
