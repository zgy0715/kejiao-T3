import json

import pytest

from kg_pipeline.graph import Lexicon, build
from kg_pipeline.graph.structured import prepare_structured_input
from test_graph6 import CONFIG, _reply, make_materials
from test_frozen import freeze


def test_historical_projection_preserves_three_votes_and_replays_original_receipts(tmp_path):
    from kg_pipeline.research.retrospective import historical_projection
    from kg_pipeline.llm.storage import folder, load, save

    text = "标记法用于记录表。"
    root, bundle, offsets, report = make_materials(tmp_path, text, text)
    structured = prepare_structured_input(bundle, offsets, report, root)
    config = CONFIG.model_copy(update={"prompt_version": "graph-6.10", "experiment": "historical-fixture"})
    lexicon = Lexicon(model="fixture", revision="1", tokenizer="whole",
                      vectors={"标记法": [1.0, 0.0], "记录表": [0.0, 1.0]})
    calls = []

    def send(body, timeout):
        calls.append(body)
        content = json.loads(body["messages"][1]["content"])
        if "units" not in content:
            payload = dict(verdict="support", reason="合成原文支持", evidence_ids=list(content["evidence"]))
        elif "恰好七个值" in body["messages"][0]["content"]:
            payload = dict(items=[["M1", "标记法", "T1"], ["M2", "记录表", "T1"]],
                           relations=[["M1", "applied_in", "M2", "T1", "", "positive", []]],
                           pair_relations=[], no_relation=[])
        else:
            payload = dict(items=[], relations=[], object_reviews=[])
        return _reply(payload) | {"id": f"fixture-receipt-{len(calls)}"}

    data = tmp_path / "output"
    graphs = build(bundle, config, lexicon, data, send, offsets=offsets,
                   structured=structured, relation_prompt="direction-6")["graphs"]
    chunks = [r["chunk_id"] for r in bundle if r["record_type"] == "Chunk"]
    count = len(calls)
    result = historical_projection(*graphs.values(), selected_chunks=chunks, data=data)
    assert result["status"] == "diagnostic"
    assert result["extraction_requests"] == 12
    assert result["judgment_requests_reusable"] == 6
    assert result["judgment_requests_pending"] == 0
    assert len(calls) == count
    for source in result["sources"].values():
        assert source["counts"] == dict(K=0, R=2, V=2, E=1)
        receipt, = source["judgments"]["relation"]["reusable"]
        assert len(set(receipt["request_ids"])) == len(set(receipt["accepted_attempt_ids"])) == 3
        assert len(set(receipt["provider_request_ids"])) == 3
        assert len(receipt["present_in_runs"]) == 3

    with pytest.raises(ValueError, match="selection"):
        historical_projection(*graphs.values(), selected_chunks=chunks + chunks[:1], data=data)

    # A changed original response cannot enter a derived research receipt.
    job_id = graphs["ppt"]["audit"]["judgments"]["relation"]["job_id"]
    directory = folder(data / "runs", job_id)
    state = load(directory / "state.json")
    accepted = next(iter(state["requests"].values()))["accepted_attempt_id"]
    attempt = next(row for row in state["attempts"] if row["attempt_id"] == accepted)
    response_file = directory / attempt["response_ref"]
    save(response_file, {"verdict": "insufficient", "reason": "changed", "evidence_ids": []})
    with pytest.raises(ValueError, match="checksum"):
        historical_projection(*graphs.values(), selected_chunks=chunks, data=data)


