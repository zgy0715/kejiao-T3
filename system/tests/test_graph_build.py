import json

import pytest

from kg_pipeline.config import ROOT
from kg_pipeline.graph import extraction_plan
from kg_pipeline.llm import Config, execute, records, replay


def trial(ppt="课件甲", sub="字幕乙"):
    bundle = json.loads((ROOT / "configs/llm.demo.json").read_text("utf8"))
    for chunk, text in zip(bundle[-2:], [ppt, sub]):
        chunk["text"] = text
        chunk["source_spans"][0].update(original_text=text, end=len(text))
    return bundle


CONFIG = Config(account="graph", provider="synthetic", model="mock", budget_cny="10",
                input_token_cap=30000, input_cny_per_million="1", output_cny_per_million="1")


def reply(result):
    return {"usage": {"prompt_tokens": 100, "completion_tokens": 80},
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(result)}}]}


def item(name, quote, role="explained"):
    return dict(name=name, quote=quote, role=role, details=[])


def edge(kind="applied_in", quote="甲用于乙", head=0, tail=1):
    return dict(head=head, tail=tail, type=kind, quote=quote, condition="", basis="用途")


def test_literal_prompt_changes_only_instructions_and_keeps_strict_validation():
    before = extraction_plan(trial(), CONFIG)
    after = extraction_plan(trial(), CONFIG.model_copy(update={"prompt_version": "graph-2"}))
    assert after.config.prompt_version == "graph-2" and before.config.prompt_version == "graph-1"
    assert before.job_id != after.job_id
    assert not {t.request_id for t in before.tasks} & {t.request_id for t in after.tasks}
    for a, b in zip(before.tasks, after.tasks, strict=True):
        assert a.body["messages"][1] == b.body["messages"][1]
        assert a.body["messages"][0] != b.body["messages"][0]
    from kg_pipeline.llm.engine import ProviderError
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        after.tasks[0].validate(dict(items=[dict(name="甲", quote="课件甲", role="mention")], relations=[]))
    with pytest.raises(ProviderError):
        after.tasks[0].validate(dict(items=[item("丙", "课件甲")], relations=[]))


def test_direction_review_changes_only_relation_instructions():
    from kg_pipeline.graph.judgments import judgments

    base = extraction_plan(trial(), CONFIG.model_copy(update={"prompt_version":"graph-3"}))
    objects = {"pair1": {"target": {"head":["甲"], "tail":["乙"], "type":"contains",
                                    "condition":""}, "evidence":{"evidence:ds:ref1":"甲是乙的一类。"}}}
    old = judgments(base, "ppt", "relation", objects, "v1")
    new = judgments(base, "ppt", "relation", objects, "v1", relation_prompt="direction-2")
    assert old.job_id != new.job_id
    assert len(new.tasks) == 3
    for a, b in zip(old.tasks, new.tasks, strict=True):
        assert a.request_id != b.request_id
        assert a.body["messages"][1] == b.body["messages"][1]
        assert "特殊情况" in b.body["messages"][0]["content"]
    for stage in ("synonym", "explanation"):
        assert judgments(base, "ppt", stage, objects, "v1").job_id == judgments(
            base, "ppt", stage, objects, "v1", relation_prompt="direction-2").job_id


def test_revised_numbered_prompt_uses_same_materials_and_explicit_application_object():
    from kg_pipeline.graph.judgments import judgments

    bundle = trial("甲应用于乙。", "乙是丙的子类。")
    prior = extraction_plan(bundle, CONFIG.model_copy(update={"prompt_version": "graph-3"}))
    revised = extraction_plan(bundle, CONFIG.model_copy(update={"prompt_version": "graph-4"}))
    assert revised.job_id != prior.job_id
    assert revised.config.prompt_version == "graph-4"
    for old, new in zip(prior.tasks, revised.tasks, strict=True):
        assert new.body["messages"][1] == old.body["messages"][1]
        assert new.body["messages"][0] != old.body["messages"][0]
        assert "应用对象" in new.body["messages"][0]["content"]
        assert "丙 contains 乙" in new.body["messages"][0]["content"]
    proof = "evidence:ds:1"
    obj = {"pair": {"target": {"head": ["甲"], "type": "applied_in", "tail": ["乙"], "condition": ""},
                    "evidence": {proof: "甲应用于乙。"}}}
    plan = judgments(revised, "ppt", "relation", obj, "new", relation_prompt="direction-3")
    assert "操作的对象" in plan.tasks[0].body["messages"][0]["content"]
    assert list(json.loads(plan.tasks[0].body["messages"][1]["content"])["evidence"]) == ["E1"]
    assert plan.tasks[0].validate({"verdict":"support","evidence_ids":["E1"],"reason":"原文支持"})["evidence_ids"] == [proof]


