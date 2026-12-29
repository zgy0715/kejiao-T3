import json

from pptx import Presentation
import pytest

from kg_pipeline.__main__ import main


@pytest.fixture
def chapter(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
    monkeypatch.setenv("KG_DATA_DIR", str(data))
    slides, subs = tmp_path / "ppt", tmp_path / "sub"
    slides.mkdir()
    subs.mkdir()
    deck = Presentation()
    for text in ("封面", "甲", "乙", "丙", "结尾"):
        deck.slides.add_slide(deck.slide_layouts[6]).shapes.add_textbox(0, 0, 1000, 1000).text = text
    deck.save(slides / "unit.pptx")
    lectures = {}
    for day in (1, 2):
        name = f"2025-01-0{day}第1-2节.srt"
        (subs / name).write_text("1\n00:00:01,000 --> 00:00:02,000\n不应输出原文\n\n"
                                 "2\n00:00:03,000 --> 00:00:04,000\n甲\n\n"
                                 "3\n00:03:05,000 --> 00:03:06,000\n乙", "utf8")
        lectures[name] = [dict(first=2, chapter="one", pages=[["unit.pptx", day+1, day+2]],
                               basis="test", trial=day == 1)]
    cfg = dict(courses=dict(ds=dict(slides="ppt", subtitles="sub", decks={"unit.pptx": "one"},
                                    lectures=lectures)))
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(cfg), "utf8")
    args = ["--root", str(tmp_path), "--plan", str(plan)]
    assert main(["prepare", *args]) == 0
    capsys.readouterr()
    return ["audit-chapter", "--course", "ds", "--chapter", "one", *args]


def test_audit_separates_trial_from_overlapping_chapter(chapter, capsys):
    assert main(chapter) == 0
    output = capsys.readouterr().out
    assert "不应输出原文" not in output
    result = json.loads(output)
    deck, = result["decks"]
    assert deck["unmapped_pages"] == [1, 5]
    assert deck["shared_pages"] == [3]
    assert result["chapter_chunks"] == {"ppt": 3, "sub": 4}
    assert result["trial"]["requests"] == 12
    assert result["trial"]["max_attempts"] == 36
    assert result["trial"]["coverage"] == {"ppt": "unknown", "sub": "unknown"}
    assert len(result["lectures"]) == 2
    first = result["lectures"][0]
    assert first["date"] == "2025-01-01"
    assert first["segments"][0]["start_ms"] == 3000
    assert first["segments"][0]["end_ms"] == 186000
    assert first["segments"][0]["trial"]
    assert first["other_ranges"] == [["1", "1"]]
    assert first["issues"][0]["duration_ms"] == 181000
    assert first["video"] == "unavailable"


@pytest.mark.parametrize("change", ["source", "plan", "processed", "pointer", "unknown"])
def test_rejects_stale_or_unregistered_scope(chapter, tmp_path, capsys, change):
    pointer = tmp_path / "data/manifests/prepared.json"
    folder = tmp_path / "data/processed" / json.loads(pointer.read_text("utf8"))["dataset_version"]
    if change == "source":
        next((tmp_path / "sub").glob("*.srt")).write_text("changed", "utf8")
    elif change == "plan":
        plan = tmp_path / "plan.json"
        plan.write_text(plan.read_text("utf8").replace('"test"', '"new"'), "utf8")
    elif change == "processed":
        (folder / "issues.jsonl").write_text("", "utf8")
    elif change == "pointer":
        pointer.write_text('{"dataset_version":"../outside"}', "utf8")
    else:
        chapter[chapter.index("one")] = "missing"
    assert main(chapter) == 2
    assert not capsys.readouterr().out


def test_unpaired_teaching_segment_is_not_counted_as_paired(chapter, tmp_path, capsys):
    plan = tmp_path / "plan.json"
    config = json.loads(plan.read_text("utf8"))
    lesson = config["courses"]["ds"]["lectures"]["2025-01-02第1-2节.srt"]
    lesson[0]["last"] = 2
    lesson.append(dict(first=3, chapter="one", pages=[], basis="pending"))
    plan.write_text(json.dumps(config), "utf8")
    assert main(["prepare", *chapter[5:]]) == 0
    capsys.readouterr()
    assert main(chapter) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["chapter_chunks"]["sub"] == 4
    assert result["unpaired_sub_chunks"] == 1
    segment, pending = result["lectures"][1]["segments"]
    assert segment["chunks"] == pending["chunks"] == 1
    assert segment["shared_with_trial"] and not pending["shared_with_trial"]
    assert result["trial"]["requests"] == 12


def test_course_inventory_reports_all_assets_chapters_and_unassigned_ranges(chapter, tmp_path, capsys):
    plan = tmp_path / "plan.json"
    config = json.loads(plan.read_text("utf8"))
    deck = Presentation()
    deck.slides.add_slide(deck.slide_layouts[6]).shapes.add_textbox(0, 0, 1000, 1000).text = "另一章"
    deck.save(tmp_path / "ppt" / "other.pptx")
    config["courses"]["ds"]["decks"]["other.pptx"] = "two"
    lesson = config["courses"]["ds"]["lectures"]["2025-01-02第1-2节.srt"]
    lesson[0]["last"] = 2
    lesson.append(dict(first=3, chapter="one", pages=[], basis="pending"))
    plan.write_text(json.dumps(config), "utf8")
    args = chapter[5:]
    assert main(["prepare", *args]) == 0
    capsys.readouterr()
    assert main(["audit-courses", *args]) == 0
    output = capsys.readouterr().out
    assert "不应输出原文" not in output
    report = json.loads(output)
    course = report["courses"]["ds"]
    assert course["totals"]["files"] == 4
    assert course["totals"]["ppt_pages"] == 6
    assert course["totals"]["subtitle_entries"] == 6
    assert course["totals"]["unassigned_entries"] == 2
    assert course["totals"]["unpaired_entries"] == 1
    assert course["chapters"]["one"]["ppt"]["mapped_pages"] == 3
    assert course["chapters"]["one"]["ppt"]["shared_pages"] == 1
    assert course["chapters"]["one"]["sub"]["entries"] == 4
    assert course["chapters"]["one"]["sub"]["paired_entries"] == 3
    assert course["chapters"]["two"]["sub"]["entries"] == 0
    assert course["chapters"]["two"]["coverage"] == {"ppt": "unknown", "sub": "unknown"}
    assert len(course["unassigned_ranges"]) == 2
    assert len(course["unpaired_ranges"]) == 1
    assert len(course["files"]) == 4
    next((tmp_path / "sub").glob("*.srt")).write_text("changed", "utf8")
    assert main(["audit-courses", *args]) == 2
