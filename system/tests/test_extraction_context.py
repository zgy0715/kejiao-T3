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


@pytest.mark.parametrize("prompt_version", ["graph-6.5", "graph-6.7", "graph-6.8", "graph-6.9", "graph-6.10"])
def test_context_relations_remain_independent_and_replayable(tmp_path, prompt_version):
    config = CONTEXT.model_copy(update={"prompt_version": prompt_version})
    root, bundle, offsets, report = make_materials(tmp_path,
        "甲树\n以关键码为结点的树，满足如下条件：\n若左子树非空，则其关键码较小。\n若右子树非空，则其关键码较大。")
    frozen = prepare_structured_input(bundle, offsets, report, root)
    ppt_ids = {row["chunk_id"] for row in bundle if row["record_type"] == "Chunk" and row["source_kind"] == "ppt"}
    ordinary_subset = [row for row in bundle if row["record_type"] != "Chunk" or row["chunk_id"] in ppt_ids]
    selected_offsets = {cid: offsets[cid] for cid in ppt_ids}
    selected_frozen = seal({cid: frozen["chunks"][cid] for cid in ppt_ids})
    with pytest.raises(ValueError, match="planned sources"):
        extraction_plan(ordinary_subset, config, selected_offsets, structured=selected_frozen)
    bundle = diagnostic_trial_bundle(bundle, ppt_ids)
    offsets, frozen = selected_offsets, selected_frozen
    diagnostic = extraction_plan(bundle, config, offsets, structured=frozen)
    assert diagnostic.metadata["protocol"] == "diagnostic-trial-1" and len(diagnostic.tasks) == 6
    assert {task.source for task in diagnostic.tasks} == {"ppt"}
    rounds = {"relations": 0, "teaching": 0}

    def send(body, timeout):
        data = json.loads(body["messages"][1]["content"])
        if "units" not in data:
            return _reply(dict(verdict="support", reason="合成原文", evidence_ids=list(data["evidence"])))
        if "恰好七个值" in body["messages"][0]["content"]:
            extra = dict(pair_relations=[], no_relation=[]) if prompt_version == "graph-6.10" else {}
            if not data["objects"]:
                return _reply(dict(items=[], relations=[], **extra))
            rounds["relations"] += 1
            span = "T2:T3" if rounds["relations"] <= 2 else "T3"
            return _reply(dict(items=[["M1", "甲树", "T1"], ["M2", "左子树", "T3"]],
                relations=[["M1", "contains", "M2", span, "若左子树非空", "positive", []]], **extra))
        if not data["objects"]:
            return _reply(dict(items=[], relations=[], object_reviews=[]))
        rounds["teaching"] += 1
        return _reply(dict(items=[], relations=[], object_reviews=[]))

    lexicon = Lexicon(model="fixture", revision="1", tokenizer="whole", vectors={"甲树":[1.,0.], "左子树":[0.,1.]})
    output = tmp_path / "output"
    result = build(bundle, config, lexicon, output, send, offsets=offsets, structured=frozen)
    graph = result["graphs"]["ppt"]
    assert graph["purpose"] == "trial" and set(result["graphs"]) == {"ppt"}
    assert rounds == {"relations": 3, "teaching": 3}
    assert graph["counts"] == dict(K=0, R=2, V=2, E=1, with_reference=1)
    edge, = [row for row in graph["records"] if row["record_type"] == "Relation"]
    assert len(edge["present_in_runs"]) == 2 and edge["conditions"] == ["若左子树非空"]
    assert verify_graph(graph)["policy_version"] == "source-2"
    assert build(bundle, config, lexicon, output, offsets=offsets, structured=frozen)["graphs"] == result["graphs"]
    reviews = []

    def reassess(body, timeout):
        data = json.loads(body["messages"][1]["content"])
        assert "units" not in data
        if prompt_version in {"graph-6.9", "graph-6.10"}:
            assert data["candidate_roles"] == [dict(role="上位类别或整体", names=["甲树"]),
                                               dict(role="下位类别或实际组成", names=["左子树"])]
        else:
            assert "对于结构定义" in body["messages"][0]["content"]
        reviews.append(data)
        return _reply(dict(verdict="support", reason="合成原文", evidence_ids=list(data["evidence"])))

    updated = build(bundle, config, lexicon, output, reassess, offsets=offsets,
                    structured=frozen, relation_prompt="direction-6" if prompt_version in {"graph-6.9", "graph-6.10"} else "direction-4")
    assert len(reviews) == 3 and rounds == {"relations": 3, "teaching": 3}
    assert updated["graphs"]["ppt"]["counts"] == graph["counts"]
    assert verify_graph(updated["graphs"]["ppt"])["policy_version"] == "source-2"
    from kg_pipeline.research import analyze
    report = analyze(updated["graphs"]["ppt"])
    assert len(report["nodes"]) == 2 and len(report["edges"]) == 1 and report["comparison"] is None
    assert build(bundle, config, lexicon, output, offsets=offsets, structured=frozen)["graphs"] == result["graphs"]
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


