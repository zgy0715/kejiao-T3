import json

import pytest

from kg_pipeline.graph import build
from kg_pipeline.graph.demo import example, synthetic
from kg_pipeline.research import analyze


@pytest.fixture(scope="module")
def partial(tmp_path_factory):
    bundle, cfg, lex = example()
    return build(bundle, cfg, lex, tmp_path_factory.mktemp("partial"), synthetic)["graphs"]


@pytest.mark.parametrize("producer", ["0.6.0", "0.7.0", "0.7.1", "0.7.2", "0.7.3"])
def test_reverify_earlier_research_package_without_rewriting(partial, tmp_path, producer):
    from kg_pipeline.llm.plan import digest
    from kg_pipeline.research.export import render, verify

    graphs = list(partial.values())
    report = dict(analyze(*graphs), version=producer)
    folder = tmp_path / digest(report)[:24]
    folder.mkdir()
    for name, content in render(graphs, report).items():
        (folder / name).write_bytes(content)
    assert verify(folder)["version"] == producer
    (folder / "types.svg").write_bytes(b"changed")
    with pytest.raises(ValueError, match="recalculation mismatch"):
        verify(folder)


def test_partial_fusion_preserves_roles_and_never_labels_a_gap(partial):
    report = analyze(partial["sub"], partial["ppt"])
    assert report["comparison"] is None and report["unavailable"] == "incomplete_coverage"
    assert len(report["nodes"]) == 2
    node, = [n for n in report["nodes"] if len(n["sources"]) == 2]
    assert node["role"] == "explained"
    assert [s["role"] for s in node["sources"]] == ["explained", "reference"]
    edge, = report["edges"]
    assert edge["state"] is None
    assert edge["sources"][0]["evidence_ids"]
    assert len(report["snapshot"]["provenance"]) == 3
    assert analyze(partial["ppt"])["unavailable"] == "missing_source"
    assert analyze(partial["ppt"], partial["sub"]) == report
    with pytest.raises(ValueError):
        analyze(partial["ppt"], partial["ppt"])
    with pytest.raises(ValueError):
        analyze(dict(partial["ppt"], counts={}))


@pytest.fixture(scope="module")
def pair(tmp_path_factory):
    from kg_pipeline.research.demo import graphs
    return graphs(tmp_path_factory.mktemp("complete"))


def test_comparable_pair_preserves_direction_conditions_and_rejections(pair):
    report = analyze(*pair)
    assert len(report["nodes"]) == 4 and len(report["edges"]) == 5
    assert report["unavailable"] is None
    by_type = {e["key"][1]: e for e in report["edges"]}
    assert by_type["contrasts"]["state"] == "shared"
    assert len(by_type["contrasts"]["sources"]) == 2
    assert {g["condition"] for s in by_type["contains"]["sources"] for g in s["groups"]} == {"入门", "进阶"}
    assert all("opposite_direction" in e["conflicts"] for e in report["edges"]
               if e["key"][1] == "prerequisite")
    assert {c["id"] for c in report["candidates"]} == set(report["comparison"]["raw_diff"])
    assert len(report["candidates"]) == 2
    applied, = [c for c in report["candidates"] if c["key"][1] == "applied_in"]
    assert applied["ppt_exclusions"] == ["insufficient"]
    assert len(report["stable_diff"]) == 1
    assert analyze(*reversed(pair)) == report


def test_hand_counted_metrics_and_stability(pair):
    report = analyze(*pair)
    metrics = report["comparison"]["metrics"]
    assert metrics["knowledge_jaccard"] == pytest.approx(1/3)
    assert metrics["edge_jaccard"] == 2/5
    assert metrics["subtitle_only_rate"] == 0.5
    assert metrics["cross_delta_pp"] == 0
    stats = report["statistics"]
    assert stats["ppt"]["counts"] == {"K": 2, "R": 1, "V": 3, "E": 3, "with_reference": 2}
    assert stats["sub"]["directed_out_mean"] == 0.75
    assert stats["ppt"]["stability"]["pairs"] == {"1-2": 1, "1-3": 1, "2-3": 1}
    assert stats["ppt"]["stability"]["frequency"] == {"1": 0, "2": 0, "3": 4}
    assert stats["candidate_types"]["applied_in"]["composition"] == 0.5
    assert stats["candidate_types"]["applied_in"]["within_type"] == 1
    assert stats["candidate_types"]["applied_in"]["unknown"]["count"] == 1
    assert stats["candidate_cross"]["denominator"] == 1


