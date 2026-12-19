import pytest

from kg_pipeline.preparation.readers import read_srt


def test_subtitles_preserve_original_multiline_text_and_report_bad_entries(tmp_path):
    path = tmp_path / "test.srt"
    path.write_text("1\r\n00:00:01,010 --> 00:00:03,020\r\n甲🧩\r\n乙\r\n\r\n"
                    "2\n00:00:02.900 --> 00:00:04.000\n重叠\n\n"
                    "4\n00:02:04,000 --> 00:02:05,000\n\n"
                    "5\n00:72:01,000 --> 00:72:03,000\n错\n\n"
                    "6\n00:02:09,000 --> 00:02:08,000\n倒序\n\n"
                    "7\n00:02:10,000 --> 00:02:12,000\n正常\n", encoding="utf-8-sig", newline="")
    rows, issues = read_srt(path)
    assert rows[0] == dict(entry_id="1", start_ms=1010, end_ms=3020, text="甲🧩\n乙")
    assert [r["entry_id"] for r in rows] == ["1", "2", "4", "7"]
    by_type = {issue["kind"]: issue for issue in issues}
    assert {"overlap", "sequence", "empty", "bad_timestamp", "reversed"} <= by_type.keys()
    assert by_type["gap"]["duration_ms"] == 120000
    assert by_type["bad_timestamp"]["block"] == 4
    assert by_type["reversed"]["block"] == 5
    path.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="empty"):
        read_srt(path)
