from hashlib import sha256
import json

import pytest

from app import create_app
from kg_pipeline.config import Settings
from kg_pipeline.contracts import stable_id
from kg_pipeline.llm.plan import digest
from kg_pipeline.llm.storage import save
from kg_pipeline.portal.release import publish, read
from kg_pipeline.research import analyze
from kg_pipeline.research.demo import graphs
from kg_pipeline.research.export import export


@pytest.fixture
def retrospective(tmp_path):
    sources = graphs(tmp_path)
    standard = analyze(*sources)
    exported = export(tmp_path, sources, standard)
    release = publish(tmp_path / "releases", exported, None, None)
    bundle = read(tmp_path / "releases", release["release_id"])
    chapter_id, = standard["snapshot"]["chapter_ids"]
    chapter = chapter_id.split(":")[-1]
    selected = {kind: [r["chunk_id"] for r in bundle["records"] if r["record_type"] == "Chunk"
                       and r["source_kind"] == kind] for kind in ("ppt", "sub")}
    scope = dict(protocol="retrospective-strata-1", course="ds", chapters=[chapter],
                 controls=dict(provider="fixture", model="research-fixture-1"),
                 selected_chunks={chapter: sum(map(len, selected.values()))},
                 full_chapter_coverage=dict(ppt="partial", sub="partial"), material_scope="合成所选材料",
                 author_chapter_order="按课件编号", development_overlap=False)
    sid = stable_id("scope", "ds", [scope["protocol"], scope])
    scope["study_scope_id"] = sid
    projection = dict(status="retrospective_chapter_complete", study_scope_id=sid, judgment_requests_pending=0,
        sources={kind: dict(snapshot_id=next(r["snapshot_id"] for r in bundle["records"]
                      if r["record_type"] == "Snapshot" and r["source_kind"] == kind), chunks=chunks)
                 for kind, chunks in selected.items()})
    comparison = stable_id("comparison", "ds", [scope["protocol"], sid, {chapter: digest(projection)}])
    nodes = {n["id"]: {k: n[k] for k in ("names", "primary_chapter", "chapters")} for n in standard["nodes"]}
    rows, candidates = [], []
    for edge in standard["edges"]:
        key = edge["key"]
        groups = [dict(g, chapter=chapter, source=s["source"], source_snapshot_id=s["source_snapshot_id"])
                  for s in edge["sources"] for g in s["groups"]]
        rows.append(dict(id=stable_id("relation", "ds", [comparison, key]), key=key, state=edge["state"], groups=groups))
        if edge["state"] == "subtitle_only_candidate":
            primary = [nodes[n]["primary_chapter"] for n in key[::2]]
            candidates.append(dict(id=stable_id("relation", "ds", [comparison, "subtitle_candidate", key]), key=key,
                occurrence_chapters=[chapter], evidence_ids=sorted({eid for g in groups for eid in g["evidence_ids"]}),
                primary_chapters=primary, cross_chapter=primary[0] != primary[1] if all(primary) else None))
    stats = dict(sources={kind: {k: standard["statistics"][kind]["counts"][k] for k in ("K", "R", "V", "E")}
                          for kind in ("ppt", "sub")}, shared_edges=2, ppt_only_in_projection=1, sub_only_in_projection=2)
    report = dict(status="retrospective_selected_materials_complete", protocol="chapter_stratified_reuse",
                  pending_semantic_requests=0, study_scope=scope, comparison_id=comparison, nodes=nodes,
                  edges=rows, candidates=candidates, course_statistics=stats, chapter_statistics={chapter: stats})
    directory = tmp_path / "study"
    directory.mkdir()
    save(directory / "analysis.json", report)
    save(directory / "projection.json", projection)
    files = {"metrics.csv": "metric,value\nshared,2\n", "edges.csv": "id\n", "candidates.csv": "id\n", "types.svg": "<svg/>"}
    for name, content in files.items():
        (directory / name).write_text(content, "utf8")
    save(directory / "checksums.local.json", {name: sha256((directory / name).read_bytes()).hexdigest()
         for name in (*files, "analysis.json")})
    index = tmp_path / "study-registration.json"
    save(index, dict(version="retrospective-studies-1", studies=[dict(comparison_id=comparison,
        course_id="ds", exports="study", review=None, chapters={chapter: dict(title="示例章",
            release_id=release["release_id"], projection="study/projection.json")})]))
    return index, report, directory


def test_research_portal_reads_fixed_study_and_original_evidence(tmp_path, retrospective):
    from kg_pipeline.portal.retrospective import register

    index, report, directory = retrospective
    client = create_app(Settings(tmp_path)).test_client()
    assert client.get("/api/studies").json == {"items": []}
    register(tmp_path, index)
    comparison = report["comparison_id"]
    (item,) = client.get("/api/studies?course=ds").json["items"]
    assert item["comparison_id"] == comparison
    assert client.get("/api/studies?course=db").json == {"items": []}
    path = "/api/studies/" + comparison
    overview = client.get(path).json
    assert overview["statistics"]["shared_edges"] == 2
    assert overview["scope"]["coverage"] == {"ppt": "partial", "sub": "partial"}
    assert overview["scope"]["ppt_pages"] == overview["scope"]["subtitle_entries"] == 1
    assert len(overview["relations"]) == 5
    candidate = next(c for c in overview["relations"] if c["state"] == "subtitle_only_candidate")
    assert candidate["review"]["status"] == "pending"
    response = client.get(path + "/relations/" + candidate["id"])
    assert response.status_code == 200 and "local_path" not in response.text
    detail = response.json
    proof = detail["groups"][0]["evidence"][0]
    assert proof["source"] == "sub" and proof["time_refs"] and proof["quote"]
    assert proof["release_id"].startswith("release:ds:")
    assert client.get(path + "/relations/wrong").status_code == 404
    csv = client.get(path + "/export?format=candidates")
    assert csv.status_code == 200 and candidate["candidate_id"] in csv.text and "pending" in csv.text
    assert client.get(path + "/export?format=../secret").status_code == 400
    (directory / "analysis.json").write_text("{}", "utf8")
    assert client.get(path).status_code == 409
