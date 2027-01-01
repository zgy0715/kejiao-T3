import json
from pathlib import Path

import pytest

from app import create_app
from kg_pipeline.__main__ import main
from kg_pipeline.config import Settings


@pytest.fixture
def sample(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path))
    assert main(["research", "demo"]) == 0
    result = json.loads(capsys.readouterr().out)
    return ["publish", result["directory"], "--review", result["review"]]


def test_publish_rejects_changed_tables_and_preserves_current(sample, capsys):
    assert main(sample) == 0
    release = json.loads(capsys.readouterr().out)
    assert release["purpose"] == "trial"
    assert len(release["snapshot_ids"]) == 3
    assert len(release["review_ids"]) == 2
    (Path(sample[1]) / "metrics.csv").write_text("changed", "utf8")
    assert main(sample) == 2
    assert main(["releases"]) == 0
    assert json.loads(capsys.readouterr().out) == [release]


@pytest.fixture
def client(sample, tmp_path, capsys):
    assert main(sample) == 0
    capsys.readouterr()
    return create_app(Settings(tmp_path)).test_client()


def test_trial_notes_are_scoped_to_a_release_and_known_edges(client, tmp_path):
    (meta,) = client.get("/api/meta").json["courses"]
    graph = client.get("/api/graph").json
    assert meta["chunk_count"] > 0
    rid = meta["release_id"]
    edge = graph["edges"][0]["id"]
    path = tmp_path / "indexes" / "trial-notes.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"release_id": rid, "notes": {edge: "核对方向"}}), "utf8")
    assert client.get("/api/meta?history=1").json["courses"][0]["trial_notes"] == {edge: "核对方向"}
    assert client.get("/api/graph").json == graph
    path.write_text(json.dumps({"release_id": "other", "notes": {edge: "核对方向"}}), "utf8")
    assert client.get("/api/meta").json["courses"][0]["trial_notes"] == {}
    path.write_text(json.dumps({"releases": {rid: {edge: "核对方向"}, "older": {edge: "历史记录"}}}), "utf8")
    assert client.get("/api/meta").json["courses"][0]["trial_notes"] == {edge: "核对方向"}
    assert client.get("/api/graph").json == graph
    path.write_text(json.dumps({"release_id": rid, "notes": {"missing": "stale"}}), "utf8")
    assert client.get("/api/meta").status_code == 409


