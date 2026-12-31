import json

import pytest
from pptx import Presentation

from kg_pipeline.__main__ import main
from kg_pipeline.graph import build, extraction_plan, Lexicon
from kg_pipeline.llm import Config
from kg_pipeline.portal.release import publish, current
from kg_pipeline.research import analyze
from kg_pipeline.research.export import export


@pytest.fixture
def scope(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
    monkeypatch.setenv("KG_DATA_DIR", str(data))
    (tmp_path / "ppt").mkdir()
    (tmp_path / "sub").mkdir()
    deck = Presentation()
    for name in ("甲", "乙", "丙"):
        deck.slides.add_slide(deck.slide_layouts[6]).shapes.add_textbox(0, 0, 1000, 1000).text = name
    deck.save(tmp_path / "ppt/part.pptx")
    lectures = {}
    for n in (1, 2):
        name = f"{n}.srt"
        (tmp_path / "sub" / name).write_text("1\n00:00:01,000 --> 00:00:02,000\n甲", "utf8")
        lectures[name] = [dict(first=1, chapter="one", pages=[["part.pptx", n, n+1]],
                               basis="fixture", trial=n == 1)]
    path = data / "manifests/prepare.local.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(dict(courses=dict(ds=dict(slides="ppt", subtitles="sub",
                     decks={"part.pptx": "one"}, lectures=lectures)))), "utf8")
    assert main(["prepare", "--root", str(tmp_path)]) == 0
    capsys.readouterr()
    assert main(["audit-chapter", "--course", "ds", "--chapter", "one", "--root", str(tmp_path)]) == 0
    audit = json.loads(capsys.readouterr().out)
    return dict(course="ds", chapter="one", dataset_version=audit["dataset_version"],
                segments=[r["segments"][0]["segment_id"] for r in audit["lectures"]],
                purpose="experiment", coverage={"ppt":"complete","sub":"complete"},
                confirmed=True, checked_on="2026-12-21", basis="synthetic review", development_overlap=True)


def freeze(tmp_path, scope):
    from kg_pipeline.preparation.frozen import frozen_input

    data = tmp_path / "data"
    return frozen_input(data, tmp_path, data / "manifests/prepare.local.json", scope)


def test_two_lectures_freeze_once_per_page_and_separate_request_keys(scope, tmp_path):
    bundle, offsets = freeze(tmp_path, scope)
    config = Config(experiment="midterm")
    plan = extraction_plan(bundle, config, offsets)
    assert len(plan.tasks) == 15 and len(offsets) == 5
    assert len({t.run_id for t in plan.tasks}) == 6
    other, maps = freeze(tmp_path, dict(scope, purpose="learning"))
    learning = extraction_plan(other, config, maps)
    assert not {t.request_id for t in plan.tasks} & {t.request_id for t in learning.tasks}
    assert plan.metadata["scope_id"] != learning.metadata["scope_id"]
    reviewed, maps = freeze(tmp_path, dict(scope, purpose="learning", coverage={"ppt": "partial", "sub": "partial"}))
    reviewed_plan = extraction_plan(reviewed, config, maps)
    assert reviewed_plan.metadata["protocol"] == "frozen-learning-2"
    assert len(reviewed_plan.tasks) == len(plan.tasks)
    assert not {t.request_id for t in reviewed_plan.tasks} & {t.request_id for t in learning.tasks}


def synthetic(body, timeout):
    text = body["messages"][1]["content"]
    if text.startswith("{"):
        data = json.loads(text)
        response = dict(verdict="support", evidence_ids=list(data["evidence"]), reason="fixture")
    else:
        response = dict(items=[dict(name=text, quote=text, role="explained", details=[])], relations=[])
    return dict(usage=dict(prompt_tokens=50, completion_tokens=10),
                choices=[dict(finish_reason="stop", message=dict(content=json.dumps(response)))])


def run_frozen(tmp_path, scope):
    bundle, maps = freeze(tmp_path, scope)
    lex = Lexicon(model="fixture", revision="1", tokenizer="whole",
                  vectors={n: [float(i == j) for i in range(3)] for j,n in enumerate("甲乙丙")})
    cfg = Config(experiment="unit", account="unit", provider="unit", model="unit",
                 budget_cny="4", input_token_cap=20000, input_cny_per_million="1", output_cny_per_million="2")
    graphs = build(bundle, cfg, lex, tmp_path, synthetic, offsets=maps)["graphs"]
    return list(graphs.values())


