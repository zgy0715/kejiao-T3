"""Test the graph-6 public planning and evidence stages using only fictional materials."""

import json
from copy import deepcopy

import pytest
from pptx import Presentation
from pptx.oxml import parse_xml
from pptx.util import Inches
from pptx.enum.shapes import MSO_CONNECTOR

from kg_pipeline.config import ROOT
from kg_pipeline.graph import extraction_plan
from kg_pipeline.graph.extraction import identity_offsets
from kg_pipeline.graph.structured import prepare_structured_input
from kg_pipeline.llm import Config
from kg_pipeline.preparation.structured.audit import audit_structure

CONFIG = Config(account="structured-fixture", provider="synthetic", model="fixture",
                prompt_version="graph-6", budget_cny="10", input_token_cap=30000,
                input_cny_per_million="1", output_cny_per_million="1")
TEXT = "层级法满足如下条件：\n① 输入必须有序。\n② 左右边界必须有效。"
SUB = "层级法用于记录表（输入有序时）。"


def make_materials(tmp_path, ppt_text=TEXT, sub_text=SUB, connector=False, table=None, tables=()):
    slide_dir, sub_dir = tmp_path / "slides", tmp_path / "subs"
    slide_dir.mkdir()
    sub_dir.mkdir()
    path = slide_dir / "lesson.pptx"
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    box = slide.shapes.add_textbox(0, 0, Inches(3), Inches(2))
    box.text = ppt_text
    box.text_frame.paragraphs[0]._p.append(parse_xml(
        '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">'
        '<m:r><m:t>x</m:t></m:r></m:oMath>'))
    if connector:
        first = slide.shapes.add_textbox(0, Inches(3), Inches(1), Inches(1))
        second = slide.shapes.add_textbox(Inches(2), Inches(3), Inches(1), Inches(1))
        first.text, second.text = "根结点", "子结点"
        edge = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, 0, Inches(3), Inches(2), Inches(3))
        edge.begin_connect(first, 0)
        edge.end_connect(second, 0)
    for index, values_table in enumerate(([table] if table else []) + list(tables)):
        grid = slide.shapes.add_table(len(values_table), len(values_table[0]), Inches(index * 4), Inches(4), Inches(4), Inches(2)).table
        for row, values in enumerate(values_table):
            for column, value in enumerate(values):
                grid.cell(row, column).text = value
    deck.save(path)
    (sub_dir / "lecture.srt").write_text("1\n00:00:00,600 --> 00:00:01,100\n"+sub_text+"\n", encoding="utf8")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"courses": {"ds": {"slides": "slides", "subtitles": "subs",
        "decks": {"lesson.pptx": "c1"}, "lectures": {"lecture.srt": [
        {"first":1,"last":1,"chapter":"c1","pages":[],"basis":"synthetic"}]}}}}), encoding="utf8")
    report = audit_structure(tmp_path, plan)
    ppt_text = report["files"][0]["data"]["pages"][0]["legacy_text"]
    bundle = json.loads((ROOT / "configs/llm.demo.json").read_text("utf8"))
    for index, file in enumerate(report["files"]):
        old = bundle[index]
        assert old["asset_kind"] == file["kind"]
        old.update(content_hash=file["source_sha256"], local_path=file["file"])
        # The source asset identity is independently tied to the registered path and digest.
        prior = old["asset_id"]
        bundle = json.loads(json.dumps(bundle).replace(prior, file["asset_id"]))
    for c, text in zip(bundle[-2:], (ppt_text, sub_text), strict=True):
        c["text"] = text
        c["source_spans"][0].update(original_text=text, end=len(text))
        c["chapter_ids"] = ["chapter:ds:c1"]
    next(r for r in bundle if r["record_type"] == "LectureMap")["segments"][0]["chapter_ids"] = ["chapter:ds:c1"]
    offsets = {c["chunk_id"]: identity_offsets(c) for c in bundle[-2:]}
    return tmp_path, bundle, offsets, report


@pytest.fixture
def materials(tmp_path):
    return make_materials(tmp_path)


def test_graph6_plan_uses_same_verified_structure_for_three_distinct_rounds(materials):
    root, bundle, offsets, report = materials
    prepared = prepare_structured_input(bundle, offsets, report, root)
    plan = extraction_plan(bundle, CONFIG, offsets, structured=prepared)
    ppt = [t for t in plan.tasks if t.source == "ppt"]
    assert len(ppt) == 3 and len({t.run_id for t in ppt}) == 3
    assert len({t.request_id for t in ppt}) == 3
    assert len({t.body["messages"][1]["content"] for t in ppt}) == 1
    body = json.loads(ppt[0].body["messages"][1]["content"])
    assert any(row["kind"] == "complete_range" and row["text"] == TEXT for row in body["units"])
    assert body["objects"][0]["kind"] == "formula"
    assert body["objects"][0]["representation"]["latex"] == "x"
    assert plan.metadata["structured_hash"] == prepared["manifest_hash"]
    with pytest.raises(ValueError):
        extraction_plan(bundle, CONFIG, offsets)