def test_trial_notes_refresh_after_same_size_atomic_replacement(client, tmp_path):
    import os

    meta, = client.get("/api/meta").json["courses"]
    edge = client.get("/api/graph").json["edges"][0]["id"]
    path = tmp_path / "indexes" / "trial-notes.json"
    path.parent.mkdir(exist_ok=True)
    first = {"release_id": meta["release_id"], "notes": {edge: "方向待核"}}
    path.write_text(json.dumps(first, ensure_ascii=False), "utf8")
    assert client.get("/api/meta").json["courses"][0]["trial_notes"][edge] == "方向待核"
    stat = path.stat()
    first["notes"][edge] = "条件待核"
    replacement = path.with_suffix(".new")
    replacement.write_text(json.dumps(first, ensure_ascii=False), "utf8")
    os.utime(replacement, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert replacement.stat().st_size == stat.st_size
    os.replace(replacement, path)
    assert client.get("/api/meta").json["courses"][0]["trial_notes"][edge] == "条件待核"


def test_learning_release_keeps_local_relationship_review_notes(client, tmp_path):
    from kg_pipeline.portal.http import metadata
    from kg_pipeline.portal.release import read

    current, = client.get("/api/meta").json["courses"]
    rid = current["release_id"]
    bundle = read(tmp_path / "releases", rid)
    edge = bundle["report"]["edges"][0]["id"]
    path = tmp_path / "indexes" / "trial-notes.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"releases": {rid: {edge: "核对方向"}}}), "utf8")
    bundle["release"]["purpose"] = "learning"
    assert metadata(bundle, tmp_path)["trial_notes"] == {edge: "核对方向"}
    bundle["release"]["purpose"] = "experiment"
    assert metadata(bundle, tmp_path)["trial_notes"] == {}


def test_online_question_is_opt_in_budgeted_and_verifies_each_fact(client, tmp_path):
    from kg_pipeline.llm import Config
    from kg_pipeline.portal.model_question import QuestionService

    (meta,) = client.get("/api/meta").json["courses"]
    node = next(n for n in client.get("/api/graph").json["nodes"] if n["explained"])
    sent = []
    def sender(body, timeout):
        payload = json.loads(body["messages"][1]["content"])
        sent.append(payload)
        response = (dict(supported=[True]) if "facts" in payload
                    else dict(facts=[dict(text="原文所述概念", evidence_ids=[payload["citations"][0]["evidence_id"]])],
                              partial=False))
        return dict(usage=dict(prompt_tokens=50, completion_tokens=20),
                    choices=[dict(finish_reason="stop", message=dict(content=json.dumps(response)))])
    cfg = Config(account="question-test", provider="fixture", model="fixture",
                 input_token_cap=30000, max_tokens=300, retries=0,
                 input_cny_per_million="1", output_cny_per_million="1", budget_cny="1")
    service = QuestionService(cfg, tmp_path, sender, {meta["release_id"]})
    online = create_app(Settings(tmp_path), questions=service).test_client()
    body=dict(release_id=meta["release_id"], concept_id=node["id"], question="解释一下")
    assert online.get("/api/question/policy",query_string={"release_id":meta["release_id"]}).json["available"]
    assert online.post("/api/question",json=body).json["status"] == "unavailable"
    assert not sent
    answer = online.post("/api/question",json=dict(body,online=True)).json
    assert answer["status"] == "answered" and len(answer["jobs"]) == 2
    assert len(sent)==2 and sent[1]["facts"]
    assert len(list((tmp_path/"runs"/cfg.account).glob("*/state.json")))==2
    for job in answer["jobs"]:
        assert job.startswith(cfg.account+".")
    # The same exact approved question reads its ready receipts without a second charge.
    assert online.post("/api/question",json=dict(body,online=True)).json["answer_text"] == answer["answer_text"]
    assert len(sent)==2
    blocked = create_app(Settings(tmp_path), questions=QuestionService(cfg,tmp_path,sender,set())).test_client()
    assert not blocked.get("/api/question/policy",query_string={"release_id":meta["release_id"]}).json["available"]
    assert blocked.post("/api/question",json=dict(body,online=True)).json["status"] == "unavailable"
    assert len(sent)==2


def test_views_pin_release_and_only_show_matching_explanations(client):
    (meta,) = client.get("/api/meta").json["courses"]
    assert meta["purpose"] == "trial"
    assert len(set(meta["views"].values())) == 3
    base = dict(course="ds", release_id=meta["release_id"])
    graph = client.get("/api/graph?source=mixed").json
    assert len(graph["edges"]) == 5
    assert all("x" in n and "y" in n for n in graph["nodes"])
    node = next(n for n in graph["nodes"] if n["name"] == "甲")
    for view in ("ppt", "sub"):
        response = client.get("/api/concepts/" + node["id"], query_string=dict(base, view=view))
        assert response.status_code == 200
        assert response.json["snapshot_id"] == meta["views"][view]
        assert all(b["source"] == view for b in response.json["learning_card"]["blocks"])
        assert bool(response.json["learning_card"]["blocks"]) == (view == "ppt")
    assert client.get("/api/graph?source=ppt&view=sub").status_code == 400
    assert (
        client.get("/api/graph", query_string=dict(base, snapshot_id=meta["views"]["ppt"])).status_code
        == 409
    )
    assert client.get("/api/graph", query_string=dict(base, course="db")).status_code == 409


def test_filtered_neighbourhood_pagination_search_and_evidence(client):
    (found,) = client.get("/api/search?q=乙").json["items"]
    cid = found["id"]
    detail = client.get("/api/node?name=乙").json
    assert detail["total"] == 2
    graph = client.get("/api/graph", query_string={"concept_id": cid, "relation_type": "contains"}).json
    assert len(graph["nodes"]) == 2 and graph["neighbour_total"] == 1
    url = f"/api/concepts/{cid}/relations"
    page = client.get(url + "?limit=1").json
    second = client.get(url, query_string=dict(limit=1, cursor=page["next_cursor"])).json
    assert page["total"] == 2 and not second["next_cursor"]
    assert [page["items"][0]["id"], second["items"][0]["id"]] == detail["featured_relations"]
    assert client.get(url, query_string=dict(cursor=page["next_cursor"], view="ppt")).status_code == 400
    (edge,) = graph["edges"]
    url = "/api/relations/" + edge["id"] + "/evidence"
    ppt, sub = client.get(url).json["items"]
    assert ppt["page_refs"] == [1] and sub["time_refs"]
    assert ppt["condition"] == "入门" and sub["condition"] == "进阶"
    assert client.get(url + "?view=sub").json["items"] == [sub]
    assert "local_path" not in client.get(url).text


def test_insights_bind_reviews_and_exports_to_one_comparison(client):
    info = client.get("/api/insights").json
    cid = info["comparison"]["comparison_id"]
    assert info["statistics"]["union"] == 5
    assert len(info["candidates"]) == 2
    assert all(row["review"]["verdict"] == "ppt_support_not_found" for row in info["candidates"])
    assert len(client.get("/api/runs").json["items"]) == 6
    assert client.get("/api/comparisons/" + cid + "?limit=1").json["total"] == 2
    for fmt in ("csv", "svg", "json"):
        response = client.get("/api/export?format=" + fmt)
        assert response.status_code == 200 and cid in response.text
        assert "attachment" in response.headers["Content-Disposition"]
        assert "local_path" not in response.text
    assert client.get("/api/export?comparison_id=wrong").status_code == 409
    assert client.get("/api/export?format=../secret").status_code == 400


def test_video_cannot_be_attached_to_another_lecture_of_same_course(tmp_path, sample, capsys):
    from hashlib import sha256

    assert main(sample) == 0
    old = json.loads(capsys.readouterr().out)
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "movie.mp4").write_bytes(b"test")
    movie = dict(path="movie.mp4", sha256=sha256(b"test").hexdigest(),
                 asset_id="asset:ds:sub", source_hash="b" * 64, lecture="lecture:ds:other",
                 duration_ms=9000, segments=[dict(start_ms=500, end_ms=2000, offset_ms=0,
                 verified=True, checks=[[600, 600], [1200, 1200], [1900, 1900]])])
    manifest = tmp_path / "media.json"
    manifest.write_text(json.dumps([movie]), "utf8")
    assert main(sample + ["--media", str(manifest)]) == 2
    assert main(["releases"]) == 0
    assert json.loads(capsys.readouterr().out) == [old]