def test_single_source_learning_never_creates_comparison_or_replaces_experiment(scope, tmp_path):
    root = tmp_path / "releases"
    for purpose in ("experiment", "learning"):
        spec = dict(scope, purpose=purpose)
        if purpose == "learning":
            spec["coverage"] = dict(ppt="complete", sub="failed")
        graphs = run_frozen(tmp_path, spec)
        assert len(graphs) == (1 if purpose == "learning" else 2)
        result = analyze(*graphs)
        directory = export(tmp_path, graphs, result)
        assert ("学习" if purpose == "learning" else "实验") in (directory / "types.svg").read_text("utf8")
        release = publish(root, directory, None, None)
        assert release["purpose"] == purpose
        assert bool(release["comparison_ids"]) == (purpose == "experiment")
    assert {b["release"]["purpose"] for b in current(root)} == {"learning", "experiment"}
    assert result["unavailable"] == "missing_source"
    assert all(e["state"] is None for e in result["edges"])


def test_chapter_learning_releases(scope, tmp_path, capsys):
    data = tmp_path / "data"
    root = data / "releases"
    manifest = data / "manifests/prepare.local.json"
    plan = json.loads(manifest.read_text("utf8"))
    course = plan["courses"]["ds"]
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[6]).shapes.add_textbox(0, 0, 1000, 1000).text = "乙"
    deck.save(tmp_path / "ppt/other.pptx")
    course["decks"]["other.pptx"] = "two"
    (tmp_path / "sub/3.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n乙", "utf8")
    course["lectures"]["3.srt"] = [dict(first=1, chapter="two", pages=[["other.pptx", 1, 1]], basis="fixture", trial=False)]
    manifest.write_text(json.dumps(plan), "utf8")
    assert main(["prepare", "--root", str(tmp_path)]) == 0
    capsys.readouterr()

    def publish_chapter(chapter, coverage):
        assert main(["audit-chapter", "--course", "ds", "--chapter", chapter, "--root", str(tmp_path)]) == 0
        audit = json.loads(capsys.readouterr().out)
        selection = dict(scope, chapter=chapter, purpose="learning", coverage=coverage,
                         dataset_version=audit["dataset_version"],
                         segments=[r["segments"][0]["segment_id"] for r in audit["lectures"]])
        graphs = run_frozen(tmp_path, selection)
        return publish(root, export(tmp_path, graphs, analyze(*graphs)), None, None)

    first = publish_chapter("one", {"ppt": "complete", "sub": "complete"})
    second = publish_chapter("two", {"ppt": "complete", "sub": "complete"})
    assert {b["release"]["release_id"] for b in current(root)} == {first["release_id"], second["release_id"]}
    (root / "current-ds-learning-course.json").write_text(json.dumps(first["release_id"]), "utf8")
    revised = publish_chapter("one", {"ppt": "partial", "sub": "partial"})
    assert {b["release"]["release_id"] for b in current(root)} == {revised["release_id"], second["release_id"]}
    from app import create_app
    from kg_pipeline.config import Settings
    client = create_app(Settings(data)).test_client()
    assert client.get("/api/graph?course=ds&chapter=chapter:ds:two").json["release_id"] == second["release_id"]
    index = data / "indexes/course-map.json"
    index.parent.mkdir(exist_ok=True)
    index.write_text(json.dumps({"version": "course-map-1", "courses": {"ds": {"name": "课程", "chapters": [
        dict(id="chapter:ds:one", title="第一章", ppt_pages=3, subtitle_entries=2, topics=["甲"]),
        dict(id="chapter:ds:two", title="第二章", ppt_pages=1, subtitle_entries=1),
        dict(id="chapter:ds:three", title="第三章", ppt_pages=6, subtitle_entries=3)]}}}), "utf8")
    overview = client.get("/api/course-map/ds").json
    assert overview["published_chapters"] == 2 and overview["confirmed_bridges"] == 0
    one, two, pending = overview["chapters"]
    assert one["publication"]["release_id"] == revised["release_id"]
    assert one["topics"][0]["name"] == "甲"
    assert two["publication"]["release_id"] == second["release_id"]
    assert pending["status"] == "pending" and pending["node_count"] == 0 and pending["topics"] == []

    # Two separately released concepts need three evidence-bound identity votes.
    from kg_pipeline.portal.course_identity import identity_plan, identity_ref, register_identities, identities
    from kg_pipeline.portal.release import read
    from kg_pipeline.portal.http import graph_data
    from kg_pipeline.llm import Config, execute
    from kg_pipeline.graph.demo import synthetic
    bundles = [read(root, r["release_id"]) for r in (revised, second)]
    refs = [identity_ref(b, graph_data(b, "merged")[0][0]["id"]) for b in bundles]
    cfg = Config(account="identity-fixture", experiment="cross-chapter", provider="synthetic", model="fixture",
                 prompt_version="graph-6.10", input_token_cap=20000, input_cny_per_million="1",
                 output_cny_per_million="1", budget_cny="3")
    plan = identity_plan(data, "ds", [refs], cfg)
    assert len(plan.tasks) == 3
    execute(plan, data / "runs", synthetic, limit=2)
    with pytest.raises(ValueError):
        register_identities(data, "ds", [refs], cfg)
    execute(plan, data / "runs", synthetic)
    register_identities(data, "ds", [refs], cfg)
    resolved = identities(data, "ds")
    assert resolved[(refs[0]["release_id"], refs[0]["concept_id"])] == resolved[(refs[1]["release_id"], refs[1]["concept_id"])]
    overview = client.get("/api/course-map/ds").json
    linked = [n for n in overview["directory"] if n.get("course_identity") in resolved.values()]
    assert {n["chapter"] for n in linked} == {"chapter:ds:one", "chapter:ds:two"}
    assert all(set(n["names"]) == {"甲", "乙"} for n in linked)
    contradictory = cfg.model_copy(update={"group":2})
    second_plan = identity_plan(data, "ds", [refs], contradictory)
    calls = []

    def one_disagreement(body, timeout):
        response = synthetic(body, timeout)
        calls.append(True)
        if len(calls) == 2:
            value = json.loads(response["choices"][0]["message"]["content"])
            value["verdict"] = "different"
            response["choices"][0]["message"]["content"] = json.dumps(value)
        return response

    execute(second_plan, data / "runs", one_disagreement)
    assert register_identities(data, "ds", [refs], contradictory) == {}
    assert identities(data, "ds") == {}