def test_scc_depth_is_longest_path_of_condensation_and_empty_is_not_zero():
    from kg_pipeline.research.metrics import structure
    assert structure(set(), set())["depth"] is None
    assert structure({"a"}, set())["depth"] == 0
    edges = {(a, "contains", b) for a, b in ["ab", "bc", "cb", "cd", "de", "ae"]}
    result = structure(set("abcde"), edges)
    assert result == {"depth": 3, "cyclic_components": 1, "cycle_nodes": 2}


def test_x01_page_context_never_crosses_asset_or_gap():
    from kg_pipeline.research.review import retrieve

    def chunk(asset, page, text):
        return dict(asset_id=asset, chunk_id=f"{asset}-{page}",
                    source_spans=[dict(page_no=page, original_text=text, start=0)])

    chunks = [chunk("x", 1, "别名"), chunk("x", 3, "乙"), chunk("y", 2, "乙")]
    assert retrieve(chunks, ["无"], ["果"])["reason"] == "no_candidate_pages"
    assert retrieve(chunks, ["甲", "别名"], ["乙"])["reason"] == "insufficient_coverage"
    chunks.append(chunk("x", 2, "乙"))
    hit = retrieve(chunks, ["甲", "别名"], ["乙"])
    assert hit["reason"] is None
    hits = retrieve([chunk("x", i, "甲乙") for i in range(1, 12)], ["甲"], ["乙"])
    assert len(hits["selected"]) == 8 and hits["truncated"] == 3
    assert len(hits["pages"]) == 9