def test_formal_relation_closed_range_explicitly_selects_intervening_original(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path, "甲结构。\n若记录有序。\n乙方法用于甲结构。")
    frozen = prepare_structured_input(bundle, offsets, report, root)
    cid = next(row["chunk_id"] for row in bundle if row["record_type"] == "Chunk" and row["source_kind"] == "ppt")
    entry = frozen["chunks"][cid]
    for key, anchor in (("D1", "T1"), ("D2", "T3")):
        entry["units"][key] = dict(entry["units"][anchor], kind="complete_range")
    frozen = seal(frozen["chunks"])
    cfg = CONFIG.model_copy(update={"prompt_version": "graph-6.7"})
    task = next(t for t in extraction_plan(bundle, cfg, offsets, structured=frozen).tasks
                if t.source == "ppt" and t.lane == "relations")
    raw = dict(items=[["M1", "乙方法", "T3"], ["M2", "甲结构", "T1"]],
               relations=[["M1", "applied_in", "M2", "D1:D2", "若记录有序。", "positive", []]])
    checked = task.validate(raw)
    edge, = checked.relations
    assert edge.quote == "甲结构。\n若记录有序。\n乙方法用于甲结构。"
    assert edge.condition == "若记录有序" and edge.raw_condition == "若记录有序。" and "T2" in edge.selected_units
    assert task.validate(dict(raw, relations=[["M1", "applied_in", "M2", "D2:D1", "若记录有序", "positive", []]])).relations == []


def test_literal_hints_offer_only_exact_source_local_pair_candidates(tmp_path):
    from kg_pipeline.graph.structured import add_literal_hints

    root, bundle, offsets, report = make_materials(tmp_path, "甲结构是一种树。\n乙方法利用甲结构定位。")
    frozen = prepare_structured_input(bundle, offsets, report, root)
    hinted = add_literal_hints(bundle, frozen, ["甲结构", "乙方法", "树", "未出现的概念"])
    cfg = CONFIG.model_copy(update={"prompt_version":"graph-6.8"})
    task = next(t for t in extraction_plan(bundle,cfg,offsets,structured=hinted).tasks
                if t.source=="ppt" and t.lane=="relations")
    data = json.loads(task.body["messages"][1]["content"])
    names = {r["name"] for r in data["literal_names"]}
    assert {"甲结构", "乙方法"} <= names and "未出现的概念" not in names
    assert any({r["left"],r["right"]} == {"甲结构","乙方法"} for r in data["literal_pairs"])
    assert all("type" not in r for r in data["literal_pairs"])