def test_graph61_declares_exact_reply_fields_and_keeps_the_original_prompt_replayable(materials):
    from kg_pipeline.llm.engine import ProviderError

    root, bundle, offsets, report = materials
    frozen = prepare_structured_input(bundle, offsets, report, root)
    old = extraction_plan(bundle, CONFIG, offsets, structured=frozen)
    new = extraction_plan(bundle, CONFIG.model_copy(update={"prompt_version": "graph-6.1"}),
                          offsets, structured=frozen)
    assert new.config.prompt_version == "graph-6.1"
    assert not {t.request_id for t in old.tasks} & {t.request_id for t in new.tasks}
    assert [t.body["messages"][1] for t in old.tasks] == [t.body["messages"][1] for t in new.tasks]
    task = next(t for t in new.tasks if t.source == "ppt")
    assert '"missing":["definition"]' in task.body["messages"][0]["content"]
    bad = dict(name="层级法", role="mention", evidence=["T1"], details=[], missing=["定义"])
    with pytest.raises(ProviderError, match="no_grounded_items"):
        task.validate(dict(items=[bad], relations=[]))
    actual = task.validate(dict(items=[bad | {"missing": ["definition"]}], relations=[]))
    assert actual.items[0].missing == ["definition"]


def test_graph6_validates_literal_anchors_and_preserves_truncated_roles_without_new_votes(materials):
    root, bundle, offsets, report = materials
    frozen = prepare_structured_input(bundle, offsets, report, root)
    task = next(t for t in extraction_plan(bundle, CONFIG, offsets, structured=frozen).tasks if t.source == "ppt")
    body = json.loads(task.body["messages"][1]["content"])
    group = next(u["id"] for u in body["units"] if u["kind"] == "complete_range" and u["text"] == TEXT)
    answer = {"items": [
        {"name": "层级法", "role": "explained", "evidence": ["T1"], "details": [], "missing": []},
        {"name": "层级法", "role": "explained", "evidence": [group, "O1"],
         "details": [{"kind": "formula", "evidence": ["O1"]}], "missing": ["example"]},
        {"name": "层级法", "role": "explained", "evidence": [group, "O999"], "details": [], "missing": []}],
        "relations": []}
    checked = task.validate(answer)
    assert [i.role for i in checked.items] == ["mention", "explained"]
    assert checked.items[0].original_role == "explained"
    assert "list_truncated" in checked.items[0].diagnostics["issues"]
    assert checked.items[0].quote != TEXT
    assert checked.items[1].quote == TEXT
    assert checked.items[1].typed_details[0]["object_refs"] == ["O1"]
    assert checked.candidate_rejections[0]["reason"] == "unknown_evidence_unit"


def _reply(payload):
    return dict(usage=dict(prompt_tokens=100, completion_tokens=50),
                choices=[dict(finish_reason="stop", message=dict(content=json.dumps(payload)))])