def test_named_endpoints_keep_grounded_candidates_and_record_invalid_ones(tmp_path):
    from kg_pipeline.graph import build
    from kg_pipeline.graph.pilot import summarize
    from kg_pipeline.llm.engine import ProviderError

    bundle = trial("甲用于乙。", "甲用于乙。")
    cfg = CONFIG.model_copy(update={"prompt_version": "graph-5"})
    plan = extraction_plan(bundle, cfg)
    assert plan.config.prompt_version == "graph-5"
    response = dict(items=[
        dict(name="甲", role="explained", first=1, last=1,
             details=[dict(kind="step", first=8, last=8)]),
        dict(name="缺", role="explained", first=1, last=1),
        dict(name="乙", role="reference", first=1, last=1)
    ], relations=[
        dict(head="甲", tail="乙", type="applied_in", condition="", basis="原句", first=1, last=1),
        dict(head="缺", tail="乙", type="contains", condition="", basis="无依据", first=1, last=1),
        dict(head="甲", tail="乙", type="contrasts", condition="", basis="无依据", first=7, last=7)
    ])
    parsed = plan.tasks[0].validate(response)
    assert [i.name for i in parsed.items] == ["甲", "乙"]
    assert len(parsed.relations) == 1 and parsed.relations[0].tail == 1
    assert {r["reason"] for r in parsed.candidate_rejections} == {
        "invalid_sentence_range", "unsupported_name", "invalid_endpoint"
    }
    with pytest.raises(ProviderError, match="no_grounded_items"):
        plan.tasks[0].validate(dict(items=[response["items"][1]], relations=[]))

    def sender(body, timeout):
        message = body["messages"][1]["content"]
        return judge(message) if message.startswith("{") else reply(response)
    result = build(bundle, cfg, vocabulary("甲","乙"), tmp_path, sender, relation_prompt="direction-3")
    assert result["status"] == "complete"
    for graph in result["graphs"].values():
        assert len(graph["audit"]["candidate_rejections"]) == 12
        assert graph["counts"]["E"] == 1
    summary = summarize(tmp_path/"runs", plan, bundle)
    assert summary["accepted"] == 6 and summary["rejection_count"] == 24
    assert all(row["rejection_count"] == 4 for row in summary["rows"])


def test_named_extraction_isolates_schema_errors_at_candidate_level(tmp_path):
    from kg_pipeline.llm.engine import ProviderError

    plan = extraction_plan(trial("甲用于乙。丙。", "甲用于乙。丙。"),
                           CONFIG.model_copy(update={"prompt_version": "graph-5"}))
    good = dict(name="甲", role="explained", first=1, last=1)
    other = dict(name="乙", role="reference", first=1, last=1)
    bad = dict(name="丙", role="definition", first=2, last=2)
    relation = dict(head="甲", tail="乙", type="applied_in", first=1, last=1, basis="用途")
    payload = dict(items=[good | {"details": [dict(kind="definition", first=1, last=1),
                                               dict(kind="property", first=1, last=1)]},
                          bad, other, "malformed"],
                   relations=[relation | {"type": "related_to"}, relation,
                              relation | {"tail": "丙"}, relation | {"first": "1"}])
    result = plan.tasks[0].validate(payload)
    assert [item.name for item in result.items] == ["甲", "乙"]
    assert [detail.kind for detail in result.items[0].details] == ["property"]
    assert [(edge.head, edge.type, edge.tail) for edge in result.relations] == [(0, "applied_in", 1)]
    assert {(r["kind"], r["index"], r["reason"]) for r in result.candidate_rejections} == {
        ("detail", 0, "invalid_detail_schema"), ("item", 1, "invalid_item_schema"),
        ("item", 3, "invalid_item_schema"), ("relation", 0, "invalid_relation_schema"),
        ("relation", 2, "invalid_endpoint"), ("relation", 3, "invalid_relation_schema")}
    assert result.candidate_rejections[0]["detail_index"] == 0
    assert result.candidate_rejections[1]["candidate"] == bad
    executed = execute(plan, tmp_path, lambda *_: reply(payload))
    assert executed["accepted"] == 6 and executed["attempts"] == 6
    with pytest.raises(ProviderError, match="no_grounded_items"):
        plan.tasks[0].validate(dict(items=[bad], relations=[]))
    with pytest.raises(ValueError):
        plan.tasks[0].validate(dict(items={}, relations=[]))


