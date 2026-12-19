import json
from pathlib import Path

from pptx import Presentation
from pptx.util import Inches

from kg_pipeline.__main__ import main
from kg_pipeline.contracts import validate_bundle


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_prepare_separates_chapters_and_preserves_last_good_run(tmp_path, monkeypatch):
    root, out = tmp_path / "sources", tmp_path / "data"
    monkeypatch.setenv("KG_DATA_DIR", str(out))
    decks, subs = root / "ppt", root / "sub"
    decks.mkdir(parents=True)
    subs.mkdir()
    ppt = Presentation()
    for line in ("甲", "乙", "丙"):
        ppt.slides.add_slide(ppt.slide_layouts[6]).shapes.add_textbox(0, 0, Inches(3), Inches(1)).text = line
    ppt.save(decks / "test.pptx")
    (decks / "old.ppt").write_bytes(b"legacy")
    (subs / "lecture.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n之前\n\n"
        "2\n00:00:03,000 --> 00:00:04,000\n甲\n\n3\n00:00:05,000 --> 00:00:06,000\n乙\n\n"
        "4\n00:00:06,000 --> 00:00:07,000\n丙", encoding="utf-8")
    plan = {"courses": {"ds": {"slides": "ppt", "subtitles": "sub",
        "decks": {"test.pptx": "one"}, "lectures": {"lecture.srt": [
            {"first": 2, "last": 3, "chapter": "one", "pages": [["test.pptx", 1, 2]],
             "basis": "sample", "trial": True},
            {"first": 4, "last": 4, "chapter": "two", "pages": [], "basis": "sample"}]}}}}
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), "utf-8")
    cmd = ["prepare", "--root", str(root), "--plan", str(path)]
    assert main(cmd) == 0
    pointer = out / "manifests/prepared.json"
    version = load(pointer)["dataset_version"]
    folder = out / "processed" / version
    assert len(load(folder / "assets.json")) == 3
    report = load(folder / "quality.json")
    assert {a["status"] for a in report["files"]} == {"parsed", "legacy_pending"}
    pilot = load(folder / "trial.json")
    validate_bundle(pilot)
    assert [row["text"] for row in pilot if row["record_type"] == "Chunk"] == ["甲", "乙", "甲乙"]
    assert load(folder / "lectures.json")[0]["video_asset_id"] is None
    assert main(cmd) == 0 and load(pointer)["dataset_version"] == version
    (decks / "broken.pptx").write_bytes(b"bad")
    assert main(cmd) == 1
    assert load(pointer)["dataset_version"] == version
    assert any(row["status"] == "failed" for row in load(out / "manifests/last-check.json")["files"])
    plan["courses"]["ds"]["lectures"]["lecture.srt"][0]["last"] = 5
    path.write_text(json.dumps(plan), "utf-8")
    assert main(cmd) != 0
    assert load(pointer)["dataset_version"] == version
