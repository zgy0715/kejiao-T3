import json
from pathlib import Path

from kg_pipeline.__main__ import main
from kg_pipeline.config import ROOT


def test_graph_demo_resumes_and_exports_independent_immutable_snapshots(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path))
    assert main(["graph", "estimate", "--bundle", str(ROOT / "configs/llm.demo.json")]) == 0
    assert json.loads(capsys.readouterr().out)["requests"] == 6
    assert not list(tmp_path.iterdir())
    assert main(["graph", "demo", "--limit", "7"]) == 1
    assert not (tmp_path / "snapshots").exists()
    capsys.readouterr()
    assert main(["graph", "demo"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["graphs"]["sub"]["counts"] == {"K": 1, "R": 1, "V": 2, "E": 1, "with_reference": 1}
    path = Path(first["graphs"]["sub"]["path"])
    assert main(["graph", "verify", str(path)]) == 0
    capsys.readouterr()
    assert main(["graph", "demo"]) == 0
    assert json.loads(capsys.readouterr().out)["graphs"] == first["graphs"]
    edited = json.loads(path.read_text("utf8"))
    edited["counts"]["K"] = 99
    path.write_text(json.dumps(edited), "utf8")
    assert main(["graph", "verify", str(path)]) == 2
    assert main(["graph", "demo"]) == 2
    assert json.loads(path.read_text("utf8"))["counts"]["K"] == 99
def test_snapshot_identity_covers_mapping_metadata(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path))
    assert main(["graph", "demo"]) == 0
    path = Path(json.loads(capsys.readouterr().out)["graphs"]["ppt"]["path"])
    graph = json.loads(path.read_text("utf8"))
    graph["records"][-1]["mapping_version"] = "mapping:ds:other"
    path.write_text(json.dumps(graph), "utf8")
    assert main(["graph", "verify", str(path)]) == 2
def test_graph_no_online_flag_or_zero_budget_does_not_send(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path))
    path = tmp_path / "config.json"
    path.write_text(json.dumps(dict(provider="test", endpoint="https://example.invalid/chat",
                                    model="mock", budget_cny="0")), "utf8")
    args = ["graph", "run", "--config", str(path), "--bundle", str(ROOT / "configs/llm.demo.json")]
    assert main(args) == 2
    assert not (tmp_path / "runs").exists()
    assert main([*args, "--online"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["jobs"][0]["attempts"] == 0
    assert result["graphs"] == {}