def test_graph5_offline_revalidation_preserves_original_attempt_and_budget(tmp_path):
    from dataclasses import replace

    from kg_pipeline.contracts import validate_bundle
    from kg_pipeline.graph import build
    from kg_pipeline.graph.revalidation import revalidate
    from kg_pipeline.llm.storage import folder, load, save

    cfg = CONFIG.model_copy(update={"prompt_version": "graph-5", "retries": 0})
    bundle = trial("甲用于乙。", "甲用于乙。")
    plan = extraction_plan(bundle, cfg)
    root = tmp_path / "runs"
    payload = dict(items=[dict(name="甲", role="explained", first=1, last=1),
                          dict(name="乙", role="reference", first=1, last=1)],
                   relations=[dict(head="甲", tail="乙", type="related_to", first=1, last=1, basis="用途")])

    def strict_old_validator(data):
        raise ValueError("legacy candidate enum error")

    old = replace(plan, tasks=tuple(replace(t, validate=strict_old_validator) for t in plan.tasks))
    count = 0

    def sender(*_):
        nonlocal count
        count += 1
        response = reply(payload) | {"id": f"provider-{count}"}
        if count == 2:
            response["choices"][0]["finish_reason"] = "length"
        return response

    execute(old, root, sender, limit=3)
    directory = folder(root, plan.job_id)
    state_path = directory / "state.json"
    previous = load(state_path)
    # Reproduce the pre-fix rejection format without inventing finish metadata.
    legacy = directory / "rejected-3.json"
    save(legacy, {k: v for k, v in load(legacy).items() if k not in {"finish_reason", "tool_calls"}})
    previous["accounting"][previous["attempts"][2]["attempt_id"]].pop("rejected_hash")
    save(state_path, previous)
    request_id = previous["attempts"][0]["request_id"]
    legacy_id = previous["attempts"][2]["request_id"]
    preview = revalidate(plan, root, apply=False)
    assert preview["recoverable"] == 2
    assert load(state_path) == previous
    result = revalidate(plan, root, apply=True)
    state = load(state_path)
    assert result["recoverable"] == 2 and state["summary"]["accepted"] == 2
    assert state["attempts"] == previous["attempts"]
    assert state["accounting"] == previous["accounting"]
    assert state["summary"]["first_pass"] == 0
    assert state["summary"]["spent_cny"] == previous["summary"]["spent_cny"]
    assert state["requests"][request_id]["accepted_attempt_id"] == previous["attempts"][0]["attempt_id"]
    assert state["requests"][request_id]["revalidation"]["finish_reason"] == "stop"
    assert state["requests"][legacy_id]["revalidation"]["finish_reason"] == "legacy_unrecorded"
    assert replay(root, plan.job_id) == {request_id: payload, legacy_id: payload}
    validate_bundle(records(root, plan.job_id))
    assert revalidate(plan, root, apply=True)["recoverable"] == 0
    assert load(state_path) == state
    sent = []

    def resume(*_):
        sent.append(1)
        return reply(payload) | {"id": f"new-{len(sent)}"}

    done = execute(plan, root, resume)
    assert done["accepted"] == 5 and done["attempts"] == 6 and len(sent) == 3
    done = execute(plan, root, resume, request_id=previous["attempts"][1]["request_id"])
    assert done["accepted"] == 6 and done["attempts"] == 7

    def semantic_only(body, timeout):
        message = body["messages"][1]["content"]
        assert message.startswith("{")
        return judge(message)

    graphs = build(bundle, cfg, vocabulary("甲", "乙"), tmp_path, semantic_only)["graphs"]
    assert all(g["counts"]["K"] == 1 and g["counts"]["E"] == 0 for g in graphs.values())
    assert sum(bool(r.get("revalidation")) for g in graphs.values() for r in g["records"]) == 2
    from kg_pipeline.research import analyze

    statistics = analyze(*graphs.values())["statistics"]
    assert sum(statistics[s]["usage"]["extraction"].get("revalidated", 0) for s in ("ppt", "sub")) == 2
    rejected = directory / "rejected-1.json"
    save(rejected, load(rejected) | {"content": json.dumps(dict(items=[], relations=[]))})
    with pytest.raises(ValueError, match="checksum"):
        replay(root, plan.job_id)


def test_numbered_extraction_binds_sentences_to_original_spans(tmp_path):
    from kg_pipeline.graph import build, Lexicon

    bundle = trial("课件甲。甲是示例。", "字幕甲。甲是示例。")
    cfg = CONFIG.model_copy(update={"prompt_version":"graph-3", "retries":0})
    plan = extraction_plan(bundle, cfg)
    assert plan.tasks[0].body["messages"][1]["content"] == "[1]课件甲。\n[2]甲是示例。"
    answers = [dict(name="甲", role="explained", first=3, last=3, details=[]),
               dict(name="缺", role="mention", first=1, last=1, details=[])]
    def send(body, timeout):
        if body["messages"][1]["content"].startswith("{"):
            data = json.loads(body["messages"][1]["content"])
            assert list(data["evidence"]) == ["E1"]
            return reply(dict(verdict="support", evidence_ids=list(data["evidence"]), reason="test"))
        return reply(dict(items=[answers.pop(0) if answers else
                             dict(name="甲", role="explained", first=2, last=2, details=[])], relations=[]))

    outcome = execute(plan, tmp_path / "reject", send, limit=2)
    assert len(outcome["failures"]) == 2
    lex = Lexicon(model="fixture", revision="1", tokenizer="whole", vectors={"甲":[1.]})
    graphs = build(bundle, cfg, lex, tmp_path, send)["graphs"]
    assert set(graphs) == {"ppt","sub"}
    for graph in graphs.values():
        evidence, = [r for r in graph["records"] if r["record_type"] == "Evidence"]
        assert evidence["quote"] == "甲是示例。" and evidence["original_spans"][0]["start"] == 4
        votes = next(r["votes"] for r in graph["records"] if r["record_type"] == "Decision")
        assert all(v["evidence_ids"] == [evidence["evidence_id"]] for v in votes)