def test_literal_direction_rules_require_explicit_classification_or_basis():
    from kg_pipeline.graph.source import direction_correction

    assert direction_correction("甲小树", "乙树", "contains", "甲小树：深度为k且满足限制的乙树。")
    assert direction_correction("大甲堆", "甲堆（heap）", "contains", "满足条件(1)的甲堆，根值最大，称为大甲堆。")
    assert direction_correction("甲算法", "乙树", "applied_in", "使用甲算法实际上基于乙树。")
    assert not direction_correction("甲算法", "乙树", "applied_in", "用甲算法在乙树中逐项比较。")
    assert not direction_correction("甲小树", "乙树", "contains", "甲小树与乙树都出现。")
    assert direction_correction("甲小树", "乙树", "contains", "满足限制的乙树就是甲小树。", explicit_equation=True)
    assert not direction_correction("乙树", "甲小树", "contains", "满足限制的乙树就是甲小树。", explicit_equation=True)
    assert not direction_correction("甲小树", "乙树", "contains", "乙树就是甲小树。", explicit_equation=True)


def test_indexed_relationship_uses_explicit_pair_and_original_condition(tmp_path):
    from kg_pipeline.graph.structured import add_literal_hints
    root, bundle, offsets, report = make_materials(tmp_path, "甲树包含乙树。\n若乙树非空，则处理乙树。")
    frozen = add_literal_hints(bundle, prepare_structured_input(bundle, offsets, report, root), ["甲树", "乙树"])
    cfg = CONFIG.model_copy(update={"prompt_version": "graph-6.10"})
    task = next(t for t in extraction_plan(bundle, cfg, offsets, structured=frozen).tasks
                if t.source == "ppt" and t.lane == "relations")
    data = json.loads(task.body["messages"][1]["content"])
    ref, = data["literal_pairs"]
    pair = data["literal_pairs"][ref]
    direction = "LR" if pair["left"] == "甲树" else "RL"
    condition = next(key for key, value in data["condition_hints"].items() if value["text"] == "若乙树非空")
    raw = dict(items=[], relations=[], pair_relations=[[ref, "contains", direction, "T1:T2", condition, "positive", []]], no_relation=[])
    checked = task.validate(raw)
    assert len(checked.relations) == 1 and checked.relations[0].condition == "若乙树非空"
    assert checked.items[checked.relations[0].head].name == "甲树"
    assert checked.pair_review["unreviewed"] == []
    assert task.validate(dict(raw, pair_relations=[], no_relation=[ref])).relations == []
    assert task.validate(dict(raw, pair_relations=[], no_relation=[])).pair_review["unreviewed"] == [ref]
    legacy = task.validate(dict(items=[], relations=[]))
    assert legacy.pair_review["unreviewed"] == [ref] and legacy.pair_review["omitted_fields"] == ["no_relation", "pair_relations"]

    def send(body, timeout):
        content = json.loads(body["messages"][1]["content"])
        prompt = body["messages"][0]["content"]
        if "pair_relations" in prompt:
            return _reply(raw if ref in content["literal_pairs"] else dict(items=[], relations=[], pair_relations=[], no_relation=[]))
        if "units" in content:
            return _reply(dict(items=[], relations=[], object_reviews=[]))
        return _reply(dict(verdict="support", reason="合成来源", evidence_ids=list(content["evidence"])))

    lexicon = Lexicon(model="fixture", revision="1", tokenizer="whole", vectors={"甲树": [1., 0.], "乙树": [0., 1.]})
    graph = build(bundle, cfg, lexicon, tmp_path / "indexed", send, offsets=offsets, structured=frozen,
                  relation_prompt="direction-6")["graphs"]["ppt"]
    assert graph["counts"]["E"] == 1
    assert verify_graph(graph)["policy_version"] == "source-2"


