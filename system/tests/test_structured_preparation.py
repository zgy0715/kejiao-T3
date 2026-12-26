"""Behavior tests on fictional files, using their actual OOXML and SRT locations."""

from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import xml.etree.ElementTree as ET

from pptx import Presentation
from pptx.oxml import parse_xml
from pptx.util import Inches
from pptx.enum.shapes import MSO_CONNECTOR
from pptx.enum.chart import XL_CHART_TYPE
from pptx.chart.data import CategoryChartData
from PIL import Image
from io import BytesIO

from kg_pipeline.preparation.structured.slides import read_structured_slides


M = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def fixture_deck(tmp_path):
    ppt = Presentation()
    slide = ppt.slides.add_slide(ppt.slide_layouts[6])
    box = slide.shapes.add_textbox(0, 0, Inches(4), Inches(1))
    para = box.text_frame.paragraphs[0]
    para.add_run().text = "2"
    exponent = para.add_run()
    exponent.text = "j"
    exponent._r.get_or_add_rPr().set("baseline", "30000")
    para.add_run().text = "+1"
    para._p.append(parse_xml(f"""
       <m:oMath xmlns:m="{M}">
          <m:nary><m:naryPr><m:chr m:val="∑"/></m:naryPr>
            <m:sub><m:r><m:t>i=0</m:t></m:r></m:sub>
            <m:sup><m:r><m:t>n−1</m:t></m:r></m:sup>
            <m:e><m:sSub><m:e><m:r><m:t>x</m:t></m:r></m:e>
              <m:sub><m:r><m:t>i</m:t></m:r></m:sub></m:sSub></m:e>
          </m:nary>
       </m:oMath>"""))
    path = tmp_path / "fixture.pptx"
    ppt.save(path)
    return path


def locate(path, locator):
    with ZipFile(path) as package:
        element = ET.fromstring(package.read(locator["part"]))
    for index in locator["xml_path"]:
        element = element[index]
    assert sha256(ET.tostring(element)).hexdigest() == locator["xml_sha256"]
    return element


def test_native_formula_and_baseline_are_separate_from_legacy_text(tmp_path):
    path = fixture_deck(tmp_path)
    before = path.read_bytes()
    result = read_structured_slides(path)
    page, = result["pages"]
    assert page["legacy_text"] == "2j+1"
    formula, = [o for o in page["objects"] if o["kind"] == "formula"]
    assert formula["latex"] == r"\sum_{i=0}^{n-1} x_{i}"
    assert formula["status"] == "parsed"
    assert locate(path, formula["locator"]).tag == f"{{{M}}}oMath"
    paragraph, = [o for o in page["objects"] if o["kind"] == "paragraph"]
    assert paragraph["text"] == "2j+1"
    assert paragraph["formatted"] == "2^{j}+1"
    assert paragraph["legacy_span"] == [0, 4]
    assert result["source_sha256"] == sha256(before).hexdigest()
    assert path.read_bytes() == before


def test_native_tables_connectors_code_and_embedded_picture_keep_their_object_locations(tmp_path):
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    first = slide.shapes.add_textbox(0, 0, Inches(2), Inches(1))
    first.text = "节点甲"
    second = slide.shapes.add_textbox(Inches(3), 0, Inches(2), Inches(1))
    second.text = "节点乙"
    edge = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, 0, 0, Inches(3), 0)
    edge.begin_connect(first, 0)
    edge.end_connect(second, 0)
    edge._element.spPr.get_or_add_ln().append(parse_xml(
        '<a:tailEnd xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" type="triangle"/>'))
    table = slide.shapes.add_table(2, 2, 0, Inches(2), Inches(4), Inches(2)).table
    table.cell(0, 0).text = "指标"
    table.cell(0, 0).merge(table.cell(0, 1))
    table.cell(1, 0).text = "总量"
    table.cell(1, 1).text = "12"
    code = slide.shapes.add_textbox(0, Inches(4), Inches(5), Inches(2))
    code.text = "SELECT department, COUNT(*)\n    FROM records\nGROUP BY department;"
    image = BytesIO()
    Image.new("RGB", (20, 16), "red").save(image, "PNG")
    slide.shapes.add_picture(image, 0, Inches(6))
    path = tmp_path / "objects.pptx"
    deck.save(path)
    page, = read_structured_slides(path)["pages"]
    table_row, = [o for o in page["objects"] if o["kind"] == "table"]
    assert table_row["rows"][0][0]["grid_span"] == 2
    assert table_row["rows"][0][1]["horizontal_merge"]
    assert table_row["rows"][1][1]["text"] == "12"
    assert locate(path, table_row["rows"][1][1]["locator"]).tag.endswith("}tc")
    connector, = [o for o in page["objects"] if o["kind"] == "connector"]
    assert connector["start_connection"]["shape_id"] == first.shape_id
    assert connector["end_connection"]["shape_id"] == second.shape_id
    assert connector["end_arrow"] == "triangle"
    code_obj, = [o for o in page["objects"] if o["kind"] == "code"]
    assert code_obj["text"] == code.text
    assert code_obj["language_hint"] == "sql"
    picture, = [o for o in page["objects"] if o["kind"] == "image"]
    assert picture["status"] == "located"
    assert picture["resources"][0]["sha256"] == sha256(image.getvalue()).hexdigest()
    assert picture["locator"]["page_no"] == 1
    assert locate(path, picture["locator"]).tag.endswith("}pic")