def test_assets_require_version_and_calibration_and_support_ranges(tmp_path, sample, capsys):
    from hashlib import sha256

    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "lesson.mp4").write_bytes(b"0123456789")
    (raw / "slide.png").write_bytes(b"page")
    cfg = tmp_path / "media.json"
    video = dict(
        path="lesson.mp4",
        sha256=sha256(b"0123456789").hexdigest(),
        asset_id="asset:ds:sub",
        source_hash="b" * 64,
        lecture="lecture:ds:1",
        duration_ms=9000,
        segments=[
            dict(
                start_ms=500,
                end_ms=2000,
                offset_ms=3000,
                verified=True,
                checks=[[600, 3600], [1200, 4200], [1900, 4900]],
            )
        ],
    )
    preview = dict(
        path="slide.png",
        sha256=sha256(b"page").hexdigest(),
        asset_id="asset:ds:deck",
        source_hash="a" * 64,
        page=1,
    )
    cfg.write_text(json.dumps([video, preview]), "utf8")
    assert main(sample + ["--media", str(cfg)]) == 0
    client = create_app(Settings(tmp_path)).test_client()
    proofs = client.get("/api/node?name=乙").json["evidence"]
    ppt, sub = proofs
    assert sub["target_ms"] == 3600 and sub["play_ms"] == 1600
    url = "/api/media/" + sub["video_asset_id"]
    with client.get(url, headers={"Range": "bytes=2-4"}) as response:
        assert response.status_code == 206 and response.data == b"234"
    with client.get("/api/media/" + ppt["preview_id"]) as response:
        assert response.mimetype == "image/png" and response.data == b"page"
    assert client.get("/api/media/secret").status_code == 404
    video["segments"][0]["checks"][2][1] = 8800
    cfg.write_text(json.dumps([video]), "utf8")
    assert main(sample + ["--media", str(cfg)]) == 0
    assert client.get("/api/node?name=乙").json["evidence"][1]["video_asset_id"] is None
    assert client.get(url).status_code == 404
    video["path"] = "../lesson.mp4"
    cfg.write_text(json.dumps([video]), "utf8")
    assert main(sample + ["--media", str(cfg)]) == 2