def test_scope_cli_requires_explicit_review_and_binding(scope, tmp_path, capsys):
    selection = tmp_path / "scope.json"
    cfg = tmp_path / "model.json"
    cfg.write_text('{"experiment":"midterm"}', "utf8")
    args = ["graph", "estimate", "--scope", str(selection), "--root", str(tmp_path), "--config", str(cfg)]
    for change in ({"confirmed": False}, {"dataset_version": "old"}, {"segments": ["unknown"]},
                   {"coverage": {"ppt":"complete", "sub":"partial"}}, {"development_overlap": False}):
        selection.write_text(json.dumps(scope | change), "utf8")
        assert main(args) == 2
    capsys.readouterr()
    selection.write_text(json.dumps(scope), "utf8")
    assert main(args) == 0
    estimate = json.loads(capsys.readouterr().out)
    assert estimate["purpose"] == "experiment" and estimate["requests"] == 15
    selection.write_text(json.dumps(scope | {"purpose": "learning", "coverage": {"ppt": "partial", "sub": "partial"}}), "utf8")
    assert main(args) == 0
    estimate = json.loads(capsys.readouterr().out)
    assert estimate["purpose"] == "learning" and estimate["requests"] == 15
    assert not (tmp_path / "data/runs").exists()
    bundle, maps = freeze(tmp_path, scope)
    with pytest.raises(ValueError):
        extraction_plan(bundle[:-1], Config(experiment="midterm"), maps)