def test_opaque_objects_and_unsupported_math_have_clear_status_and_chart_cache_is_preserved(tmp_path):
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    data = CategoryChartData()
    data.categories = ["甲", "乙"]
    data.add_series("次数", (2, 7))
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, 0, 0, Inches(3), Inches(2), data)
    slide.shapes.add_ole_object(BytesIO(b"synthetic embedded payload"), "Equation.3",
                                Inches(4), 0, Inches(1), Inches(1))
    box = slide.shapes.add_textbox(0, Inches(3), Inches(4), Inches(1))
    box.text_frame.paragraphs[0]._p.append(parse_xml(
        f'<m:oMath xmlns:m="{M}"><m:phant><m:e><m:r><m:t>z</m:t></m:r></m:e></m:phant></m:oMath>'))
    path = tmp_path / "chart.pptx"
    deck.save(path)
    page, = read_structured_slides(path)["pages"]
    chart, = [o for o in page["objects"] if o["kind"] == "chart"]
    assert chart["series"][0]["categories"] == [{"index": 0, "value": "甲"}, {"index": 1, "value": "乙"}]
    assert chart["series"][0]["values"] == [{"index": 0, "value": "2"}, {"index": 1, "value": "7"}]
    assert chart["status"] == "parsed"
    embedded, = [o for o in page["objects"] if o["kind"] == "embedded"]
    assert embedded["prog_id"] == "Equation.3" and embedded["status"] == "pending"
    assert embedded["resources"][0]["sha256"] == sha256(b"synthetic embedded payload").hexdigest()
    assert embedded["preview_resources"]
    formula, = [o for o in page["objects"] if o["kind"] == "formula"]
    assert formula["status"] == "partial"
    assert "unsupported_phant" in formula["issues"]
    assert locate(path, formula["locator"]).tag.endswith("}oMath")


def test_subtitle_groups_are_continuous_and_corrected_text_still_maps_to_original_words(tmp_path):
    from kg_pipeline.preparation.plan import Part
    from kg_pipeline.preparation.segments import trace
    from kg_pipeline.preparation.structured.subtitles import read_structured_subtitles

    path = tmp_path / "lesson.srt"
    path.write_text(
        "1\n00:00:01,000 --> 00:00:02,000\n折班查找要求表有序。\n\n"
        "2\n00:00:02,100 --> 00:00:03,000\n然后比较中间位置。\n\n"
        "3\n00:00:03,100 --> 00:00:04,000\n下面讨论另一种算法。\n\n"
        "4\n00:00:20,000 --> 00:00:21,000\n首先检查输入\n\n"
        "5\n00:00:21,100 --> 00:00:22,000\n然后开始计算\n\n"
        "6\n00:00:22,100 --> 00:00:23,000\n未分配教学段的内容\n", encoding="utf8")
    parts = [Part(first=1, last=4, chapter="c1", pages=[], basis="合成教学段"),
             Part(first=5, last=5, chapter="c2", pages=[], basis="下一段")]
    rules = [dict(variant="折班查找", term="折半查找", context=["有序"], block=[], reason="合成规则")]
    before = path.read_bytes()
    result = read_structured_subtitles(path, "demo", parts=parts, rules=rules)
    assert [[str(n) for n in g["entry_ids"]] for g in result["groups"]] == [
        ["1", "2"], ["3"], ["4"], ["5"], ["6"]]
    assert result["groups"][4]["chapter_ids"] == []
    assert result["entries"][0]["text"] == "折班查找要求表有序。"
    assert result["groups"][0]["reading_text"] == "折半查找要求表有序。\n然后比较中间位置。"
    pair, = result["groups"][0]["mapped_chunks"]
    proof = trace(pair["chunk"], pair["offsets"], 0, 4)
    assert proof["quote"] == "折班查找"
    assert proof["time_refs"][0]["entry_id"] == "1"
    assert result["edits"][0]["before"] == "折班查找"
    assert result["source_sha256"] == sha256(before).hexdigest()
    assert path.read_bytes() == before