@pytest.mark.parametrize("version", ["graph-6", "graph-6.1"])
def test_graph6_requires_same_condition_twice_and_three_judgments_in_actual_source_build(tmp_path, version):
    from kg_pipeline.graph import Lexicon, build
    from kg_pipeline.graph.cli import verify_graph

    text = "层级法在输入有序时用于记录表。层级法在边界有效时用于记录表。"
    root, bundle, offsets, report = make_materials(tmp_path, text)
    frozen = prepare_structured_input(bundle, offsets, report, root)
    ppt_round = 0
    reviews = []

    def send(body, timeout):
        nonlocal ppt_round
        data = json.loads(body["messages"][1]["content"])
        if "units" in data:
            if not data["objects"]:
                return _reply(dict(items=[], relations=[]))
            ppt_round += 1
            unit = "T1" if ppt_round < 3 else "T2"
            condition = "输入有序时" if ppt_round < 3 else "边界有效时"
            return _reply(dict(items=[dict(name=n, role="reference", evidence=[unit], details=[], missing=[])
                                      for n in ("层级法", "记录表")],
                               relations=[dict(head="层级法", tail="记录表", type="applied_in",
                                  condition=condition, basis="合成有条件关系", evidence=[unit, "O1"])]))
        assert data["target"]["condition"] == "输入有序时"
        reviews.append(data)
        assert data["structured_evidence"]["E1"][0]["representation"]["latex"] == "x"
        return _reply(dict(verdict="support", reason="原文明确支持", evidence_ids=list(data["evidence"])))

    lex = Lexicon(model="fixture", revision="1", tokenizer="whole",
                  vectors={"层级法": [1., 0.], "记录表": [0., 1.]})
    graphs = build(bundle, CONFIG.model_copy(update={"prompt_version": version}), lex, tmp_path/"output", send,
                   offsets=offsets, structured=frozen)["graphs"]
    assert ppt_round == 3 and len(reviews) == 3
    result = graphs["ppt"]
    edge, = [r for r in result["records"] if r["record_type"] == "Relation"]
    assert edge["conditions"] == ["输入有序时"]
    assert len(edge["present_in_runs"]) == 2
    assert any(e["reason"] == "unstable_condition" for e in result["audit"]["excluded"])
    assert verify_graph(result)["policy_version"] == "source-2"
    from kg_pipeline.contracts import stable_id
    from kg_pipeline.graph.snapshot import content_digest
    forged = deepcopy(result)
    wrong_edge = next(r for r in forged["records"] if r["record_type"] == "Relation")
    wrong_edge["present_in_runs"] = list(forged["records"][-1]["run_ids"])
    old_snap = forged["records"][-1]
    h = content_digest(forged)
    old_snap.update(content_hash=h, snapshot_id=stable_id("snapshot", "ds", ["ppt", h]))
    with pytest.raises(ValueError, match="condition.*round"):
        verify_graph(forged)


@pytest.mark.parametrize("mode", ["different_conditions", "one_common_round", "contradict", "one_object_round"])
def test_graph6_condition_and_object_votes_cannot_be_borrowed(tmp_path, mode):
    from kg_pipeline.graph import Lexicon, build
    from kg_pipeline.graph.cli import verify_graph

    text = "层级法在输入有序时用于记录表。对于输入有序时，层级法适用于记录表。层级法在边界有效时用于记录表。层级法在非空时用于记录表。"
    root, bundle, offsets, report = make_materials(tmp_path, text)
    frozen = prepare_structured_input(bundle, offsets, report, root)
    choices = {"different_conditions": [("T1","输入有序时"),("T3","边界有效时"),("T4","非空时")],
               "one_common_round": [("T1","输入有序时"),("T2","输入有序时"),("T3","边界有效时")],
               "contradict": [("T1","输入有序时"),("T1","输入有序时"),("T3","边界有效时")],
               "one_object_round": [("T1","输入有序时"),("T1","输入有序时"),("T3","边界有效时")]}[mode]
    requests, sent = 0, []

    def send(body, timeout):
        nonlocal requests
        value = json.loads(body["messages"][1]["content"])
        if "units" in value:
            if not value["objects"]:
                return _reply(dict(items=[], relations=[]))
            unit, condition = choices[requests]
            refs = [unit] + (["O1"] if mode != "one_object_round" or requests == 0 else [])
            requests += 1
            return _reply(dict(items=[dict(name=n, role="reference", evidence=[unit], details=[], missing=[])
                                      for n in ("层级法","记录表")],
                         relations=[dict(head="层级法", tail="记录表", condition=condition,
                                         evidence=refs, type="applied_in", basis="合成测试")]))
        sent.append(value)
        verdict = "contradict" if mode == "contradict" and len(sent)==3 else "support"
        return _reply(dict(verdict=verdict, reason="合成判断", evidence_ids=[next(iter(value["evidence"]))]))

    lex = Lexicon(model="fixture", revision="1", tokenizer="whole", vectors={"层级法":[1.,0.],"记录表":[0.,1.]})
    graph = build(bundle, CONFIG, lex, tmp_path/"out", send, offsets=offsets, structured=frozen)["graphs"]["ppt"]
    assert requests == 3
    assert len(sent) == (0 if mode == "different_conditions" else 3)
    assert graph["counts"]["E"] == (1 if mode == "one_object_round" else 0)
    if mode == "one_object_round":
        assert all("structured_evidence" not in s for s in sent)
    if mode == "one_common_round":
        assert any(r["reason"]=="insufficient_condition_runs" for r in graph["audit"]["excluded"])
    verify_graph(graph)


