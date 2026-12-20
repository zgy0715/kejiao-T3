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