def test_question_fallback_is_scoped_and_atomic(client, tmp_path):
    node = client.get("/api/node?name=乙").json
    body = dict(course="ds", concept_id=node["node"]["id"], question="乙是什么？", view="ppt")
    offline = client.post("/api/question", json=body).json
    assert offline["status"] == "unavailable" and not offline["answer_text"]
    assert len(offline["citations"]) == 1 and offline["citations"][0]["page_refs"] == [1]
    assert client.post("/api/question", json=dict(body, question="")).status_code == 400
    assert client.post("/api/question", json=dict(body, concept_id="concept:db:bad")).status_code == 404

    def answer(prompt):
        assert len(prompt["history"]) == 3
        return [
            {"text": "乙是量具", "evidence_ids": [prompt["citations"][0]["evidence_id"]]},
            {"text": "乙有十种用途", "evidence_ids": ["evidence:ds:invented"]},
        ]

    online = create_app(
        Settings(tmp_path), answer=answer, validate=lambda prompt, facts: [True, True]
    ).test_client()
    result = online.post("/api/question", json=dict(body, history=["旧"] * 5)).json
    assert result["status"] == "insufficient" and not result["answer_text"] and result["citations"]
    assert "十种用途" not in str(result)


def test_old_trial_stays_readable_after_switch_and_isolated_from_single_source(sample, tmp_path, capsys):
    assert main(sample) == 0
    old = json.loads(capsys.readouterr().out)
    assert main(["research", "analyze", "--ppt", str(Path(sample[1]) / "ppt.json")]) == 0
    single = json.loads(capsys.readouterr().out)
    assert main(["publish", single["directory"]]) == 0
    client = create_app(Settings(tmp_path)).test_client()
    (now,) = client.get("/api/meta").json["courses"]
    assert now["views"]["sub"] is None
    assert client.get("/api/graph?view=sub").status_code == 409
    assert all(e["state"] is None for e in client.get("/api/graph").json["edges"])
    (before,) = client.get("/api/meta", query_string={"release_id": old["release_id"]}).json["courses"]
    assert before["views"]["sub"]
    assert len(client.get("/api/graph", query_string={"release_id": old["release_id"]}).json["edges"]) == 5
    assert client.get("/api/meta?release_id=unknown").status_code == 404


