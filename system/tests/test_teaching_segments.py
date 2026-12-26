from kg_pipeline.teaching.segments import inspect_excerpt


def page(body, quote, *, offset=100):
    span = dict(page_no=7, start=offset, end=offset + len(body), original_text=body)
    chunk = dict(source_kind="ppt", chunk_id="c", asset_id="a", source_spans=[span], text=body)
    left = offset + body.index(quote)
    evidence = dict(chunk_id="c", asset_id="a", valid=True, quote=quote, original_spans=[
        dict(page_no=7, start=left, end=left + len(quote))])
    return chunk, evidence


def test_list_introduction_recovers_the_conditions_and_stops_before_the_next_topic():
    intro = "候选码应满足如下条件：\n"
    whole = intro + "能唯一确定一行\n任一真子集均不满足唯一性"
    chunk, proof = page(whole + "\n外码\n用来引用另一个表。", intro)
    check = inspect_excerpt(chunk, proof)
    assert "list_truncated" in check["issues"]
    assert check["candidate"] == dict(
        quote=whole, original_spans=[dict(page_no=7, start=100, end=100 + len(whole))])


def test_partial_numbered_list_extends_to_declared_count_but_a_full_quote_is_left_alone():
    intro = "事务满足以下三个条件：\n① 原子性。\n"
    whole = intro + "② 一致性。\n③ 隔离性。"
    body = whole + "\n下面介绍新的章节。"
    check = inspect_excerpt(*page(body, intro))
    assert check["candidate"]["quote"] == whole
    assert inspect_excerpt(*page(body, whole)) == dict(issues=[], candidate=None)


def test_truncated_intro_and_topic_change_are_flagged_without_guessing_the_missing_list():
    for intro, remaining in [
        ("事务具有以下性质：", ""),
        ("Indexes have the following properties:", "\nOther topic\nMore text here"),
        ("索引必须满足下列条件：", "\n新概念：无关的另一组条件。"),
        ("事务具有以下性质：", "\n\n下面讨论新的问题。"),
    ]:
        check = inspect_excerpt(*page(intro + remaining, intro))
        assert check["candidate"] is None
        assert set(check["issues"]) == {"list_truncated", "scope_uncertain"}


def test_subtitle_intro_never_pulls_unrelated_cues_or_normalized_text():
    intro = "约束如下："
    raw = [dict(entry_id=str(i), start_ms=i * 9000, end_ms=i * 9000 + 1000, start=0,
                end=len(t), original_text=t) for i, t in enumerate(["前一个讲次在此讨论完全无关的内容。", intro, "下一个例子"])]
    chunk = dict(source_kind="sub", source_spans=raw, text="改写的字幕")
    evidence = dict(quote=intro, original_spans=[
        {k: v for k, v in raw[1].items() if k != "original_text"}])
    check = inspect_excerpt(chunk, evidence)
    assert "scope_uncertain" in check["issues"]
    assert check["candidate"] is None


def test_inconsistent_page_positions_or_split_source_are_never_used_for_a_candidate():
    for issue in ["cross_page", "asset", "sequence", "chunk", "offset", "changed"]:
        chunk, proof = page("对象满足以下条件：\n第一项约束必须成立。", "对象满足以下条件：")
        if issue == "cross_page":
            proof["original_spans"][0]["page_no"] = 8
        if issue == "asset":
            proof["asset_id"] = "other"
        if issue == "sequence":
            chunk["source_spans"].append(dict(chunk["source_spans"][0]))
        if issue == "chunk":
            proof["chunk_id"] = "other"
        if issue == "offset":
            proof["original_spans"][0]["start"] += 1
        if issue == "changed":
            proof["quote"] = "其他满足以下条件："
        result = inspect_excerpt(chunk, proof)
        assert "scope_uncertain" in result["issues"]
        assert result["candidate"] is None