def test_confirmed_bridge_requires_current_cross_release_identity(scope, tmp_path, capsys):
    from app import create_app
    from kg_pipeline.config import Settings
    from kg_pipeline.portal.course_identity import identity_plan, identity_ref, register_identities
    from kg_pipeline.portal.http import graph_data
    from kg_pipeline.portal.release import read
    from kg_pipeline.portal.query import relation_proofs
    from kg_pipeline.llm import execute

    data = tmp_path / "data"
    manifest = data / "manifests/prepare.local.json"
    config = json.loads(manifest.read_text("utf8"))
    plan = config["courses"]["ds"]
    deck = Presentation()
    for value in ("甲用于乙。", "甲", "丙"):
        deck.slides.add_slide(deck.slide_layouts[6]).shapes.add_textbox(0, 0, 1000, 1000).text = value
    deck.save(tmp_path / "ppt/part.pptx")
    second = Presentation()
    second.slides.add_slide(second.slide_layouts[6]).shapes.add_textbox(0, 0, 1000, 1000).text = "乙"
    second.save(tmp_path / "ppt/other.pptx")
    plan["decks"]["other.pptx"] = "two"
    (tmp_path / "sub/3.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n乙", "utf8")
    plan["lectures"]["3.srt"] = [dict(first=1, chapter="two", pages=[["other.pptx", 1, 1]], basis="fixture", trial=False)]
    manifest.write_text(json.dumps(config), "utf8")
    assert main(["prepare", "--root", str(tmp_path)]) == 0
    capsys.readouterr()

    def sender(body, timeout):
        text = body["messages"][1]["content"]
        if text.startswith("{"):
            obj = json.loads(text)
            out = dict(verdict="same" if "pair" in obj["target"] else "support", evidence_ids=list(obj["evidence"]), reason="fixture")
        elif text == "甲用于乙。":
            out = dict(items=[dict(name="甲", role="explained", quote=text, details=[]), dict(name="乙", role="reference", quote=text, details=[])],
                       relations=[dict(head=0, tail=1, type="applied_in", condition="", basis="用途", quote=text)])
        else:
            out = dict(items=[dict(name=text, role="explained", quote=text, details=[])], relations=[])
        return dict(usage=dict(prompt_tokens=50, completion_tokens=10), choices=[dict(finish_reason="stop", message=dict(content=json.dumps(out)))])

    def chapter_release(chapter, revision):
        assert main(["audit-chapter", "--course", "ds", "--chapter", chapter, "--root", str(tmp_path)]) == 0
        audit = json.loads(capsys.readouterr().out)
        selection = dict(scope, chapter=chapter, purpose="learning", dataset_version=audit["dataset_version"],
                         segments=[r["segments"][0]["segment_id"] for r in audit["lectures"]], basis=revision)
        bundle, offsets = freeze(tmp_path, selection)
        model = Config(experiment="bridge-fixture", account="bridge", provider="synthetic", model="fixture", budget_cny="3",
                       input_token_cap=20000, input_cny_per_million="1", output_cny_per_million="1")
        lexicon = Lexicon(model="fixture", revision="1", tokenizer="whole", vectors={n: [float(i == j) for i in range(3)] for j,n in enumerate("甲乙丙")})
        graphs = list(build(bundle, model, lexicon, data, sender, offsets=offsets)["graphs"].values())
        r = publish(data / "releases", export(data, graphs, analyze(*graphs)), None, None)
        return read(data / "releases", r["release_id"])

    origin = chapter_release("one", "initial")
    target = chapter_release("two", "initial")
    edge, = origin["report"]["edges"]
    n, = graph_data(target, "merged")[0]
    refs = [identity_ref(origin, edge["key"][2]), identity_ref(target, n["id"])]
    proof, = relation_proofs(origin, edge, "merged")
    index = data / "indexes/course-map.json"
    index.parent.mkdir(exist_ok=True)
    index.write_text(json.dumps(dict(version="course-map-1", courses=dict(ds=dict(name="课程", chapters=[
        dict(id="chapter:ds:one", title="一", ppt_pages=3, subtitle_entries=2),
        dict(id="chapter:ds:two", title="二", ppt_pages=1, subtitle_entries=1)], bridges=[dict(
            release_id=origin["release"]["release_id"], relation_id=edge["id"], head_chapter="chapter:ds:one", tail_chapter="chapter:ds:two",
            label="甲用于乙", evidence_id=proof["evidence_id"], highlight="甲用于乙")])))), "utf8")
    client = create_app(Settings(data)).test_client()
    assert client.get("/api/course-map/ds").json["confirmed_bridges"] == 0
    model = Config(account="bridge", experiment="identity", provider="synthetic", model="fixture",
                   prompt_version="graph-6.10", budget_cny="3", input_token_cap=20000, input_cny_per_million="1", output_cny_per_million="1")
    execute(identity_plan(data, "ds", [refs], model), data / "runs", sender)
    register_identities(data, "ds", [refs], model)
    view = client.get("/api/course-map/ds").json
    assert view["confirmed_bridges"] == 1
    assert view["bridges"][0]["tail"]["release_id"] == target["release"]["release_id"]
    chapter_release("two", "new publication")
    assert client.get("/api/course-map/ds").json["confirmed_bridges"] == 0