def test_dense_trial_reselects_three_links_and_eight_distinct_neighbours(tmp_path, monkeypatch, capsys):
    from kg_pipeline.graph import Lexicon, build
    from kg_pipeline.graph.demo import example
    from kg_pipeline.research import analyze
    from kg_pipeline.research.export import export

    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path))
    bundle, cfg, _ = example()
    names = ["插入排序", *"甲乙丙丁戊己庚辛壬癸子丑寅卯辰巳午未申酉戌亥春夏秋冬"]
    vectors = {n: [float(i == j) for j in range(len(names))] for i, n in enumerate(names)}
    lex = Lexicon(model="fixture", revision="1", tokenizer="whole", vectors=vectors)
    for chunk, start, stop in zip(bundle[-2:], [1, 22], [22, 27]):
        text = "插入排序每次将待排元素插入有序前缀。" + "".join(
            f"插入排序用于{v}。" for v in names[start:stop]
        )
        chunk.update(text=text)
        chunk["source_spans"][0].update(original_text=text, end=len(text))

    def send(body, timeout):
        text = body["messages"][1]["content"]
        if text.startswith("插入排序"):
            items = [
                dict(name=n, quote=text, details=[], role="reference" if i else "explained")
                for i, n in enumerate(names)
                if n in text
            ]
            output = dict(
                items=items,
                relations=[
                    dict(
                        head=0,
                        tail=i,
                        type="applied_in",
                        condition="",
                        basis="示例",
                        quote="插入排序用于" + item["name"] + "。",
                    )
                    for i, item in enumerate(items)
                    if i
                ],
            )
        else:
            output = dict(verdict="support", reason="测试", evidence_ids=list(json.loads(text)["evidence"]))
        return dict(
            usage=dict(prompt_tokens=10, completion_tokens=10),
            choices=[dict(finish_reason="stop", message=dict(content=json.dumps(output)))],
        )

    graphs = list(build(bundle, cfg, lex, tmp_path, send)["graphs"].values())
    folder = export(tmp_path, graphs, analyze(*graphs))
    assert main(["publish", str(folder)]) == 0
    client = create_app(Settings(tmp_path)).test_client()
    node = client.get("/api/node?name=插入排序").json
    cid = node["node"]["id"]
    for view, total, shown in [("merged", 26, 8), ("sub", 5, 5)]:
        query = dict(view=view, concept_id=cid)
        graph = client.get("/api/graph", query_string=query).json
        assert graph["total"] == total and len(graph["nodes"]) == shown + 1
        assert len(graph["featured_relations"]) == 3
        assert set(graph["featured_relations"]) <= {e["id"] for e in graph["edges"]}
        assert len(client.get("/api/graph", query_string=dict(query, neighbours=26)).json["edges"]) == total
    assert client.get("/api/search?q=冬").json["items"][0]["name"] == "冬"


def test_portal_demo_opens_binary_search_and_real_downloadable_synthetic_deck(tmp_path, monkeypatch):
    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path))
    assert main(["web-demo"]) == 0
    client = create_app(Settings(tmp_path)).test_client()
    node = client.get("/api/node?name=二分查找").json
    assert node["node"]["explained"] and node["total"] >= 3
    assert "中间" in node["learning_card"]["blocks"][0]["text"]
    ppt = next(r for r in node["evidence"] if r["source"] == "ppt")
    with client.get("/api/media/" + ppt["original_id"]) as response:
        assert response.data.startswith(b"PK")
    assert main(["web-demo"]) == 0
    assert client.get("/api/meta").json["courses"][0]["release_id"] == node["release_id"]


@pytest.mark.parametrize(
    "verdict,status",
    [([True], "answered"), ([False], "insufficient"), ([], "insufficient"), (None, "unavailable")],
)
def test_answer_requires_fresh_semantic_check(sample, tmp_path, verdict, status):
    assert main(sample) == 0

    def generate(prompt):
        return [{"text": "乙是量具。", "evidence_ids": [prompt["citations"][0]["evidence_id"]]}]

    def verify(prompt, facts):
        if verdict is None:
            raise TimeoutError()
        return verdict

    c = create_app(Settings(tmp_path), answer=generate, validate=verify).test_client()
    result = c.post("/api/question", json={"node": "乙", "question": "乙是什么？"}).json
    assert result["status"] == status
    assert bool(result["answer_text"]) == (status == "answered")
    assert result["citations"]