def test_relation_revision_keeps_original_rounds_and_independent_judgments(tmp_path):
    from kg_pipeline.graph.structured import add_literal_hints

    root, bundle, offsets, report = make_materials(tmp_path, "甲树包含乙树。\n若乙树非空，则处理乙树。")
    frozen = add_literal_hints(bundle, prepare_structured_input(bundle, offsets, report, root), ["甲树", "乙树"])
    cfg = CONFIG.model_copy(update={"prompt_version": "graph-6.10"})
    task = next(t for t in extraction_plan(bundle, cfg, offsets, structured=frozen).tasks
                if t.source == "ppt" and t.lane == "relations")
    data = json.loads(task.body["messages"][1]["content"])
    ref, = data["literal_pairs"]
    direction = "LR" if data["literal_pairs"][ref]["left"] == "甲树" else "RL"
    condition = next(k for k, v in data["condition_hints"].items() if v["text"] == "若乙树非空")
    raw = dict(items=[], relations=[], pair_relations=[[ref,"contains",direction,"T1:T2",condition,"positive",[]]], no_relation=[])
    sent = []
    def send(body, timeout):
        content = json.loads(body["messages"][1]["content"])
        prompt = body["messages"][0]["content"]
        sent.append(prompt)
        if "pair_relations" in prompt:
            return _reply(raw if ref in content["literal_pairs"] else dict(items=[], relations=[], pair_relations=[], no_relation=[]))
        if "units" in content:
            return _reply(dict(items=[], relations=[], object_reviews=[]))
        verdict = "support" if "给定边界下存在" in prompt else "insufficient"
        return _reply(dict(verdict=verdict, reason="合成来源", evidence_ids=list(content["evidence"]) if verdict=="support" else []))
    lexicon = Lexicon(model="fixture", revision="1", tokenizer="whole", vectors={"甲树": [1.,0.], "乙树": [0.,1.]})
    args = dict(bundle=bundle, config=cfg, lexicon=lexicon, data=tmp_path/"revision", send=send,
                offsets=offsets, structured=frozen, relation_prompt="direction-6")
    original = build(**args)["graphs"]["ppt"]
    assert original["counts"]["E"] == 0
    group, = [r for r in original["audit"]["condition_stability"].values() if r["state"]=="insufficient"]
    spec = dict(key=group["key"], chunks=[task.chunk_id], condition=group["condition"])
    sent.clear()
    revised = build(**args, relation_revisions={"ppt": [spec]})["graphs"]["ppt"]
    assert len(sent) == 3 and revised["counts"]["E"] == 1
    assert verify_graph(revised)["run_ids"] == verify_graph(original)["run_ids"]
    assert revised["audit"]["relation_revisions"]["specs"] == [spec]
    assert original["counts"]["E"] == 0


def test_graph_cli_binds_course_term_hints_to_same_frozen_source(tmp_path, monkeypatch, capsys):
    from kg_pipeline.__main__ import main
    from kg_pipeline.graph.structured import add_literal_hints

    root, bundle, offsets, report = make_materials(tmp_path, "甲树包含乙树。")
    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path / "cli-data"))
    cfg = CONFIG.model_copy(update={"prompt_version": "graph-6.10"})
    terms = ["甲树", "乙树", "无原文的名称"]
    paths = {name: tmp_path / (name + ".json") for name in ("inputs", "report", "terms", "config")}
    for key, value in (("inputs", dict(bundle=bundle, offsets=offsets)), ("report", report),
                       ("terms", terms), ("config", cfg.model_dump())):
        paths[key].write_text(json.dumps(value, ensure_ascii=False), encoding="utf8")
    assert main(["graph", "estimate", "--inputs", str(paths["inputs"]), "--structured-report", str(paths["report"]),
                 "--name-hints", str(paths["terms"]), "--config", str(paths["config"]), "--root", str(root)]) == 0
    result = json.loads(capsys.readouterr().out)
    expected = add_literal_hints(bundle, prepare_structured_input(bundle, offsets, report, root), terms)
    assert result["structured_hash"] == expected["manifest_hash"]
    assert not (tmp_path / "cli-data" / "runs").exists()