def test_pilot_summary_separates_shape_from_citation_failure(tmp_path):
    from kg_pipeline.graph.pilot import summarize

    bundle = trial()
    plan = extraction_plan(bundle, CONFIG)
    bad = [dict(items=[item("乙", "字幕乙")], relations=[])]

    def send(body, timeout):
        text = body["messages"][1]["content"]
        return reply(bad.pop() if bad else dict(items=[item(text, text)], relations=[]))

    execute(plan, tmp_path, send)
    report = summarize(tmp_path, plan, bundle)
    assert report["structural"] == 6 and report["first_pass"] == 5
    assert report["accepted"] == 6 and report["attempts"] == 7
    assert report["rows"][0]["items"][0]["quote"] == "课件甲"
    assert report["errors"] == {"unlocated_quote":1}
    assert all(row["relations"] == [] for row in report["rows"])
    assert "endpoint" not in json.dumps(report)


def test_pilot_page_only_shows_registered_trial_and_detects_corruption(tmp_path):
    from app import create_app
    from kg_pipeline.config import Settings
    from kg_pipeline.graph.pilot import register

    client = create_app(Settings(tmp_path)).test_client()
    assert client.get("/api/pilots").json == {"runs":[]}
    bundle = trial()
    plan = extraction_plan(bundle, CONFIG)
    execute(plan, tmp_path / "runs", lambda body, timeout: reply(dict(items=[],relations=[])))
    register(tmp_path, tmp_path, bundle, None, [CONFIG])
    assert client.get("/api/pilots").json["runs"][0]["accepted"] == 6
    assert not client.get("/api/meta").json["courses"]
    path = tmp_path / "indexes/pilots.json"
    data = json.loads(path.read_text("utf8"))
    data["runs"][0]["accepted"] = 1000
    path.write_text(json.dumps(data), "utf8")
    assert client.get("/api/pilots").status_code == 409


def test_pilot_index_discloses_distinct_scopes_and_partial_runs(tmp_path):
    from app import create_app
    from kg_pipeline.config import Settings
    from kg_pipeline.graph.pilot import register_index

    first = trial()
    second = trial("不同课件甲", "不同字幕乙")
    scope = next(r for r in second if r["record_type"] == "Scope")
    scope["scope_id"] = "scope:ds:other"
    a = extraction_plan(first, CONFIG)
    b = extraction_plan(second, CONFIG)
    send = lambda body, timeout: reply(dict(items=[], relations=[]))
    execute(a, tmp_path/"runs", send)
    execute(b, tmp_path/"runs", send, limit=1)
    register_index(tmp_path, [(tmp_path/"runs", a, first, None),
                              (tmp_path/"runs", b, second, None)])
    rows = create_app(Settings(tmp_path)).test_client().get("/api/pilots").json["runs"]
    assert len(rows) == 2 and rows[0]["scope_id"] != rows[1]["scope_id"]
    assert rows[0]["status"] == "complete" and rows[1]["status"] == "incomplete"
    assert rows[1]["accepted"] == 1 and rows[1]["planned"] == 6


def test_graph_extraction_retries_cross_source_quote_and_dangling_endpoint(tmp_path):
    plan = extraction_plan(trial(), CONFIG)
    bad = [dict(items=[item("乙", "字幕乙")], relations=[]),
           dict(items=[item("甲", "课件甲")], relations=[edge(quote="课件甲")])]
    sent = []

    def send(body, timeout):
        text = body["messages"][1]["content"]
        sent.append(text)
        return reply(bad.pop(0) if bad else dict(items=[item(text[-1], text)], relations=[]))

    status = execute(plan, tmp_path, send)
    assert (status["accepted"], status["attempts"]) == (6, 8)
    assert sent.count("课件甲") == 5 and sent.count("字幕乙") == 3
    assert len(set(replay(tmp_path, plan.job_id))) == 6
    assert [a["error"] for a in records(tmp_path, plan.job_id) if a.get("error")] == [
        "unlocated_quote", "invalid_endpoint"]
def test_judgment_requires_three_distinct_votes_and_rejects_foreign_evidence(tmp_path):
    from kg_pipeline.graph.judgments import judgments, decide
    from kg_pipeline.contracts import validate_bundle

    base = extraction_plan(trial(), CONFIG)
    proof = "evidence:ds:1"
    inputs = {"target": {"name": "甲"}, "evidence": {proof: "课件甲"}}
    plan = judgments(base, "ppt", "explanation", {"target1": inputs}, "m1")
    votes = iter([("support", "evidence:ds:other"), ("support", proof),
                  ("support", proof), ("contradict", proof)])

    def send(body, timeout):
        verdict, ref = next(votes)
        return reply(dict(verdict=verdict, evidence_ids=[ref], reason="原句可查"))

    assert execute(plan, tmp_path, send, limit=2)["status"] == "incomplete"
    assert decide(plan, tmp_path)[0]["verdict"] is None
    assert execute(plan, tmp_path, send)["attempts"] == 4
    decisions = decide(plan, tmp_path)
    assert decisions[0]["verdict"] == "conflict"
    assert len(set(decisions[0]["request_ids"])) == 3
    validate_bundle(records(tmp_path, plan.job_id) + decisions)
    assert execute(plan, tmp_path, send)["attempts"] == 4
