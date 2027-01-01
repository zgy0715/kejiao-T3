from kg_pipeline.portal.question import local_fact_answer, comparison_nodes


def test_local_condition_answer_reuses_only_supported_current_facts():
    node = {"id": "selected", "names": ["折半查找", "二分查找"]}
    facts = [dict(fact_id="first", owner_id="selected", source="ppt", section="condition", text="顺序表有序。",
                  conditions=[], citations=[dict(evidence_id="e1")]),
             dict(fact_id="second", owner_id="selected", source="sub", section="condition", text="循环条件。",
                  conditions=[], citations=[dict(evidence_id="e2")]),
             dict(fact_id="other", owner_id="other", source="ppt", section="condition", text="其他概念。",
                  conditions=[], citations=[dict(evidence_id="e3")])]
    answer = local_fact_answer(node, "二分查找需要什么条件？", "ppt", facts, {"e1", "e2", "e3"})
    assert [row["text"] for row in answer] == ["顺序表有序。"]
    assert local_fact_answer(node, "二分查找与顺序查找有什么区别？", "ppt", facts, {"e1"}) == []
    assert local_fact_answer(node, "二分查找需要什么条件？", "ppt", facts, set()) == []


def test_definition_can_use_a_named_supported_method_as_a_partial_answer():
    node = {"id": "selected", "names": ["折半查找", "二分查找"]}
    base = dict(owner_id="selected", source="ppt", conditions=[], citations=[dict(evidence_id="e1")])
    method = dict(base, fact_id="method", section="method", text="二分查找将关键字与中间元素比较，并缩小检索区间。")
    unrelated = dict(base, fact_id="other", section="method", text="散列查找计算散列地址。")
    summary = dict(base, fact_id="summary", section="summary", text="二分查找属于课程内容。")
    definition = dict(base, fact_id="definition", section="definition", text="折半查找是有序表的一种检索方法。")
    answer = local_fact_answer(node, "二分查找是什么？", "ppt", [unrelated, summary, method], {"e1"})
    assert [(row["fact_id"], row["section"]) for row in answer] == [("method", "method")]
    assert local_fact_answer(node, "二分查找是什么？", "ppt", [unrelated, summary], {"e1"}) == []
    assert local_fact_answer(node, "二分查找是什么？", "sub", [method], {"e1"}) == []
    assert local_fact_answer(node, "二分查找是什么？", "ppt", [method], set()) == []
    answer = local_fact_answer(node, "二分查找是什么？", "ppt", [method, definition], {"e1"})
    assert [(row["fact_id"], row["section"]) for row in answer] == [("definition", "definition")]


def test_comparison_recognises_explicit_comparand_even_without_a_graph_edge():
    nodes = [{"id": "a", "names": ["顺序查找"]}, {"id": "b", "names": ["二分查找", "折半查找"]},
             {"id": "c", "names": ["查找"]}]
    assert [n["id"] for n in comparison_nodes(nodes, nodes[0], "顺序查找与折半查找有什么区别？")] == ["b"]
    assert comparison_nodes(nodes, nodes[0], "顺序查找怎么做？") == []


def test_manual_review_withdraws_the_entire_answer_and_keeps_original_evidence():
    from kg_pipeline.portal.model_question import apply_question_review

    response = dict(status="answered",validation_status="verified",answer_mode="online_verified",
                    answer_text="some answer",facts=[{"text":"fact"}],citations=[{"evidence_id":"e1"}])
    result=apply_question_review(response,["generation","validation"],{"validation":"条件不明确"})
    assert result["status"]=="insufficient" and result["answer_text"]=="" and "facts" not in result
    assert result["citations"]==response["citations"] and response["answer_text"]=="some answer"
