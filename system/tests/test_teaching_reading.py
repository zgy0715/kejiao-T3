"""Offline suggestions for a published card. Examples here are synthetic."""

from copy import deepcopy

import pytest

from kg_pipeline.teaching.reading import recommend_reading


def quotes(**texts):
    card = dict(course_id="sample", concept_id="c", blocks=list(texts), summary_block_id=next(iter(texts)))
    blocks = {
        key: dict(block_id=key, course_id="sample", concept_id="c", status="verified", kind="quote", text=text)
        for key, text in texts.items()
    }
    return card, blocks


def test_teach_the_procedure_before_its_merits_without_changing_the_card():
    card, blocks = quotes(
        cost="这种方法的优点是便于实现，缺点是额外空间较多。",
        method="逐个读取记录，若标记相同，则放入同一组。",
    )
    original = deepcopy((card, blocks))

    assert recommend_reading(card, blocks) == [
        {"block_id": "method", "roles": ["过程", "条件"]},
        {"block_id": "cost", "roles": ["性质"]},
    ]
    assert (card, blocks) == original


def test_recursive_definition_before_history_or_an_alias_with_a_repeated_title():
    card, blocks = quotes(
        naming="由两位作者提出，也称归合组。\n归合组：",
        definition="归合组：\n或是单项\n或两个子组的长度之差不超过二，且二者都是归合组。",
    )
    assert recommend_reading(card, blocks) == [
        {"block_id": "definition", "roles": ["定义", "条件"]},
        {"block_id": "naming", "roles": ["名称"]},
    ]


def test_sql_examples_and_code_do_not_outrank_the_concept_or_precondition():
    card, blocks = quotes(
        sql="例如：\nselect id from sample where score > 0;",
        code="int count(int n) { return n; }",
        condition="前提是列已声明。",
        definition="投影是指只保留需要的列。",
    )
    assert recommend_reading(card, blocks) == [
        {"block_id": "definition", "roles": ["定义"]},
        {"block_id": "condition", "roles": ["条件"]},
        {"block_id": "sql", "roles": ["示例", "实现"]},
        {"block_id": "code", "roles": ["实现"]},
    ]


@pytest.mark.parametrize("field,value", [
    ("status", "pending"), ("status", "rejected"), ("concept_id", "other"),
    ("course_id", "other"), ("block_id", "swapped"),
])
def test_never_recommend_an_unverified_or_mismatched_block(field, value):
    card, blocks = quotes(body="标识符是指记录的名称。")
    blocks["body"][field] = value
    with pytest.raises(ValueError):
        recommend_reading(card, blocks)


def test_preserve_distinct_sources_and_ties_while_deduplicating_ids():
    card, blocks = quotes(z="相同片段。", a="相同片段。", outside="首先计算。")
    card["blocks"] = ["z", "a", "z"]
    assert recommend_reading(card, blocks) == [
        {"block_id": "z", "roles": ["其他"]},
        {"block_id": "a", "roles": ["其他"]},
    ]


def test_prefers_spoken_meaning_and_descriptive_definitions_over_performance():
    card, blocks = quotes(
        merits="分组可以提高效率。",
        spoken="它的意思是把具有相同标记的记录放在一起。",
        slide="批次：将一批记录按时间排列形成的存储结构。",
    )
    assert recommend_reading(card, blocks) == [
        {"block_id": "spoken", "roles": ["定义"]},
        {"block_id": "slide", "roles": ["定义"]},
        {"block_id": "merits", "roles": ["性质"]},
    ]


def test_multiline_query_is_implementation_even_if_a_column_quotes_a_cue():
    card, blocks = quotes(
        query="SELECT\n id, '是指' AS remark\nFROM list;",
        concept="常量是指固定的值。",
    )
    assert recommend_reading(card, blocks) == [
        {"block_id": "concept", "roles": ["定义"]},
        {"block_id": "query", "roles": ["实现"]},
    ]


def test_measurement_definition_with_expanded_term_precedes_a_spoken_explanation():
    card, blocks = quotes(
        measure="平均等待时间 AWT (Average Waiting Time) ：各项作业的平均等待时长（完成时）",
        spoken="一个任务的等待时间是指它在队列里排了多久。",
    )
    assert recommend_reading(card, blocks) == [
        {"block_id": "measure", "roles": ["定义"]},
        {"block_id": "spoken", "roles": ["定义"]},
    ]


def test_explicit_names_in_an_explanation_are_a_definition_cue():
    card, blocks = quotes(
        condition="如果增加一项内容，记录的状态就会变化。",
        definition="把相关记录放在一起，就会形成新的集合，或者叫分组。",
    )
    assert recommend_reading(card, blocks)[0] == {"block_id": "definition", "roles": ["定义", "名称"]}