def test_three_routes_require_confirmation_and_conflicting_clusters_stay_separate():
    from kg_pipeline.graph.names import Lexicon, candidates, freeze

    lexicon = Lexicon(model="toy", revision="r1", tokenizer="whole",
        vectors={"甲": [1, 0], "乙": [1, 0], "乙树": [1, 0], "b树": [0, 1], "b+树": [0, 1]},
        aliases={"甲": ["乙"]}, character_threshold=0.6)
    mentions = [(f"mention:ds:{i}", name, f"evidence:ds:{i}")
                for i, name in enumerate(["甲", "乙", "乙树", "Ｂ 树", "B树", "B+树"])]
    pairs, scores = candidates(mentions, lexicon)
    assert {r["method"] for r in scores} == {"dictionary", "embedding", "character"}
    assert len(pairs) == 4
    verdicts = {pair: "same" if names in (("乙", "甲"), ("乙", "乙树")) else "different"
                for pair, names in pairs.items()}
    ids, conflicts = freeze("ds", mentions, pairs, verdicts)
    assert conflicts and len(set(ids.values())) == 5
    assert ids["b树"] != ids["b+树"]
    with pytest.raises(ValueError, match="missing"):
        freeze("ds", mentions, pairs, {})
    with pytest.raises(ValueError, match="vector"):
        candidates(mentions + [("mention:ds:z", "新词", "evidence:ds:z")], lexicon)


def test_course_mapping_unifies_confirmed_aliases_before_independent_source_votes(tmp_path):
    from kg_pipeline.graph import build
    from kg_pipeline.graph.cli import verify_graph
    from kg_pipeline.research import analyze

    cfg = CONFIG.model_copy(update={"prompt_version": "graph-4"})
    lexicon = vocabulary("甲法", "乙法", "壹表", aliases={"甲法": ["乙法"]})
    bundle = trial("甲法用于壹表。", "乙法用于壹表。")
    sent = []

    def sender(body, timeout):
        message = body["messages"][1]["content"]
        if message.startswith("{"):
            obj = json.loads(message)
            sent.append(obj)
            return judge(message, "same" if "pair" in obj["target"] else "support")
        term = "甲法" if "甲法" in message else "乙法"
        return reply(dict(items=[
            dict(name=term, role="explained", first=1, last=1, details=[]),
            dict(name="壹表", role="reference", first=1, last=1, details=[])],
            relations=[dict(head=0, tail=1, type="applied_in", condition="", basis="用途", first=1, last=1)]))

    result = build(bundle, cfg, lexicon, tmp_path, sender, relation_prompt="direction-3")
    assert result["status"] == "complete"
    graphs = result["graphs"]
    assert len([obj for obj in sent if "pair" in obj["target"]]) == 3
    for obj in sent:
        if "pair" not in obj["target"]:
            assert not ("甲法" in str(obj) and "乙法" in str(obj))
    for source, graph in graphs.items():
        verify_graph(graph)
        assert graph["counts"] == dict(K=1, R=1, V=2, E=1, with_reference=1)
        assert len({r["run_id"] for r in graph["records"] if r["record_type"] == "Run"}) == 3
    report = analyze(*graphs.values())
    assert len(report["nodes"]) == 2 and len(report["edges"]) == 1
    assert set(report["edges"][0]["sources"][i]["source"] for i in (0,1)) == {"ppt", "sub"}
    assert report["statistics"]["course_mapping"]["requests"] == 3
    assert "甲法" in report["canonical_names"].values()
    assert build(bundle, cfg, lexicon, tmp_path, relation_prompt="direction-3")["graphs"] == graphs


def test_explicit_subclass_phrase_corrects_candidate_direction_before_votes(tmp_path):
    from kg_pipeline.graph import build
    from kg_pipeline.research import analyze

    bundle = trial("甲是乙的特殊情况。", "甲是乙的特殊情况。")
    cfg = CONFIG.model_copy(update={"prompt_version": "graph-4"})

    def sender(body, timeout):
        message = body["messages"][1]["content"]
        if message.startswith("{"):
            obj = json.loads(message)
            assert obj["target"]["head"] == ["乙"] and obj["target"]["tail"] == ["甲"]
            return judge(message)
        return reply(dict(items=[
            dict(name=n, role="reference", first=1, last=1, details=[]) for n in ("甲","乙")],
            relations=[dict(head=0, tail=1, type="contains", first=1, last=1, condition="", basis="分类")]))

    graph = build(bundle, cfg, vocabulary("甲", "乙"), tmp_path, sender,
                  relation_prompt="direction-3")["graphs"]["ppt"]
    (relation,) = [r for r in graph["records"] if r["record_type"] == "Relation"]
    names = {r["concept_id"]: r["canonical_name"] for r in graph["records"] if r["record_type"] == "Concept"}
    assert names[relation["head_id"]] == "乙" and names[relation["tail_id"]] == "甲"
    assert all(row["raw_endpoints"] == [row["tail"], row["head"]] for row in graph["audit"]["edges"])


def vocabulary(*names, aliases=None):
    from kg_pipeline.graph.names import Lexicon
    return Lexicon(model="synthetic", revision="r1", tokenizer="whole", aliases=aliases or {},
                   vectors={name: [float(i == j) for j in range(len(names))]
                            for i, name in enumerate(names)})


