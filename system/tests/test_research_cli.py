import csv
import json
from pathlib import Path

from kg_pipeline.__main__ import main


def test_demo_exports_rebuildable_data_and_separate_review(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path))
    assert main(["research", "demo"]) == 0
    result = json.loads(capsys.readouterr().out)
    folder = Path(result["directory"])
    review = json.loads(Path(result["review"]).read_text("utf8"))
    report = json.loads((folder / "analysis.json").read_text("utf8"))
    chart = (folder / "types.svg").read_text("utf8")
    assert report["comparison"]["comparison_id"] in chart
    assert "应用" in chart and "包含" in chart
    assert review["comparison_id"] == report["comparison"]["comparison_id"]
    assert review["summary"]["completed"] == 2
    assert review["summary"]["all_results"]["ppt_support_not_found"]["count"] == 2
    with (folder / "candidates.csv").open(encoding="utf-8-sig") as stream:
        rows = list(csv.DictReader(stream))
    assert [r["id"] for r in rows] == report["comparison"]["raw_diff"]
    assert all(r["comparison_id"] == review["comparison_id"] for r in rows)
    assert main(["research", "verify", str(folder)]) == 0
    assert main(["research", "recount", str(folder), "--round", "1",
                 "--config", str(folder / "absent.json")]) == 2
    capsys.readouterr()
    assert main(["research", "demo"]) == 0
    assert json.loads(capsys.readouterr().out)["directory"] == str(folder)
    (folder / "metrics.csv").write_text("changed", "utf8")
    assert main(["research", "verify", str(folder)]) == 2
    assert main(["research", "demo"]) == 2
    assert (folder / "metrics.csv").read_text("utf8") == "changed"
