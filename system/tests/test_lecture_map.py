"""Exercise the version-pinned lesson map and reading interfaces using the existing fictional publication."""

import json

from test_web_release import client, sample


def install_layout(client, tmp_path):
    meta, = client.get("/api/meta").json["courses"]
    graph = client.get("/api/graph").json
    edge = next(e for e in graph["edges"] if set(e["sources"]) == {"ppt", "sub"})
    nodes = {n["id"]: n for n in graph["nodes"]}
    a, _, b = edge["key"]
    proof = next(p for p in client.get(f"/api/relations/{edge['id']}/evidence").json["items"] if p["source"] == "ppt")
    preference = dict(owner_id=edge["id"], evidence_id=proof["evidence_id"], highlight=proof["quote"])
    lesson = dict(id="lesson-1", title="样例第一讲", chapter_id=nodes[a]["chapter"], start_id=a,
                  question="从哪里开始？", compact_height=600,
                  groups=[dict(id="theme", title="主题", tone="green", desktop=[2, 2, 96, 96], compact=[2, 2, 96, 96])],
                  nodes=[dict(concept_id=cid, group="theme", display=nodes[cid]["name"], style="major" if cid == a else "normal",
                              desktop=[25 + 50*i, 50], compact=[50, 25 + 50*i], reading=[]) for i, cid in enumerate((a, b))],
                  edges=[dict(relation_id=edge["id"], label="阅读联系", desktop=[50, 50], compact=[50, 50], reading=[preference])])
    index = dict(version="lecture-map-1", releases={meta["release_id"]: [lesson]})
    path = tmp_path / "indexes" / "lecture-maps.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(index, ensure_ascii=False), "utf8")
    return meta, graph, edge, proof, path, index


def test_lesson_layout_uses_pinned_real_ids_and_resolves_evidence(client, tmp_path):
    assert client.get("/api/lecture-map").json["available"] is False
    meta, graph, edge, proof, _, _ = install_layout(client, tmp_path)
    p = dict(release_id=meta["release_id"], snapshot_id=meta["views"]["merged"], view="merged")
    result = client.get("/api/lecture-map", query_string=p).json
    assert result["available"] is True
    assert result["layout"]["scope_level"] == "lecture"
    assert result["total_nodes"] == len(graph["nodes"])
    assert {n["concept_id"] for n in result["layout"]["nodes"]} == set(edge["key"][::2])
    assert result["layout"]["edges"][0]["relation_id"] == edge["id"]
    read = client.get("/api/lecture-reading", query_string=p | {"relation_id": edge["id"]}).json
    assert read["kind"] == "relation"
    assert read["items"][0]["quote"] == proof["quote"]
    assert read["items"][0]["highlight"] == proof["quote"]
    assert read["items"][0]["reading_role"] == "relation"
    assert read["items"][0]["original_spans"] == proof["original_spans"]
    other = p | {"view": "sub", "snapshot_id": meta["views"]["sub"]}
    layout = client.get("/api/lecture-map", query_string=other).json["layout"]
    assert layout["edges"][0]["label"] is None  # review label was tied to a PPT original
    sub = client.get("/api/lecture-reading", query_string=other | {"relation_id": edge["id"]}).json
    assert all(r["source"] == "sub" for r in sub["items"])
    assert client.get("/api/lecture-reading", query_string=other | {"snapshot_id": meta["views"]["merged"],
        "relation_id": edge["id"]}).status_code == 409


def test_chapter_layout_declares_chapter_reading_scope(client, tmp_path):
    meta, _, _, _, path, index = install_layout(client, tmp_path)
    index["releases"][meta["release_id"]][0]["scope_level"] = "chapter"
    path.write_text(json.dumps(index, ensure_ascii=False), "utf8")
    result = client.get("/api/lecture-map").json
    assert result["available"] is True
    assert result["layout"]["scope_level"] == "chapter"


def test_lesson_index_refreshes_after_same_size_atomic_replacement(client, tmp_path):
    import os

    meta, _, _, _, path, index = install_layout(client, tmp_path)
    assert client.get("/api/lecture-map").json["layout"]["title"] == "样例第一讲"
    stat = path.stat()
    index["releases"][meta["release_id"]][0]["title"] = "样例第二讲"
    replacement = path.with_suffix(".new")
    replacement.write_text(json.dumps(index, ensure_ascii=False), "utf8")
    os.utime(replacement, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert replacement.stat().st_size == stat.st_size
    os.replace(replacement, path)
    assert client.get("/api/lecture-map").json["layout"]["title"] == "样例第二讲"


def test_lecture_layout_flags_and_invalid_evidence_do_not_become_learning_links(client, tmp_path):
    meta, _, edge, proof, path, index = install_layout(client, tmp_path)
    note = tmp_path / "indexes" / "trial-notes.json"
    note.write_text(json.dumps({"release_id": meta["release_id"], "notes": {edge["id"]: "方向待核"}}, ensure_ascii=False), "utf8")
    result = client.get("/api/lecture-map").json
    assert result["available"] is True and not result["layout"]["edges"]
    read = client.get("/api/lecture-reading", query_string={"relation_id": edge["id"]}).json
    assert read["warning"] == "方向待核"
    assert read["items"][0]["reading_role"] == "pending"
    # Editing a presentation preference cannot point to another, ungrounded quote.
    index["releases"][meta["release_id"]][0]["edges"][0]["reading"][0]["highlight"] = "不存在的原句"
    path.write_text(json.dumps(index, ensure_ascii=False), "utf8")
    assert client.get("/api/lecture-map").status_code == 409


def test_lecture_reference_remains_a_reference_and_uses_an_incident_relation(client, tmp_path):
    _, graph, _, _, _, _ = install_layout(client, tmp_path)
    reference = next(n for n in graph["nodes"] if not n["explained"] and any(n["id"] in e["key"][::2] for e in graph["edges"]))
    read = client.get("/api/lecture-reading", query_string={"concept_id": reference["id"]}).json
    assert read["explained"] is False
    assert read["items"] and all(i["reading_role"] == "reference" for i in read["items"])
    incident = {e["id"] for e in graph["edges"] if reference["id"] in e["key"][::2]}
    for item in read["items"]:
        assert item["owner_id"] in incident
        original = client.get(f"/api/relations/{item['owner_id']}/evidence").json["items"]
        assert any(p["evidence_id"] == item["evidence_id"] and p["original_spans"] == item["original_spans"] for p in original)