def judge(text, verdict="support"):
    data = json.loads(text)
    return reply(dict(verdict=verdict, evidence_ids=list(data["evidence"]), reason="核对原句"))


def of(graph, kind):
    return [r for r in graph["records"] if r["record_type"] == kind]


def test_aliases_before_counting_source_local_graph_and_replay(tmp_path):
    from kg_pipeline.graph import build
    from kg_pipeline.contracts import validate_bundle

    ppt, sub = "课件甲又称丙，甲用于乙。", "字幕乙说明原理，甲用于乙。"
    bundle = trial(ppt, sub)
    lexicon = vocabulary("甲", "乙", "丙", aliases={"甲": ["丙"]})
    rounds = {ppt: 0, sub: 0}
    seen = []

    def send(body, timeout):
        text = body["messages"][1]["content"]
        seen.append(text)
        if text.startswith("{"):
            return judge(text, "same" if "pair" in json.loads(text)["target"] else "support")
        rounds[text] += 1
        if rounds[text] == 3:
            return reply(dict(items=[], relations=[]))
        name = "丙" if text == ppt and rounds[text] == 2 else "甲"
        return reply(dict(items=[item(name, text, "explained" if text == ppt else "reference"),
                                 item("乙", text, "reference" if text == ppt else "explained")],
                          relations=[edge(), edge()]))

    result = build(bundle, CONFIG, lexicon, tmp_path, send)
    assert result["status"] == "complete"
    assert rounds == {ppt: 3, sub: 3}
    assert (of(result["graphs"]["ppt"], "Relation")[0]["head_id"]
            == of(result["graphs"]["sub"], "Relation")[0]["head_id"])
    assert all(not ("字幕" in x and "课件" in x) for x in seen)
    for source, other, name in (("ppt", "字幕", "乙"), ("sub", "课件", "甲")):
        graph = result["graphs"][source]
        validate_bundle(graph["records"])
        assert other not in json.dumps(graph, ensure_ascii=False)
        assert graph["counts"] == {"K": 1, "R": 1, "V": 2, "E": 1, "with_reference": 1}
        relation, = of(graph, "Relation")
        assert len(relation["present_in_runs"]) == 2
        ref, = [n for n in of(graph, "SourceConcept") if n["role"] == "reference"]
        assert ref["explained_runs"] == []
        assert name in {c["canonical_name"] for c in of(graph, "Concept")
                        if c["concept_id"] == ref["concept_id"]}
        assert all(e["page_refs"] == [1] if source == "ppt" else
                   e["time_refs"][0]["start_ms"] == 600 for e in of(graph, "Evidence"))
    assert build(bundle, CONFIG, lexicon, tmp_path, None)["graphs"] == result["graphs"]
@pytest.mark.parametrize("kind,positive,negative", [
    ("contains", "甲的组成部分有乙", "甲和乙列在同一页"),
    ("prerequisite", "理解乙必须先掌握甲", "先介绍甲再介绍乙"),
    ("contrasts", "甲逐项检查，乙分组检查", "甲用于乙"),
    ("applied_in", "甲用于乙", "甲是稳定的，乙也是"),
])
def test_each_relation_requires_local_positive_semantics(tmp_path, kind, positive, negative):
    from kg_pipeline.graph import build

    def send(body, timeout):
        text = body["messages"][1]["content"]
        if text.startswith("{"):
            data = json.loads(text)
            assert data["target"]["type"] == kind
            assert "basis" not in data["target"]
            return judge(text, "support" if positive in data["evidence"].values() else "insufficient")
        return reply(dict(items=[item(n, text, "reference") for n in "甲乙"],
                          relations=[edge(kind, text)]))

    graphs = build(trial(positive, negative), CONFIG, vocabulary("甲", "乙"), tmp_path, send)["graphs"]
    assert graphs["ppt"]["counts"] == dict(K=0, R=2, V=2, E=1, with_reference=1)
    assert graphs["sub"]["counts"]["V"] == 0
    assert graphs["sub"]["audit"]["stage_counts"] == dict(raw=1, stable=1, located=1, verified=0, final=0)
    assert graphs["sub"]["audit"]["excluded"][0]["reason"] == "insufficient"


def test_duplicates_overlap_reverse_and_cross_source_singletons(tmp_path):
    from kg_pipeline.graph import build

    bundle = trial("甲乙课件", "甲乙字幕")
    bundle.append(dict(bundle[-2], chunk_id="chunk:ds:overlap"))
    rounds = {"甲乙课件": 0, "甲乙字幕": 0}

    def send(body, timeout):
        text = body["messages"][1]["content"]
        if text.startswith("{"):
            return judge(text)
        rounds[text] += 1
        number = (rounds[text] + 1) // 2 if text.endswith("课件") else rounds[text]
        rows = [edge("contains", text)] * 2 if number == 1 else []
        if text.endswith("课件"):
            rows += [edge("contrasts", text, 1, 0)] if number == 2 else [edge("contrasts", text)] * 2
            if number < 3:
                rows += [edge("prerequisite", text, number - 1, 2 - number)]
        return reply(dict(items=[item(n, text, "reference") for n in "甲乙"], relations=rows))

    graphs = build(bundle, CONFIG, vocabulary("甲", "乙"), tmp_path, send)["graphs"]
    rel, = of(graphs["ppt"], "Relation")
    assert rel["type"] == "contrasts" and len(rel["present_in_runs"]) == 3
    assert not of(graphs["sub"], "Relation")
    assert len(rel["evidence_ids"]) == 1
