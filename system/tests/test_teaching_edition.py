"""Generated teaching content is source-bound and strictly judged before local publication."""

import json

from kg_pipeline.llm import Config
from kg_pipeline.portal.release import read
from kg_pipeline.portal.lecture import highlight_spans
from kg_pipeline.teaching.edition import _condition_covered, build_edition, eligible_targets, publish_edition
from test_lecture_map import install_layout
from test_web_release import client, sample


def test_teaching_edition_replays_three_independent_judgments_and_presents_citations(client, tmp_path):
    meta, _, edge, proof, _, _ = install_layout(client, tmp_path)
    bundle = read(tmp_path / "releases", meta["release_id"])
    targets = eligible_targets(bundle)
    key = next(key for key,row in targets.items() if row["owner_id"] == edge["id"] and row["source"] == "ppt")
    calls = []

    def send(body, timeout):
        user = json.loads(body["messages"][1]["content"])
        calls.append(user)
        ref, quote = next(iter(user["evidence"].items()))
        if "claim" in user["target"]:
            result = dict(verdict="contradict" if user["target"]["claim"] == "错误解释" else "support",
                          evidence_ids=[ref], reason="样例核验")
        else:
            result = dict(facts=[dict(section="relation",text="合格解释",evidence=[dict(id=ref,highlight=quote)],conditions=[]),
                                 dict(section="relation",text="错误解释",evidence=[dict(id=ref,highlight=quote)],conditions=[])])
        return dict(usage=dict(prompt_tokens=50,completion_tokens=20),
                    choices=[dict(finish_reason="stop",message=dict(content=json.dumps(result)))])

    cfg = Config(account="teaching-test",provider="fixture",model="fixture",input_token_cap=30000,
                 max_tokens=300,retries=0,input_cny_per_million="1",output_cny_per_million="1",budget_cny="1")
    edition = build_edition(tmp_path,bundle,[key],cfg,send)
    assert len(calls) == 7  # one draft plus three independent judgments for each of two facts
    assert [f["text"] for f in edition["facts"]] == ["合格解释"]
    publish_edition(tmp_path,bundle,edition)
    assert build_edition(tmp_path,bundle,[key],cfg) == edition and len(calls) == 7
    result = client.get("/api/lecture-reading",query_string={"relation_id":edge["id"]}).json
    fact, = result["teaching"]["facts"]
    assert fact["text"] == "合格解释" and fact["source"] == "ppt"
    item = result["items"][fact["citations"][0]["proof_index"]]
    assert item["evidence_id"] == proof["evidence_id"] and item["original_spans"] == proof["original_spans"]
    other = client.get("/api/lecture-reading",query_string={"relation_id":edge["id"],"view":"sub"}).json
    assert other["teaching"]["facts"] == []


def test_shared_original_passage_cannot_transfer_a_different_relation_condition():
    target = dict(kind="relation", condition="若左子树非空", evidence={"e1": "若左子树非空，左侧较小。若右子树非空，右侧较大。"})
    assert _condition_covered(target, {"citations": [{"highlight": "若左子树非空，左侧较小。"}]})
    assert not _condition_covered(target, {"citations": [{"highlight": "若右子树非空，右侧较大。"}]})


def test_fact_highlight_is_projected_to_original_subtitle_characters_across_entries():
    proof = dict(quote="先比较再查找", original_spans=[dict(entry_id="1", start=3, end=6),
                                                      dict(entry_id="2", start=7, end=10)])
    assert highlight_spans(proof, "较再查") == [dict(entry_id="1", start=5, end=6),
                                                dict(entry_id="2", start=7, end=9)]
