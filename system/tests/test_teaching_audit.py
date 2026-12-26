import json

import pytest

from kg_pipeline.graph import build
from kg_pipeline.graph.demo import example, synthetic
from kg_pipeline.research import analyze
from kg_pipeline.research.export import export
from kg_pipeline.teaching import audit_teaching


@pytest.fixture(scope="module")
def package(tmp_path_factory):
    root = tmp_path_factory.mktemp("audit-input")
    bundle, cfg, lex = example()
    graphs = list(build(bundle, cfg, lex, root, synthetic)["graphs"].values())
    return export(root, graphs, analyze(*graphs))


def test_explanation_consensus_stays_in_its_source_even_with_aliases(package):
    report = audit_teaching(package)
    ppt, sub = sorted((r for r in report["concepts"] if "标记法" in r["names"]),
                      key=lambda r: r["source"])
    assert ppt["concept_id"] == sub["concept_id"]
    assert ppt["role"] == "explained"
    assert ppt["extraction_rounds"] == ppt["consensus_rounds"] == [1, 2, 3]
    assert ppt["votes"] == ["support"] * 3
    assert sub["role"] == "reference"
    assert sub["votes"] == sub["consensus_rounds"] == sub["extraction_rounds"] == []
    assert sub["gaps"] == ["reference_only"]


INTRO = "层级结构满足如下条件："
FULL = INTRO + "\n① 只有一个根。\n② 子结构也满足这些条件。"


@pytest.fixture(scope="module")
def truncated(tmp_path_factory):
    root = tmp_path_factory.mktemp("list-input")
    bundle, cfg, lex = example()
    bundle[-2]["text"] = FULL
    bundle[-2]["source_spans"][0].update(original_text=FULL, end=len(FULL))
    quotes = iter([INTRO, FULL, INTRO])

    def reply(body, timeout):
        text = body["messages"][1]["content"]
        if text == FULL:
            result = dict(items=[dict(name="层级结构", role="explained", quote=next(quotes),
                                      details=[])], relations=[])
        elif text.startswith("{"):
            evidence = json.loads(text)["evidence"]
            result = dict(verdict="support", reason="完整条件",
                          evidence_ids=[k for k, v in evidence.items() if v == FULL])
        else:
            result = dict(items=[], relations=[])
        return dict(usage=dict(prompt_tokens=50, completion_tokens=20),
                    choices=[dict(finish_reason="stop", message=dict(content=json.dumps(result)))])

    lex = lex.model_copy(update=dict(aliases={}, vectors={"层级结构": [1, 0]}))
    graph = build(bundle, cfg, lex, root, reply)["graphs"]["ppt"]
    return export(root, [graph], analyze(graph))


def test_three_support_votes_for_one_complete_round_do_not_create_a_card(truncated):
    row, = audit_teaching(truncated)["concepts"]
    assert row["role"] == "excluded"
    assert row["votes"] == ["support"] * 3
    assert row["consensus_rounds"] == [2]
    assert "insufficient_explanation_runs" in row["gaps"]
    assert {q["quote"]: q["rounds"] for q in row["excerpts"]} == {INTRO: [1, 3], FULL: [2]}


def test_supplement_is_localized_without_adding_votes_or_rewriting_inputs(truncated):
    before = {f: f.read_bytes() for f in truncated.iterdir()}
    report = audit_teaching(truncated)
    row, = report["concepts"]
    fragment, = [q for q in row["excerpts"] if q["quote"] == INTRO]
    assert fragment["issues"] == ["list_truncated"]
    assert fragment["candidate"]["quote"] == FULL
    assert fragment["candidate"]["status"] == "pending_review"
    assert fragment["candidate"]["original_spans"][0]["end"] == len(FULL)
    assert not fragment["consensus"]
    assert row["consensus_rounds"] == [2]
    assert report["summary"]["candidate_excerpts"] == 1
    assert report["summary"]["explanation_groups"] == 1
    assert report["summary"]["published_explanations"] == 0
    assert {f: f.read_bytes() for f in truncated.iterdir()} == before


def test_card_advice_only_uses_verified_source_quotes_and_is_repeatable(package):
    report = audit_teaching(package)
    assert report == audit_teaching(package)
    assert report["summary"]["cards"] == 2
    assert report["summary"]["blocks"] == 2
    assert report["coverage"]["sub"] == "partial"
    ppt, = [c for c in report["cards"] if "标记法" in c["names"]]
    item, = ppt["reading"]
    assert item["block_id"] == ppt["original_summary"]
    assert item["source"] == "ppt"
    assert "标签" in item["text"]
    assert item["roles"]
    assert item["original_spans"][0]["page_no"] > 0
    assert audit_teaching(package)["snapshot_id"].startswith("snapshot:")


def test_cli_reports_only_verified_packages_and_does_not_publish(package, tmp_path, monkeypatch, capsys):
    from shutil import copytree
    from kg_pipeline.__main__ import main

    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path))
    copy = copytree(package, tmp_path / package.name)
    assert main(["audit-teaching", str(copy)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["policy"] == "teaching-audit-1"
    assert result["summary"]["reviewed_groups"] == 3
    assert result["sources"]["ppt"]["explanation_groups"] == 1
    assert result["sources"]["sub"]["published_explanations"] == 1
    assert result["sources"]["ppt"]["snapshot_id"].startswith("snapshot:")
    assert not (tmp_path / "releases").exists()
    (copy / "analysis.json").write_text("{}", encoding="utf8")
    assert main(["audit-teaching", str(copy)]) == 2
    assert not capsys.readouterr().out