def test_unspoken_term_needs_unique_frozen_features_and_original_words(tmp_path):
    from kg_pipeline.graph import build

    ppt = "在有序表中比较中间元素，区间折半，直到命中或区间为空"
    sub = "这里只提到折半"
    from kg_pipeline.graph import Lexicon
    lex = Lexicon(**vocabulary("二分查找").model_dump(exclude={"features"}), features={
        "二分查找": {"required": ["有序表", "中间元素", "折半", "区间为空"],
                   "distinction": "有序区间每次减半，排除逐项检查"}})

    def send(body, timeout):
        text = body["messages"][1]["content"]
        if text.startswith("{"):
            assert "排除逐项检查" in text
            return judge(text)
        return reply(dict(items=[dict(item("折半", text), implicit=True)], relations=[]))

    graphs = build(trial(ppt, sub), CONFIG, lex, tmp_path, send)["graphs"]
    assert of(graphs["ppt"], "Concept")[0]["canonical_name"] == "二分查找"
    assert of(graphs["ppt"], "Mention")[0]["raw_name"] == "折半"
    assert graphs["sub"]["counts"]["K"] == 0
    assert graphs["sub"]["audit"]["excluded"][0]["reason"] == "unresolved_implicit"
def test_ambiguous_original_quarantined_and_missing_semantic_vote_blocks_graph(tmp_path):
    from kg_pipeline.graph import build
    from kg_pipeline.llm.storage import folder

    bundle = trial("甲甲", "乙")
    calls = 0

    def send(body, timeout):
        nonlocal calls
        text = body["messages"][1]["content"]
        if text.startswith("{"):
            calls += 1
            return judge(text, "unknown" if calls >= 3 else "support")
        value = item(text[0], text[0])
        if text == "甲甲" and calls == 0:
            calls = -1
        elif text == "甲甲":
            value["start"] = 1
        return reply(dict(items=[value], relations=[]))

    report = build(bundle, CONFIG, vocabulary("甲", "乙"), tmp_path, send)
    assert report["graphs"] == {} and report["status"] == "incomplete"
    assert report["jobs"][-1]["failures"]
    job = report["jobs"][0]["job_id"]
    failed, = [a for a in records(tmp_path / "runs", job) if a.get("error")]
    assert failed["error"] == "ambiguous_quote"
    assert failed["response_ref"] is None
    isolated = folder(tmp_path / "runs", job) / "rejected-1.json"
    assert json.loads(isolated.read_text("utf8"))["invalid_reason"] == "ambiguous_quote"
    assert len(replay(tmp_path / "runs", job)) == 6
def test_three_rounds_cannot_share_a_single_cached_file(tmp_path):
    from kg_pipeline.graph import build
    from kg_pipeline.llm.storage import folder

    def send(body, timeout):
        return reply(dict(items=[], relations=[]))

    lex = vocabulary("甲")
    report = build(trial(), CONFIG, lex, tmp_path, send)
    path = folder(tmp_path / "runs", report["jobs"][0]["job_id"]) / "state.json"
    state = json.loads(path.read_text("utf8"))
    state["attempts"][2]["response_ref"] = state["attempts"][0]["response_ref"]
    path.write_text(json.dumps(state), "utf8")
    with pytest.raises(ValueError, match="accepted attempt"):
        build(trial(), CONFIG, lex, tmp_path)
def test_stop_for_local_vectors_before_any_judgment_and_reuse_extraction(tmp_path):
    from pathlib import Path
    from kg_pipeline.graph import build

    bundle = trial()
    texts = []

    def send(body, timeout):
        text = body["messages"][1]["content"]
        texts.append(text)
        if text.startswith("{"):
            return judge(text)
        return reply(dict(items=[item(text[-1], text)], relations=[]))

    pending = build(bundle, CONFIG, None, tmp_path, send)
    assert pending["status"] == "needs_vectors" and len(texts) == 6
    assert json.loads(Path(pending["terms"]).read_text("utf8"))["names"] == ["乙", "甲"]
    result = build(bundle, CONFIG, vocabulary("甲", "乙"), tmp_path, send)
    assert result["status"] == "complete"
    assert texts.count("课件甲") == texts.count("字幕乙") == 3
