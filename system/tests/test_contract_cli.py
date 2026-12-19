import json

from kg_pipeline.__main__ import main


def test_cli_checks_json_bundles_and_schema_without_config_or_data(tmp_path, samples, monkeypatch, capsys):
    monkeypatch.setenv("KG_PORT", "not-needed")
    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path / "uncreated"))
    path = tmp_path / "样例.json"
    path.write_text(json.dumps(samples["Asset"]), "utf-8")
    assert main(["validate", str(path)]) == 0
    assert "Asset" in capsys.readouterr().out
    path.write_text(json.dumps([samples["Chunk"], samples["Asset"]]), "utf-8")
    assert main(["validate", str(path)]) == 0
    path.write_text(json.dumps([samples["Chunk"]]), "utf-8")
    assert main(["validate", str(path)]) == 1
    assert "asset:ds:deck" in capsys.readouterr().err
    path.write_text(json.dumps(samples["Asset"] | {"page_no": 0, "local_path": "private"}), "utf-8")
    assert main(["validate", str(path)]) == 1
    err = capsys.readouterr().err
    assert "page_no" in err and "private" not in err
    for content in ('{"a":1,"a":2}', 'NaN', '{'):
        path.write_text(content, "utf-8")
        assert main(["validate", str(path)]) == 2
    assert main(["validate", str(tmp_path / "missing.json")]) == 2
    assert main(["schema"]) == 0
    assert "Evidence" in json.loads(capsys.readouterr().out)["$defs"]
    assert not (tmp_path / "uncreated").exists()
