import json

from app import create_app
from kg_pipeline.config import Settings
from kg_pipeline.graph import build
from kg_pipeline.graph.demo import example, synthetic
from kg_pipeline.portal.release import publish
from kg_pipeline.research import analyze
from kg_pipeline.research.export import export


def test_course_map_diagnostic_bridge(tmp_path):
    bundle, config, lexicon = example()
    bundle[-2]["chapter_ids"] = ["chapter:ds:one"]
    bundle[-1]["chapter_ids"] = ["chapter:ds:two"]
    bundle[-3]["segments"][0]["chapter_ids"] = ["chapter:ds:two"]
    graphs = list(build(bundle, config, lexicon, tmp_path, synthetic)["graphs"].values())
    report = analyze(*graphs)
    release = publish(tmp_path / "releases", export(tmp_path, graphs, report), None, None)
    relation, = report["edges"]
    proof = relation["sources"][0]["groups"][0]["evidence_ids"][0]
    index = tmp_path / "indexes" / "course-map.json"
    index.parent.mkdir()
    config = {"version": "course-map-1", "courses": {"ds": {"name": "合成课程", "chapters": [
        {"id": "chapter:ds:one", "title": "第一章", "ppt_pages": 2, "subtitle_entries": 0, "topics": ["标记法"]},
        {"id": "chapter:ds:two", "title": "第二章", "ppt_pages": 0, "subtitle_entries": 1, "topics": ["分箱法"]},
        {"id": "chapter:ds:three", "title": "第三章", "ppt_pages": 5, "subtitle_entries": 12}],
        "diagnostic_release": release["release_id"], "bridges": [dict(release_id=release["release_id"],
          relation_id=relation["id"], head_chapter="chapter:ds:one", tail_chapter="chapter:ds:two",
          label="标记用于分箱", evidence_id=proof, highlight="标记法用于分箱法") ]}}}
    index.write_text(json.dumps(config, ensure_ascii=False), "utf8")
    client = create_app(Settings(tmp_path)).test_client()
    view = client.get("/api/course-map/ds").json
    assert [c["status"] for c in view["chapters"]] == ["diagnostic", "diagnostic", "pending"]
    assert view["published_chapters"] == 0 and view["confirmed_bridges"] == 0
    bridge, = view["bridges"]
    assert bridge["status"] == "diagnostic" and bridge["head"]["name"] == "标记法"
    assert bridge["proofs"][0]["highlight"] == "标记法用于分箱法"
    assert bridge["proofs"][0]["source"] == "sub"
    assert client.get("/api/course-map/ds?view=ppt").json["bridges"] == []
    bridge_config = config["courses"]["ds"]["bridges"][0]
    bridge_config["support_highlights"] = {"unknown": "标记法"}
    index.write_text(json.dumps(config), "utf8")
    assert client.get("/api/course-map/ds").status_code == 409
    del bridge_config["support_highlights"]
    config["courses"]["ds"]["bridges"][0]["highlight"] = "不存在的引文"
    index.write_text(json.dumps(config), "utf8")
    assert client.get("/api/course-map/ds").status_code == 409