def test_course_audit_accounts_for_all_files_and_keeps_existing_inputs_read_only(tmp_path, capsys):
    import json
    from kg_pipeline.__main__ import main

    slides = tmp_path / "slides"
    subtitles = tmp_path / "subtitles"
    slides.mkdir()
    subtitles.mkdir()
    fixture = fixture_deck(slides)
    (slides / "old.ppt").write_bytes(b"synthetic legacy input")
    (subtitles / "lecture.srt").write_text(
        "1\n00:00:01,000 --> 00:00:02,000\n第一条字幕。\n", encoding="utf8")
    manifest = tmp_path / "plan.json"
    manifest.write_text(json.dumps({"courses": {"demo": {
        "slides": "slides", "subtitles": "subtitles",
        "decks": {fixture.name: "c1"}, "lectures": {
            "lecture.srt": [{"first": 1, "last": 1, "chapter": "c1", "pages": [], "basis": "synthetic"}]}}}}),
        encoding="utf8")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert main(["audit-structure", "--root", str(tmp_path), "--plan", str(manifest)]) == 0
    result = json.loads(capsys.readouterr().out)
    counts = result["courses"]["demo"]
    assert counts["files"] == 3 and counts["slides"] == 1 and counts["subtitle_entries"] == 1
    assert counts["file_status"] == {"parsed": 2, "legacy_pending": 1}
    assert counts["legacy_text_matches"] == 1
    assert counts["verified_xml_locations"] >= 2
    assert counts["verified_subtitle_entries"] == 1
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == before


def test_superscript_spanning_runs_fullwidth_delimiters_and_private_glyphs(tmp_path):
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    box = slide.shapes.add_textbox(0, 0, Inches(4), Inches(1))
    paragraph = box.text_frame.paragraphs[0]
    paragraph.add_run().text = "2"
    for value in ("j", "-", "1"):
        run = paragraph.add_run()
        run.text = value
        run._r.get_or_add_rPr().set("baseline", "30000")
    paragraph._p.append(parse_xml(
        f'<m:oMath xmlns:m="{M}"><m:d><m:dPr><m:begChr m:val="（"/><m:endChr m:val="）"/></m:dPr>'
        '<m:e><m:r><m:t>ℝ</m:t></m:r></m:e></m:d></m:oMath>'))
    paragraph._p.append(parse_xml(
        f'<m:oMath xmlns:m="{M}"><m:r><m:t>\uf0ce</m:t></m:r></m:oMath>'))
    path = tmp_path / "math.pptx"
    deck.save(path)
    page, = read_structured_slides(path)["pages"]
    text, = [o for o in page["objects"] if o["kind"] == "paragraph"]
    assert text["formatted"] == "2^{j-1}"
    first, second = [o for o in page["objects"] if o["kind"] == "formula"]
    assert first["latex"] == r"\left(\mathbb{R}\right)"
    assert first["status"] == "parsed"
    assert second["status"] == "partial"
    assert "private_use_symbol" in second["issues"]
    assert second["raw_math_text"] == "\uf0ce"


def test_bad_deck_is_reported_while_other_course_files_are_still_validated(tmp_path, capsys):
    import json
    from kg_pipeline.__main__ import main

    slides, subs = tmp_path / "slides", tmp_path / "subs"
    slides.mkdir()
    subs.mkdir()
    (slides / "broken.pptx").write_bytes(b"not a zip package")
    (subs / "cue.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\n原文。\n", encoding="utf8")
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps({"courses": {"demo": {"slides": "slides", "subtitles": "subs"}}}), encoding="utf8")
    assert main(["audit-structure", "--root", str(tmp_path), "--plan", str(plan)]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["courses"]["demo"]["file_status"] == {"failed": 1, "parsed": 1}
    assert result["courses"]["demo"]["verified_subtitle_entries"] == 1


def test_slide_order_is_the_presentation_order_and_unknown_subtitle_ranges_never_merge(tmp_path):
    from kg_pipeline.preparation.structured.subtitles import read_structured_subtitles

    deck = Presentation()
    for value in ("第一张原页", "第二张原页"):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_textbox(0, 0, Inches(4), Inches(1)).text = value
    order = deck.slides._sldIdLst
    order.insert(0, order[-1])
    path = tmp_path / "changed-order.pptx"
    deck.save(path)
    pages = read_structured_slides(path)["pages"]
    assert [p["legacy_text"] for p in pages] == ["第二张原页", "第一张原页"]
    assert pages[0]["part"].endswith("slide2.xml")
    path = tmp_path / "unknown.srt"
    path.write_text("1\n00:00:01,000 --> 00:00:02,000\n先读数据\n\n"
                    "2\n00:00:02,001 --> 00:00:03,000\n然后计算\n", encoding="utf8")
    report = read_structured_subtitles(path, "demo")
    assert [g["entry_ids"] for g in report["groups"]] == [["1"], ["2"]]


def test_spoken_question_and_answer_stay_together_but_a_new_implementation_topic_starts_a_group(tmp_path):
    from kg_pipeline.preparation.plan import Part
    from kg_pipeline.preparation.structured.subtitles import read_structured_subtitles

    file = tmp_path / "question.srt"
    file.write_text("1\n00:00:01,000 --> 00:00:02,000\n如果没有命中，那又是什么？\n\n"
                    "2\n00:00:02,010 --> 00:00:03,000\n这种情况叫未命中。\n\n"
                    "3\n00:00:03,010 --> 00:00:04,000\n那么它实现的时候先建立索引。\n",
                    encoding="utf8")
    part = Part(first=1, last=3, chapter="c1", pages=[], basis="synthetic")
    report = read_structured_subtitles(file, "demo", parts=[part])
    assert [g["entry_ids"] for g in report["groups"]] == [["1", "2"], ["3"]]