def test_changed_clean_spelling_maps_to_original_and_not_to_another_source(tmp_path):
    from kg_pipeline.graph import build
    from kg_pipeline.preparation.segments import make_chunks

    bundle = trial("课件甲", "占位")
    offsets = {}
    for c in bundle[-2:]:
        if c["source_kind"] == "ppt":
            rows = [{"text": "课件甲", "page_no": 1}]
        else:
            rows = [dict(text="使用乙字", entry_id="1", start_ms=600, end_ms=1000),
                    dict(text="来标记", entry_id="2", start_ms=1000, end_ms=1500)]
        chunks, _ = make_chunks(rows, "ds", c["asset_id"], c["source_kind"], "v1", c["chapter_ids"],
            [dict(term="乙", variant="乙字", context=["使用"], block=[], reason="测试")])
        chunk, mapping = chunks[0]
        c.update(chunk)
        offsets[c["chunk_id"]] = mapping

    def send(body, timeout):
        text = body["messages"][1]["content"]
        if text.startswith("{"):
            assert "使用乙字来标记" in text and "课件" not in text
            return judge(text)
        return reply(dict(items=[] if text == "课件甲" else [item("乙", text)], relations=[]))

    result = build(bundle, CONFIG, vocabulary("乙"), tmp_path, send, offsets=offsets)
    proof, = of(result["graphs"]["sub"], "Evidence")
    assert proof["quote"] == "使用乙字来标记" and len(proof["time_refs"]) == 2
    assert of(result["graphs"]["sub"], "Mention")[0]["raw_name"] == "乙字"
def test_condition_groups_filter_rejected_quotes_and_explanations_need_two_verified_runs(tmp_path):
    from kg_pipeline.graph import build

    text = "甲用于乙有条件一。甲用于乙有条件二。甲用于乙有条件三。"
    quotes = [q for q in text.split("。") if q]
    seen = []

    def send(body, timeout):
        content = body["messages"][1]["content"]
        if content == "字幕乙":
            return reply(dict(items=[], relations=[]))
        if content == text:
            quote = quotes[len(seen)]
            seen.append(quote)
            return reply(dict(items=[item("甲", quote), item("乙", quote, "reference")],
                relations=[dict(edge(quote=quote), condition=quote[-1])]))
        obj = json.loads(content)
        if "condition" in obj["target"]:
            return judge(content, "support" if obj["target"]["condition"] == "一" else "contradict")
        chosen = next(ref for ref, q in obj["evidence"].items() if q == quotes[0])
        return reply(dict(verdict="support", evidence_ids=[chosen], reason="只有第一句解释了甲"))

    graph = build(trial(text), CONFIG, vocabulary("甲", "乙"), tmp_path, send)["graphs"]["ppt"]
    assert graph["counts"] == dict(K=0, R=2, V=2, E=1, with_reference=1)
    relation, = of(graph, "Relation")
    assert relation["conditions"] == ["一"] and len(relation["evidence_ids"]) == 1
    assert len({r["request_id"] for r in of(graph, "Request") if r["stage"] == "relation"}) == 9
    assert "insufficient_explanation_runs" in {r["reason"] for r in graph["audit"]["excluded"]}


def test_verified_subgroups_keep_supported_aliases_without_crossing_conflicting_pairs():
    from kg_pipeline.graph.names import freeze, normalize

    mentions = [(str(i), name, str(i)) for i, name in enumerate(["二分查找", "binary search", "折半查找", "二分法", "二分法检索"])]
    pairs = {str(i): tuple(sorted(map(normalize, names))) for i, names in enumerate([
        ("二分查找", "binary search"), ("二分查找", "折半查找"), ("binary search", "折半查找"),
        ("二分法", "折半查找"), ("二分法", "二分法检索"), ("二分法检索", "折半查找")])}
    verdicts = {k: "different" if k == "4" else "same" for k in pairs}
    old, _ = freeze("ds", mentions, pairs, verdicts, ["二分查找"])
    assert old["binarysearch"] != old["二分查找"]
    ids, conflicts = freeze("ds", mentions, pairs, verdicts, ["二分查找"], policy="verified-subgroups-2")
    assert ids["binarysearch"] == ids["折半查找"] == ids["二分查找"]
    assert ids["二分法"] != ids["二分法检索"]
    assert ids["二分法"] != ids["二分查找"]
    assert conflicts


def test_composite_terms_add_candidates_without_merging_before_judgment():
    from kg_pipeline.graph.names import candidates, freeze, Lexicon

    terms = ["alpha", "甲法", "alpha（甲法）"]
    mentions = [(str(i), term, str(i)) for i, term in enumerate(terms)]
    lexicon = Lexicon(model="local", revision="1", tokenizer="whole",
                      vectors={"alpha": [1., 0., 0.], "甲法": [0., 1., 0.], "alpha(甲法)": [0., 0., 1.]},
                      character_threshold=1.0, cosine_threshold=1.0)
    pairs, _ = candidates(mentions, lexicon, composite_names=True)
    assert len(pairs) == 2
    ids, _ = freeze("ds", mentions, pairs, dict.fromkeys(pairs, "uncertain"), policy="verified-subgroups-2")
    assert len(set(ids.values())) == 3


def test_role_explicit_judgment_keeps_order_and_requires_three_votes():
    from kg_pipeline.graph.judgments import relation_roles

    target = dict(head=["父类"], tail=["子类"], type="contains", condition="")
    assert relation_roles(target) == [dict(role="上位类别或整体", names=["父类"]),
                                      dict(role="下位类别或实际组成", names=["子类"])]