def test_graph6_explanation_uses_two_independent_complete_selections_and_replays(tmp_path):
    from kg_pipeline.graph import Lexicon, build
    from kg_pipeline.graph.cli import verify_graph

    root, bundle, offsets, report = make_materials(tmp_path)
    frozen = prepare_structured_input(bundle, offsets, report, root)
    rounds, votes = 0, 0

    def send(body, timeout):
        nonlocal rounds, votes
        value = json.loads(body["messages"][1]["content"])
        if "units" in value:
            if not value["objects"]:
                return _reply(dict(items=[], relations=[]))
            rounds += 1
            complete = next(u["id"] for u in value["units"] if u["kind"]=="complete_range" and u["text"]==TEXT)
            selection = ["T1"] if rounds==1 else [complete,"O1"]
            return _reply(dict(items=[dict(name="层级法", role="explained", evidence=selection,
                                  details=[], missing=[])], relations=[]))
        votes += 1
        assert list(value["evidence"].values()) == [TEXT]
        return _reply(dict(verdict="support", reason="完整定义", evidence_ids=list(value["evidence"])))

    lex = Lexicon(model="fixture", revision="1", tokenizer="whole", vectors={"层级法":[1.]})
    data = tmp_path/"out"
    graph = build(bundle, CONFIG, lex, data, send, offsets=offsets, structured=frozen)["graphs"]["ppt"]
    assert (rounds,votes)==(3,3)
    node, = [r for r in graph["records"] if r["record_type"]=="SourceConcept"]
    assert node["role"]=="explained" and len(node["explained_runs"])==2
    assert graph["audit"]["items"][0]["role"]=="mention"
    assert verify_graph(graph)["policy_version"]=="source-2"
    assert build(bundle, CONFIG, lex, data, offsets=offsets, structured=frozen)["graphs"]["ppt"] == graph


def test_graph6_cli_estimate_and_tampered_structured_report(materials, capsys, monkeypatch):
    from kg_pipeline.__main__ import main

    root, bundle, offsets, report = materials
    inputs, cfg, structured = [root / n for n in ("input.json","config.json","structured.json")]
    inputs.write_text(json.dumps(dict(bundle=bundle, offsets=offsets), ensure_ascii=False), encoding="utf8")
    cfg.write_text(CONFIG.model_dump_json(),encoding="utf8")
    structured.write_text(json.dumps(report, ensure_ascii=False),encoding="utf8")
    monkeypatch.setenv("KG_DATA_DIR", str(root/"unused"))
    args = ["graph","estimate","--inputs",str(inputs),"--config",str(cfg),"--structured-report",str(structured),"--root",str(root)]
    assert main(args)==0
    result=json.loads(capsys.readouterr().out)
    assert result["total_requests"]==6 and result["structured_chunks"]==2 and result["structured_objects"]==1
    assert not (root/"unused").exists()
    altered=deepcopy(report)
    formula=next(o for o in altered["files"][0]["data"]["pages"][0]["objects"] if o["kind"]=="formula")
    formula["latex"]="tampered"
    structured.write_text(json.dumps(altered,ensure_ascii=False),encoding="utf8")
    assert main(args)==2


def test_structured_input_keeps_whitespace_in_code_without_blank_evidence_requests(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path, "例程\v  \v\v方法定义：读取输入。\n返回结果。")
    prepared = prepare_structured_input(bundle, offsets, report, root)
    plan = extraction_plan(bundle, CONFIG, offsets, structured=prepared)
    body = json.loads(next(t for t in plan.tasks if t.source == "ppt").body["messages"][1]["content"])
    assert "".join(u["text"] for u in body["units"] if u["kind"] == "text") == bundle[-2]["text"]


def test_connected_shapes_are_bound_to_real_endpoint_labels(tmp_path):
    root, bundle, offsets, report = make_materials(tmp_path, connector=True)
    structured = prepare_structured_input(bundle, offsets, report, root)
    plan = extraction_plan(bundle, CONFIG, offsets, structured=structured)
    body = json.loads(next(t for t in plan.tasks if t.source=="ppt").body["messages"][1]["content"])
    edge, = [o["representation"] for o in body["objects"] if o["kind"]=="connector"]
    assert edge["start_endpoint"]["text"] == "根结点"
    assert edge["end_endpoint"]["text"] == "子结点"


def test_incomplete_graph6_extraction_does_not_emit_final_graph(materials):
    from kg_pipeline.graph import build
    root, bundle, offsets, report = materials
    prepared = prepare_structured_input(bundle, offsets, report, root)
    result = build(bundle, CONFIG, None, root/"partial", lambda *_: _reply(dict(items=[],relations=[])),
                   offsets=offsets, structured=prepared, limit=2)
    assert result["status"] == "incomplete"
    assert result["graphs"] == {}
