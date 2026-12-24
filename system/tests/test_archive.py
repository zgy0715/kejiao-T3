import json

import pytest

from app import create_app
from kg_pipeline.__main__ import main
from kg_pipeline.config import Settings


@pytest.fixture
def archive(tmp_path, monkeypatch):
    data = tmp_path / "new"
    monkeypatch.setenv("KG_DATA_DIR", str(data))
    old = tmp_path / "legacy"
    (old / "graphs").mkdir(parents=True)
    (old / "courses.json").write_text(json.dumps({"ds": dict(name="示例课", chapters={"a":"甲章","b":"乙章"})}))
    path = old / "graphs/ds_graphs_display.json"
    part = dict(nodes=[dict(name="甲", desc="甲的说明", internal="secret"), dict(name="乙")],
                edges=[dict(source="甲", target="乙", type="包含", evidence="例句")])
    graphs = dict(ppt={"a":part, "b":dict(nodes=[dict(name="乙"),dict(name="丙")], edges=[])},
                  sub={"a":part})
    def register():
        path.write_text(json.dumps(dict(course="ds", graphs=graphs)))
        return main(["archive", str(old)])
    return create_app(Settings(data)).test_client(), register, graphs


def test_archive_is_explicit_and_isolated(archive):
    client, register, _ = archive
    assert client.get("/api/archive").json["courses"] == []
    assert register() == 0
    index = client.get("/api/archive").json
    course, = index["courses"]
    assert (course["name"], course["nodes"], course["edges"]) == ("示例课", 3, 1)
    response = client.get(f'/api/archive/{index["version"]}/ds')
    assert response.status_code == 200 and b"secret" not in response.data
    edge, = response.json["edges"]
    assert edge["sources"] == ["ppt","sub"] and edge["key"] == ["甲","contains","乙"]
    assert response.json["purpose"] == "archive"
    assert client.get("/api/meta").json["courses"] == []
    assert client.get("/api/insights?course=ds").status_code == 404
    assert client.get("/api/archive/stale/ds").status_code == 404


def test_overview_groups_by_chapter_without_counting_shared_concepts_twice(archive):
    client, register, _ = archive
    assert register() == 0
    path = "/api/archive/" + client.get("/api/archive").json["version"] + "/ds?scope=overview"
    result = client.get(path).json
    assert len(result["directory"]) == 3 and result["total_edges"] == 1
    a, b = result["groups"]
    assert (a["id"], a["count"], a["relations"]) == ("a", 2, 1)
    assert (b["id"], b["count"], b["relations"]) == ("b", 2, 0)
    assert a["shared"] == b["shared"] == ["乙"]
    assert a["topics"] == ["甲", "乙"]
    filtered = client.get(path + "&view=sub").json
    assert filtered["groups"][0]["shared"] == []
    assert filtered["groups"][1]["count"] == 0
    assert client.get(path + "&kind=contains").json["groups"][1]["count"] == 0
    assert not result["nodes"] and not result["edges"]


def test_chapter_map_shows_only_recorded_links_with_direction_and_evidence(archive):
    client, register, _ = archive
    assert register() == 0
    path = "/api/archive/" + client.get("/api/archive").json["version"] + "/ds?scope=overview"
    chapter = client.get(path + "&chapter=a").json
    assert [n["name"] for n in chapter["nodes"]] == ["甲", "乙"]
    edge, = chapter["edges"]
    assert edge["key"] == ["甲", "contains", "乙"]
    assert [n["text"] for n in edge["notes"]] == ["例句", "例句"]
    assert not client.get(path + "&chapter=b").json["edges"]


def test_core_focus_and_missing_source_stay_in_selected_chapter(archive):
    client, register, graphs = archive
    part = graphs["ppt"]["a"]
    for i in range(85):
        part["nodes"].append(dict(name=str(i)))
        part["edges"].append(dict(source="甲", type="应用", target=str(i)))
    assert register() == 0
    path = "/api/archive/" + client.get("/api/archive").json["version"] + "/ds"
    core = client.get(path).json
    assert len(core["nodes"]) == 80 and len(core["edges"]) == 79
    assert len(core["directory"]) == 88 and core["directory"][0]["name"] == "甲"
    assert len(client.get(path+"?scope=full").json["nodes"]) == 88
    assert not client.get(path+"?chapter=b&view=sub").json["nodes"]
    assert len(client.get(path+"?kind=contains").json["nodes"]) == 2
    assert len(client.get(path+"?focus=甲").json["nodes"]) == 9
    assert len(client.get(path+"?focus=甲&expand=1").json["nodes"]) == 87
    assert client.get(path+"?view=sub&chapter=b&focus=甲").status_code == 404
    for query in ("view=bad", "chapter=bad", "scope=bad", "kind=bad", "release_id=abc"):
        assert client.get(path+"?"+query).status_code == 400
    part["edges"][0]["target"] = "不存在"
    assert register() == 2
    assert len(client.get(path).json["nodes"]) == 80