def test_review_cli_estimate_approval_and_replay(pair, tmp_path, monkeypatch, capsys):
    from kg_pipeline.__main__ import main
    from kg_pipeline.research import cli
    from kg_pipeline.research.export import export

    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path))
    directory = export(tmp_path, pair, analyze(*pair))
    path = tmp_path / "review.local.json"
    cfg = reviewer().model_dump()
    cfg["endpoint"] = "https://example.invalid/review"
    path.write_text(json.dumps(cfg), "utf8")
    args = ["research", "review", str(directory), "--config", str(path)]
    calls = []

    def sender(config, *, key_name):
        assert key_name == "KG_REVIEW_API_KEY"
        def respond(body, timeout):
            calls.append(body)
            return cli.synthetic(body, timeout)
        return respond

    monkeypatch.setattr(cli, "online_sender", sender)
    assert main(args + ["--estimate"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["requests"] == 6 and plan["max_attempts"] == 18 and plan["max_cost_cny"]
    assert not (tmp_path / "runs/x01-results").exists()
    assert main(args + ["--online", "--job", "stale"]) == 2
    assert main(args + ["--online"]) == 2
    assert main(args + ["--job", plan["job_id"]]) == 2
    assert not calls
    online = args + ["--online", "--job", plan["job_id"]]
    assert main(online + ["--limit", "1"]) == 1
    assert len(calls) == 1
    assert main(online) == 0 and len(calls) == 6
    capsys.readouterr()
    assert main(args) == 0 and len(calls) == 6
    assert json.loads(capsys.readouterr().out)["summary"]["model_completed"] == 2


def reviewer(provider="independent"):
    from kg_pipeline.llm import Config
    return Config(account="review", provider=provider, model="synthetic-review",
                  input_token_cap=20000, input_cny_per_million="1", output_cny_per_million="1", budget_cny="1")


def answer(body, label, bad=False):
    text = body["messages"][1]["content"]
    assert "讲授" not in text and "课件" in text
    part = json.loads(text)["pages"][0]["parts"][0]
    citations = [dict(chunk_id="outside" if bad else part["chunk_id"], quote=part["text"])]
    result = dict(verdict=label, reason="测试", quotes=citations if label == "ppt_support_found" else [])
    return dict(usage=dict(prompt_tokens=10, completion_tokens=10),
                choices=[dict(finish_reason="stop", message=dict(content=json.dumps(result)))])


def test_x01_votes_foreign_quote_retry_and_replay_are_independent(pair, tmp_path):
    from kg_pipeline.research import review

    before = analyze(*pair)
    yes, no, unsure = "ppt_support_found", "ppt_support_not_found", "insufficient_evidence"
    labels = iter([yes, yes, no, yes, no, yes, unsure])
    calls = []

    def send(body, timeout):
        calls.append(1)
        return answer(body, next(labels), bad=len(calls) == 1)

    with pytest.raises(ValueError, match="provider"):
        review(*pair, data=tmp_path, config=reviewer("synthetic"), send=send)
    paused = review(*pair, data=tmp_path, config=reviewer(), send=send, limit=2)
    assert paused["summary"]["pending"] == 2
    done = review(*pair, data=tmp_path, config=reviewer(), send=send)
    assert done["summary"]["completed"] == 2 and len(calls) == 7
    assert {r["verdict"] for r in done["reviews"]} == {yes, unsure}
    assert len({r["request_id"] for r in done["records"] if r["record_type"] == "Request"}) == 6
    assert review(*pair, data=tmp_path, config=reviewer())["reviews"] == done["reviews"]
    assert analyze(*pair) == before


def test_failed_review_retains_other_candidate_and_retries_single_vote(pair, tmp_path):
    from kg_pipeline.research import review

    count = 0

    def send(body, timeout):
        nonlocal count
        count += 1
        return answer(body, "ppt_support_found", bad=count <= 3)

    result = review(*pair, data=tmp_path, config=reviewer(), send=send)
    assert result["summary"]["completed"] == result["summary"]["failed"] == 1
    rid, = result["job"]["failures"]
    done = review(*pair, data=tmp_path, config=reviewer(), send=send, request_id=rid)
    assert done["summary"]["completed"] == 2 and count == 9
    assert done["summary"]["not_found_cross"]["rate"] is None


def test_empty_graph_nulls_and_incompatible_run_not_eligible(tmp_path):
    bundle, cfg, lex = example()
    next(r for r in bundle if r["record_type"] == "Scope")["coverage"]["sub"] = "complete"

    def empty(body, timeout):
        return dict(usage=dict(prompt_tokens=20, completion_tokens=5), choices=[
            dict(finish_reason="stop", message=dict(content='{"items":[],"relations":[]}'))])

    pair = build(bundle, cfg, lex, tmp_path, empty)["graphs"]
    report = analyze(*pair.values())
    assert all(value is None for value in report["comparison"]["metrics"].values())
    assert report["statistics"]["ppt"]["edges_per_node"] is None
    other = build(bundle, cfg.model_copy(update={"group": 2}), lex, tmp_path, empty)["graphs"]
    assert analyze(pair["ppt"], other["sub"])["unavailable"] == "experiment_mismatch"


@pytest.mark.parametrize("version", ["graph-2", "graph-3"])
def test_recount_preserves_selected_prompt_and_direction_rules(tmp_path, version):
    from kg_pipeline.research import recount

    bundle, cfg, lex = example()
    next(r for r in bundle if r["record_type"] == "Scope")["coverage"]["sub"] = "complete"
    cfg = cfg.model_copy(update={"prompt_version": version})
    seen = []

    def send(body, timeout):
        system, user = body["messages"]
        content = user["content"]
        if content.startswith("{") and "condition" in json.loads(content)["target"]:
            seen.append(system["content"])
        if not content.startswith("[1]"):
            return synthetic(body, timeout)
        response = synthetic(dict(messages=[system, dict(content=content[3:])]), timeout)
        message = response["choices"][0]["message"]
        obj = json.loads(message["content"])
        for item in obj["items"] + obj["relations"]:
            item.pop("quote")
            item.update(first=1, last=1)
        message["content"] = json.dumps(obj)
        return response

    pair = build(bundle, cfg, lex, tmp_path, send, relation_prompt="direction-2")["graphs"]
    assert len(pair) == 2
    original = build(bundle, cfg, lex, tmp_path, send)["graphs"]
    assert analyze(pair["ppt"], original["sub"])["unavailable"] == "experiment_mismatch"
    seen.clear()
    result = recount(*pair.values(), data=tmp_path, config=cfg, round_no=1, send=send)
    assert result["status"] == "complete"
    assert len(seen) == 3 and all("特殊情况" in prompt for prompt in seen)


def test_chapter_recounts_use_original_rounds_and_require_new_judgments(tmp_path):
    from kg_pipeline.research import recount
    from kg_pipeline.graph import Lexicon

    bundle, cfg, _ = example()
    next(r for r in bundle if r["record_type"] == "Scope")["coverage"]["sub"] = "complete"
    chunks = bundle[-2:]
    for c in chunks:
        for i in (1, 2):
            row = c if i == 1 else dict(c, chunk_id=c["chunk_id"] + "b", chapter_ids=["chapter:ds:2"])
            text = f'{c["source_kind"]}甲包含乙{i}'
            row.update(text=text, source_spans=[dict(c["source_spans"][0], original_text=text, end=len(text))])
            if i == 2:
                position = {"page_no": 2} if c["source_kind"] == "ppt" else {
                    "entry_id": "2", "start_ms": 1200, "end_ms": 1700}
                row["source_spans"][0].update(position)
                bundle.append(row)
    seen = {}

    def send(body, timeout):
        text = body["messages"][1]["content"]
        if text.startswith("{"):
            obj = json.loads(text)
            result = dict(verdict="support", reason="示例", evidence_ids=list(obj["evidence"]))
        else:
            seen[text] = seen.get(text, 0) + 1
            edges = [dict(head=0, tail=1, type="contains", condition="", basis="组成", quote=text)]
            result = dict(items=[dict(name=n, quote=text, details=[], role="reference") for n in "甲乙"],
                          relations=edges if seen[text] == int(text[-1]) else [])
        return dict(usage=dict(prompt_tokens=20, completion_tokens=5), choices=[
            dict(finish_reason="stop", message=dict(content=json.dumps(result)))])

    lex = Lexicon(model="fixture", revision="1", tokenizer="whole", vectors={"甲": [1, 0], "乙": [0, 1]})
    pair = build(bundle, cfg, lex, tmp_path, send)["graphs"]
    assert analyze(*pair.values())["statistics"]["shared"] == 1
    for chapter in ("chapter:ds:1", "chapter:ds:2"):
        subset = recount(*pair.values(), data=tmp_path, config=cfg, chapter=chapter, send=send)
        assert subset["statistics"]["shared"] == 0
        assert subset["scope_id"] != "scope:ds:1"
    single = recount(*pair.values(), data=tmp_path, config=cfg, round_no=1)
    assert single["status"] == "pending" and "statistics" not in single
    single = recount(*pair.values(), data=tmp_path, config=cfg, round_no=1, send=send)
    assert single["statistics"]["shared"] == 1
    assert all(n == 3 for n in seen.values())
    surface = recount(*pair.values(), data=tmp_path, config=cfg, surface=True, send=send)
    assert surface["statistics"]["shared"] == 1
    assert surface["scope_id"] != single["scope_id"]


def test_alias_redirect_is_applied_without_cross_source_vote_addition(tmp_path):
    from kg_pipeline.graph.demo import SUB

    bundle, cfg, lex = example()
    old = bundle[-1]
    changed = SUB.replace("标记法", "贴签法")
    old.update(text=changed)
    old["source_spans"][0].update(original_text=changed, end=len(changed))
    next(r for r in bundle if r["record_type"] == "Scope")["coverage"]["sub"] = "complete"

    def send(body, timeout):
        text = body["messages"][1]["content"]
        if text != changed:
            return synthetic(body, timeout)
        response = synthetic(dict(body, messages=[{}, {"content": SUB}]), timeout)
        msg = response["choices"][0]["message"]
        msg["content"] = json.dumps(json.loads(msg["content"]), ensure_ascii=False).replace("标记法", "贴签法")
        return response

    report = analyze(*build(bundle, cfg, lex, tmp_path, send)["graphs"].values())
    assert len(report["nodes"]) == 2
    node, = [n for n in report["nodes"] if len(n["sources"]) == 2]
    assert set(node["names"]) == {"标记法", "贴签法"}
    assert all(len(s["present_in_runs"]) == 3 for s in node["sources"])
    assert report["candidates"][0]["key"][0] == node["id"]


def test_quality_and_fixed_seed_sampling_are_separate_from_comparison(pair):
    report = analyze(*pair)
    quality = report["statistics"]["ppt"]["quality"]
    assert quality["planned_chunks"] == quality["completed_chunks"] == 1
    assert quality["independent_receipts_rate"] == 1
    assert quality["semantic_pass"] == 3
    assert quality["scope_only"] == 0
    assert quality["accounting"]["attempts"] == 21
    sample = report["inspection"]
    assert sample["purpose"] == "development_only"
    assert len(sample["ppt"]) == len(sample["sub"]) == 4
    assert len(sample["candidates"]) == 2
    assert all(x["evidence_ids"] for x in sample["ppt"])


def test_nested_alias_does_not_count_as_two_endpoints():
    from kg_pipeline.research.review import retrieve

    chunk = dict(asset_id="deck", chunk_id="part", source_spans=[
        dict(page_no=1, original_text="这里只说明二叉树。", start=0)])
    assert retrieve([chunk], ["树"], ["二叉树"])["reason"] == "insufficient_coverage"
    chunk["source_spans"][0]["original_text"] = "树包括二叉树。"
    assert retrieve([chunk], ["树"], ["二叉树"])["reason"] is None
