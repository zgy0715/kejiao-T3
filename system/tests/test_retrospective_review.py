from hashlib import sha256
import json

import pytest

from kg_pipeline.contracts import stable_id
from kg_pipeline.llm import Config
from kg_pipeline.llm.plan import digest


@pytest.fixture
def study(tmp_path):
    def chunk(page, text):
        return dict(record_type="Chunk", schema_version="1.0", course_id="ds",
                    dataset_version="test", source_kind="ppt", chapter_ids=["chapter:ds:ch04"],
                    asset_id="asset:ds:ppt", chunk_id=f"chunk:ds:p{page}", text=text,
                    source_spans=[dict(page_no=page, start=0, end=len(text), original_text=text)])

    graph = dict(records=[chunk(1, "有序时甲包含乙。"), chunk(2, "丙的介绍。"),
                          chunk(3, "丙包含丁。"), dict(record_type="GraphSnapshot", snapshot_id="snapshot:ds:ppt")])
    path = tmp_path / "ppt.json"
    path.write_text(json.dumps(graph, ensure_ascii=False), encoding="utf8")
    scope = dict(protocol="retrospective-strata-1", course="ds", chapters=["ch04"],
                 controls=dict(provider="original"), selected_chunks={"ch04": 3})
    sid = stable_id("scope", "ds", ["retrospective-strata-1", scope])
    scope["study_scope_id"] = sid
    projections = {"ch04": dict(status="retrospective_chapter_complete", study_scope_id=sid,
        judgment_requests_pending=0, sources=dict(ppt=dict(snapshot_id="snapshot:ds:ppt",
            chunks=["chunk:ds:p1", "chunk:ds:p2"]), sub=dict(chunks=["chunk:ds:s1"])),
        source_files=dict(ppt=dict(path=str(path), sha256=sha256(path.read_bytes()).hexdigest())))}
    cid = stable_id("comparison", "ds", ["retrospective-strata-1", sid,
                    {chapter: digest(value) for chapter, value in projections.items()}])
    nodes = {f"concept:ds:{i}": dict(names=[name], primary_chapter="chapter:ds:ch04",
                                    chapters=["chapter:ds:ch04"]) for i, name in enumerate("甲乙丙丁戊己")}
    candidates, edges = [], []
    for i, conditions in ((0, ["有序", "无序"]), (2, [""]), (4, [""])):
        key = [f"concept:ds:{i}", "contains", f"concept:ds:{i+1}"]
        eid = f"evidence:ds:sub{i}"
        groups = [dict(source="sub", condition=c, chapter="ch04", evidence_ids=[eid]) for c in conditions]
        edges.append(dict(key=key, state="subtitle_only_candidate", groups=groups))
        candidates.append(dict(id=stable_id("relation", "ds", [cid, "subtitle_candidate", key]), key=key,
                               evidence_ids=[eid], occurrence_chapters=["ch04"], cross_chapter=False,
                               primary_chapters=["chapter:ds:ch04"]*2))
    return dict(status="retrospective_selected_materials_complete", protocol="retrospective-strata-1",
                pending_semantic_requests=0, comparison_id=cid, study_scope=scope,
                candidates=candidates, nodes=nodes, edges=edges), projections


def config(provider="independent"):
    return Config(account="retro-review", experiment="x01-test", provider=provider, model="test-review",
                  input_token_cap=10000, max_tokens=500, input_cny_per_million="1",
                  output_cny_per_million="1", budget_cny="1")


def test_retrospective_scope_uses_only_frozen_pages_and_an_independent_provider(study):
    from kg_pipeline.research.retrospective_review import prepare_review

    report, projections = study
    with pytest.raises(ValueError, match="provider"):
        prepare_review(report, projections, config("original"))
    prepared = prepare_review(report, projections, config())
    assert len(prepared.plan.tasks) == 3
    assert [prepared.searches[row["id"]]["reason"] for row in report["candidates"]] == [
        None, "insufficient_coverage", "no_candidate_pages"]
    assert set(prepared.plan.metadata["objects"]) == {report["candidates"][0]["id"]}
    assert "丙包含丁" not in prepared.plan.tasks[0].body["messages"][1]["content"]
    projections["ch04"]["sources"]["ppt"]["chunks"].append("chunk:ds:p3")
    with pytest.raises(ValueError, match="comparison"):
        prepare_review(report, projections, config())


@pytest.mark.parametrize(("second_index", "expected"), [(0, "ppt_support_found"), (1, "insufficient_evidence")])
def test_retrospective_three_votes_bind_support_to_the_same_condition(study, tmp_path, second_index, expected):
    from kg_pipeline.llm import execute
    from kg_pipeline.research.retrospective_review import prepare_review, review_result

    report, projections = study
    prepared = prepare_review(report, projections, config())
    root = tmp_path / "runs"
    before = digest(report)
    cid = report["candidates"][0]["id"]
    assert review_result(prepared, root)["summary"]["pending"] == 1
    responses = iter([(0, "missing"), (0, "chunk:ds:p1"), (second_index, "chunk:ds:p1"), (None, None)])
    calls = []

    def send(body, timeout):
        condition, chunk_id = next(responses)
        calls.append(chunk_id)
        quotes = [] if condition is None else [dict(chunk_id=chunk_id, quote="有序时甲包含乙。",
                                                     condition_index=condition)]
        result = dict(verdict="ppt_support_not_found" if condition is None else "ppt_support_found",
                      reason="测试判定", quotes=quotes)
        return dict(id=f"independent-receipt-{len(calls)}", usage=dict(prompt_tokens=20, completion_tokens=15),
                    choices=[dict(finish_reason="stop", message=dict(content=json.dumps(result)))])

    execute(prepared.plan, root, send, limit=1)
    assert review_result(prepared, root)["summary"]["pending"] == 1
    job = execute(prepared.plan, root, send)
    result = review_result(prepared, root)
    row = next(r for r in result["reviews"] if r["candidate_id"] == cid)
    assert job["accepted"] == 3 and job["attempts"] == 4 and job["first_pass"] == 2
    assert row["verdict"] == expected
    assert row["matched_conditions"] == ([prepared.plan.metadata["objects"][cid]["conditions"][0]]
                                         if second_index == 0 else [])
    assert len({v["provider_request_id"] for v in row["votes"]}) == 3
    assert result["summary"]["completed"] == 3 and result["summary"]["model_completed"] == 1
    assert review_result(prepared, root) == result and digest(report) == before
    assert execute(prepared.plan, root, send)["accepted"] == 3 and len(calls) == 4
