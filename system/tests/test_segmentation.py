import pytest

from kg_pipeline.contracts import validate_record
from kg_pipeline.preparation.segments import make_chunks, trace

RULES = [{"term": "二叉排序树", "variant": "二叉排序数", "context": ["查找", "插入"],
          "block": ["数量"], "reason": "fixture", "aliases": ["BST"]}]


def entry(i, text):
    return dict(entry_id=str(i), start_ms=i * 1000, end_ms=i * 1000 + 900, text=text)


def build(rows, kind="sub"):
    return make_chunks(rows, "ds", "asset:ds:test", kind, "version", ["chapter:ds:5"], RULES)


def test_trace_retains_negation_code_and_raw_subtitle_positions():
    rows = [entry(1, "嗯。"), entry(2, "查找二叉排序数"), entry(3, "不可省略 x != 0 AND y <> 1"),
            entry(4, "数量二叉排序数")]
    chunks, edits = build(rows)
    chunk, mapping = chunks[0]
    validate_record(chunk)
    assert chunk["text"] == "查找二叉排序树不可省略 x != 0 AND y <> 1数量二叉排序数"
    assert [e["action"] for e in edits] == ["filler", "corrected", "ambiguous"]
    assert edits[1]["before"] == "二叉排序数" and edits[1]["after"] == "二叉排序树"
    proof = trace(chunk, mapping, 2, 8)
    assert proof["quote"] == "二叉排序数不"
    assert [t["entry_id"] for t in proof["time_refs"]] == ["2", "3"]
    assert proof["original_spans"][0]["start"] == 2
    assert proof["original_spans"][1]["end"] == 1
    with pytest.raises(ValueError):
        trace(chunk, mapping, 0, 999)
    assert build([entry(1, "数和二叉排序数")])[0][0][0]["text"] == "数和二叉排序数"


def test_hard_limits_and_original_offsets_for_long_pages_and_subtitles():
    body = "甲" * 3200 + "\n" + "乙" * 4300
    chunks, _ = build([dict(page_no=9, text=body)], "ppt")
    assert "".join(c["text"] for c, _ in chunks) == body
    assert max(len(c["text"]) for c, _ in chunks) <= 4000
    assert chunks[1][0]["source_spans"][0]["start"] == 3201
    chunks, _ = build([entry(1, "甲"*7300)])
    assert sum(len(c["text"]) for c, _ in chunks) == 7300
    for c, m in chunks:
        assert len(c["text"]) <= 3500
        assert all(n <= 600 for n in m["unit_lengths"])
        assert trace(c, m, 0, len(c["text"]))["quote"] == c["text"]
    chunks, _ = build([entry(1, "甲"*350+"。"), entry(2, "乙"*275)])
    assert chunks[0][1]["unit_lengths"] == [351, 275]