def test_bare_heading_without_a_reliable_continuation_is_flagged_only():
    title = "聚簇索引\n"
    check = inspect_excerpt(*page(title + "另一种索引\n方法：仅适用于其他结构。", title))
    assert check["candidate"] is None
    assert "title_only" in check["issues"]


def test_probable_lost_equation_or_exponents_require_a_page_check():
    for quote in ("代价公式为：", "如果元素总数为20+21+……+2k-1，则结论如下。"):
        result = inspect_excerpt(*page(quote, quote))
        assert "formula_risk" in result["issues"]
        assert result["candidate"] is None


def test_bilingual_title_recovers_the_method_in_the_same_section():
    title = "Rollup\nRollup（分层汇总）\n"
    whole = title + "前提：数据按层次组织\n基本思想：\n先按细粒度分组，再逐级汇总。\n直到只剩下全表合计。"
    body = whole + "\n下一节：连接\n只保留匹配行。"
    check = inspect_excerpt(*page(body, title))
    assert set(check["issues"]) == {"title_only", "method_gap"}
    assert check["candidate"]["quote"] == whole


def test_long_heading_after_unnumbered_conditions_is_not_part_of_the_candidate():
    intro = "分组应满足如下条件："
    whole = intro + "\n若组存在，则每个成员具有相同标记\n每个成员均只属于一个组"
    body = whole + "\n另一种数据分区方法\n有两类操作，后面会说明。"
    check = inspect_excerpt(*page(body, intro))
    assert check["candidate"]["quote"] == whole


def test_declared_count_not_met_is_reported_without_proposing_an_incomplete_list():
    intro = "事务满足以下三个条件："
    whole = intro + "\n① 原子性。\n② 一致性。"
    check = inspect_excerpt(*page(whole + "\n例题：其他主题。", intro))
    assert set(check["issues"]) == {"list_truncated", "scope_uncertain"}
    assert check["candidate"] is None


def test_declared_numbered_list_stops_before_extra_unrelated_bullet():
    intro = "操作有以下两个步骤："
    whole = intro + "\n① 读取输入。\n② 返回结果。"
    check = inspect_excerpt(*page(whole + "\n③ 另一主题的步骤。", intro))
    assert check["candidate"]["quote"] == whole


def test_a_short_unpunctuated_definition_is_not_a_title():
    quote = "索引是用于定位记录的辅助结构"
    assert inspect_excerpt(*page(quote, quote)) == dict(issues=[], candidate=None)


def test_a_method_heading_without_a_body_is_not_a_candidate():
    title = "分区方法"
    body = title + "\n前提：输入非空\n   基本思想：\n下一节：索引"
    check = inspect_excerpt(*page(body, title))
    assert check["candidate"] is None


def test_subtitle_list_can_be_proposed_within_one_unambiguous_original_cue():
    intro = "事务满足以下两个条件："
    whole = intro + "\n① 以一组操作为单位。\n② 要保留结果。"
    span = dict(entry_id="8", start_ms=500, end_ms=2000, start=0, end=len(whole), original_text=whole)
    chunk = dict(source_kind="sub", course_id="test", asset_id="sub", chunk_id="c",
                 source_spans=[span], text=whole)
    proof_span = {k: v for k, v in span.items() if k != "original_text"}
    proof_span["end"] = len(intro)
    evidence = dict(course_id="test", asset_id="sub", chunk_id="c", valid=True, quote=intro,
                    original_spans=[proof_span])
    check = inspect_excerpt(chunk, evidence)
    assert check["issues"] == ["list_truncated"]
    assert check["candidate"]["quote"] == whole
    assert check["candidate"]["original_spans"] == [dict(proof_span, end=len(whole))]


def test_subtitle_incomplete_spoken_list_is_flagged_across_unverified_cues():
    intro = "这就有以下几个条件"
    check = inspect_excerpt(dict(source_kind="sub"), dict(quote=intro))
    assert set(check["issues"]) == {"list_truncated", "scope_uncertain"}
    assert check["candidate"] is None