def test_frozen_historical_alias_labels_do_not_add_outside_evidence(tmp_path, monkeypatch, capsys):
    from pptx import Presentation
    from kg_pipeline.__main__ import main
    from kg_pipeline.preparation.structured.audit import audit_structure
    from kg_pipeline.research.retrospective import historical_projection

    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "ppt").mkdir()
    (tmp_path / "sub").mkdir()
    deck = Presentation()
    for text in ("标记法是给记录表分配标记的方法。", "贴签法。"):
        deck.slides.add_slide(deck.slide_layouts[6]).shapes.add_textbox(0, 0, 1000, 1000).text = text
    deck.save(tmp_path / "ppt/lesson.pptx")
    (tmp_path / "sub/lesson.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n标记法是给记录表分配标记的方法。", "utf8")
    manifest = tmp_path / "data/manifests/prepare.local.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps(dict(courses=dict(ds=dict(slides="ppt", subtitles="sub",
        decks={"lesson.pptx": "one"}, lectures={"lesson.srt": [dict(first=1, chapter="one",
        pages=[["lesson.pptx", 1, 2]], basis="fixture", trial=False)]})))), "utf8")
    assert main(["prepare", "--root", str(tmp_path)]) == 0
    capsys.readouterr()
    assert main(["audit-chapter", "--course", "ds", "--chapter", "one", "--root", str(tmp_path)]) == 0
    audit = json.loads(capsys.readouterr().out)
    scope = dict(course="ds", chapter="one", dataset_version=audit["dataset_version"],
                 segments=[audit["lectures"][0]["segments"][0]["segment_id"]], purpose="experiment",
                 coverage={"ppt": "complete", "sub": "complete"}, confirmed=True,
                 checked_on="2026-12-31", basis="synthetic", development_overlap=True)
    bundle, offsets = freeze(tmp_path, scope)
    report = audit_structure(tmp_path, manifest)
    structured = prepare_structured_input(bundle, offsets, report, tmp_path)
    config = CONFIG.model_copy(update={"prompt_version": "graph-6.10", "experiment": "historical-alias-fixture"})
    lexicon = Lexicon(model="fixture", revision="1", tokenizer="whole", aliases={"标记法": ["贴签法"]},
                      vectors={"标记法": [1.0, 0.0], "贴签法": [1.0, 0.0]})
    calls = []

    def send(body, timeout):
        calls.append(body)
        content = json.loads(body["messages"][1]["content"])
        if "units" not in content:
            payload = dict(verdict="same" if "pair" in content["target"] else "support",
                           reason="合成原文", evidence_ids=list(content["evidence"]))
        else:
            name = "贴签法" if "贴签法" in content["units"][0]["text"] else "标记法"
            if "恰好七个值" in body["messages"][0]["content"]:
                payload = dict(items=[["M1", name, "T1"]], relations=[], pair_relations=[], no_relation=[])
            else:
                payload = dict(items=[dict(id="M1", name=name, role="explained" if name == "标记法" else "reference",
                                           name_evidence=["T1"], primary_explanation=["T1"] if name == "标记法" else [],
                                           details=[], missing=[])], relations=[], object_reviews=[])
        return _reply(payload) | {"id": f"fixture-alias-{len(calls)}"}

    data = tmp_path / "output"
    graphs = build(bundle, config, lexicon, data, send, offsets=offsets,
                   structured=structured, relation_prompt="direction-6")["graphs"]
    selected = [row["chunk_id"] for row in bundle if row["record_type"] == "Chunk" and "贴签法" not in row["text"]]
    strict = historical_projection(*graphs.values(), selected_chunks=selected, data=data)
    pending, = strict["sources"]["ppt"]["judgments"]["explanation"]["pending"]
    assert pending["input"]["target"]["names"] == ["标记法"]
    assert {row["evidence_id"] for row in pending["selected_evidence_runs"]} == set(pending["input"]["evidence"])

    result = historical_projection(*graphs.values(), selected_chunks=selected, data=data, frozen_names=True)
    assert result["name_scope"] == "historical_chapter"
    assert result["judgment_requests_pending"] == 0
    receipt, = result["sources"]["ppt"]["judgments"]["explanation"]["reusable"]
    assert set(receipt["evidence_ids"]) <= set(pending["input"]["evidence"])