def test_reader_is_opt_in_scoped_and_integrity_checked(scope, tmp_path):
    from app import create_app
    from kg_pipeline.config import Settings
    from hashlib import sha256
    from PIL import Image

    data = tmp_path / "data"
    client = create_app(Settings(data)).test_client()
    assert client.get("/api/materials").json == {"available": False}
    report = json.loads((data / "processed" / scope["dataset_version"] / "quality.json").read_text("utf8"))
    deck = next(r for r in report["files"] if r["kind"] == "ppt")
    image = data / "raw/one.png"
    image.parent.mkdir(exist_ok=True)
    Image.new("RGB", (10, 10)).save(image)
    item = dict(path=image.name, sha256=sha256(image.read_bytes()).hexdigest(),
                asset_id=deck["asset_id"], source_hash=deck["sha256"], page=1)
    media = tmp_path / "media.json"
    args = ["materials", "--course", "ds", "--chapter", "one", "--root", str(tmp_path), "--media", str(media)]
    for invalid in ([item, item], [dict(item, page=4)], [dict(item, source_hash="a"*64)]):
        media.write_text(json.dumps(invalid), "utf8")
        assert main(args) == 2
    media.write_text(json.dumps([item]), "utf8")
    assert main(args) == 0
    response = client.get("/api/materials")
    payload = response.json
    assert [p["text"] for p in payload["pages"]] == list("甲乙丙")
    assert len(payload["segments"]) == 2 and payload["segments"][1]["entries"][0]["start_ms"] == 1000
    assert b"one.png" not in response.data and b"asset_id" not in response.data
    url = f'/api/materials/{payload["version"]}/pages/'
    with client.get(url + "1") as preview:
        assert preview.data == image.read_bytes()
    assert client.get(url + "2").status_code == 404
    assert client.get("/api/materials/stale/pages/1").status_code == 404
    image.write_bytes(b"tamper")
    assert client.get(url + "1").status_code == 409
    assert not (data / "releases").exists()
    assert client.get("/api/meta?history=1").json == dict(courses=[], current=[], materials=True)


def test_subtitle_only_learning_and_incomplete_experiment(scope, tmp_path):
    learning = run_frozen(tmp_path, dict(scope, purpose="learning", coverage=dict(ppt="unknown", sub="complete")))
    assert len(learning) == 1 and len(learning[0]["audit"]["subtitle_lectures"]) == 2
    root = tmp_path / "releases"
    release = publish(root, export(tmp_path, learning, analyze(*learning)), None, None)
    assert release["comparison_unavailable_reason"] == "missing_source"
    partial = run_frozen(tmp_path, scope)[:1]
    directory = export(tmp_path, partial, analyze(*partial))
    with pytest.raises(ValueError):
        publish(root, directory, None, None)
    assert [b["release"] for b in current(root)] == [release]


def test_reviewed_partial_learning_retains_sources_without_experiment(scope, tmp_path):
    from kg_pipeline.preparation.frozen import freeze_learning_materials

    materials, offsets = freeze(tmp_path, scope)
    reviewed = freeze_learning_materials(tmp_path / "data", tmp_path,
        tmp_path / "data/manifests/prepare.local.json", materials, offsets,
        checked_on="2026-12-29", basis="reviewed local learning range",
        coverage={"ppt": "complete", "sub": "partial"})
    cfg = Config(experiment="new-learning", account="unit", provider="unit", model="unit",
                 budget_cny="4", input_token_cap=20000, input_cny_per_million="1", output_cny_per_million="2")
    lexicon = Lexicon(model="fixture", revision="1", tokenizer="whole",
                      vectors={n: [float(i == j) for i in range(3)] for j,n in enumerate("甲乙丙")})
    plan = extraction_plan(reviewed, cfg, offsets)
    assert plan.metadata["protocol"] == "frozen-learning-2"
    result = build(reviewed, cfg, lexicon, tmp_path, synthetic, offsets=offsets)
    graphs = list(result["graphs"].values())
    assert len(graphs) == 2 and all(g["purpose"] == "learning" for g in graphs)
    from kg_pipeline.graph.cli import verify_graph
    for graph in graphs:
        verify_graph(graph)
    report = analyze(*graphs)
    assert report["comparison"] is None and report["unavailable"] == "incomplete_coverage"
    published = publish(tmp_path / "releases", export(tmp_path, graphs, report), None, None)
    assert published["purpose"] == "learning"
    changed = [dict(row, text="伪造") if row["record_type"] == "Chunk" else row for row in materials]
    with pytest.raises(ValueError):
        freeze_learning_materials(tmp_path / "data", tmp_path, tmp_path / "data/manifests/prepare.local.json",
            changed, offsets, checked_on="2026-12-29", basis="review", coverage={"ppt":"complete", "sub":"partial"})