def test_bad_parameters_and_changed_release_never_leak_paths(client, tmp_path):
    assert client.post("/api/question", json={"view": {}, "question": "甲"}).status_code == 400
    assert client.get("/api/graph?limit=invalid").status_code == 400
    assert client.get("/api/graph?view=ppt&view=sub").status_code == 400
    assert client.get("/api/media/../../.env.local").status_code == 404
    rid = client.get("/api/meta").json["courses"][0]["release_id"]
    path = tmp_path / "releases" / (rid.split(":")[-1] + ".json")
    path.write_text("{}", "utf8")
    response = client.get("/api/graph")
    assert response.status_code == 409 and response.is_json and str(tmp_path) not in response.text


def test_candidate_link_resolves_the_correct_x01_without_overwriting_source(client):
    candidates = client.get("/api/insights").json["candidates"]
    row = next(c for c in candidates if c["key"][1] == "applied_in")
    response = client.get("/api/relations/" + row["relation_id"] + "/evidence").json
    assert response["review_verdict"] == "ppt_support_not_found"
    assert response["review_evidence"] == []
    assert [r["source"] for r in response["items"]] == ["sub"]
    assert client.get("/api/relations/" + row["relation_id"] + "/evidence?view=ppt").status_code == 404


def test_question_local_ranking_only_receives_selected_source(sample, tmp_path):
    assert main(sample) == 0
    seen = []

    def rank(query, quotes):
        seen.extend(quotes)
        return [0.5] * len(quotes)

    app = create_app(Settings(tmp_path), similarity=rank)
    result = (
        app.test_client().post("/api/question", json={"node": "甲", "question": "比较", "view": "ppt"}).json
    )
    assert seen and all("课件" in t for t in seen)
    assert result["retrieval"] == "hybrid"
    assert all(c["source"] == "ppt" for c in result["citations"])


def test_neighbour_positions_and_cursor_follow_selected_snapshot(client):
    cid = client.get("/api/node?name=乙").json["node"]["id"]
    g = client.get("/api/graph", query_string={"concept_id": cid}).json
    center = next(n for n in g["nodes"] if n["id"] == cid)
    assert (center["x"], center["y"]) == (0, 0)
    assert len({(n["x"], n["y"]) for n in g["nodes"]}) == 3
    first = client.get("/api/graph?limit=2").json
    next_page = client.get("/api/graph", query_string={"limit": 2, "cursor": first["next_cursor"]}).json
    assert first["total"] == next_page["total"] == 5
    assert not {e["id"] for e in first["items"]}.intersection(e["id"] for e in next_page["items"])


def test_release_manifest_contains_derived_media_and_binds_parent(sample, tmp_path):
    import hashlib

    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "figure.png").write_bytes(b"preview")
    cfg = tmp_path / "images.json"
    page = dict(
        asset_id="asset:ds:deck",
        page=1,
        source_hash="a" * 64,
        path="figure.png",
        sha256=hashlib.sha256(b"preview").hexdigest(),
    )
    cfg.write_text(json.dumps([page]), "utf8")
    assert main(sample + ["--media", str(cfg)]) == 0
    c = create_app(Settings(tmp_path)).test_client()
    preview = c.get("/api/node?name=甲").json["evidence"][0]["preview_id"]
    assert preview in c.get("/api/meta").json["courses"][0]["asset_ids"]
    cfg.write_text(json.dumps([dict(page, source_hash="b" * 64)]), "utf8")
    assert main(sample + ["--media", str(cfg)]) == 2
    (raw / "figure.png").write_bytes(b"modified")
    assert c.get("/api/media/" + preview).status_code == 409
