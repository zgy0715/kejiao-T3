from collections import Counter
import json

import pytest

from kg_pipeline.llm import Config, plan_trial, estimate


def test_estimate_three_isolated_rounds_and_bind_every_input(trial_bundle, llm_config):
    plan = plan_trial(trial_bundle, llm_config)
    info = estimate(plan)
    assert info["sources"]["ppt"]["requests"] == info["sources"]["sub"]["requests"] == 3
    assert (info["requests"], info["max_attempts"], info["max_output_tokens"]) == (6, 18, 1800)
    # 1000 input tokens at 2 CNY/M and 100 output at 4 CNY/M, per attempt.
    assert info["max_cost_cny"] == "0.0432"
    assert len({t.request_id for t in plan.tasks}) == 6
    assert Counter(t.source for t in plan.tasks) == {"ppt": 3, "sub": 3}
    assert len({t.run_id for t in plan.tasks}) == 6
    for t in plan.tasks:
        sent = json.dumps(t.body, ensure_ascii=False)
        assert ("课件甲" in sent) == (t.source == "ppt")
        assert ("字幕乙" in sent) == (t.source == "sub")
        assert "local/" not in sent
    assert plan.job_id == plan_trial(trial_bundle[::-1], llm_config).job_id
    assert plan.job_id == plan_trial(trial_bundle, llm_config.model_copy(update={"budget_cny": "2"})).job_id
    for change in ({"group": 2}, {"model_revision": "r2"}, {"prompt": "另一版"}, {"model": "other"}):
        other = plan_trial(trial_bundle, Config(**(llm_config.model_dump() | change)))
        assert not {t.request_id for t in plan.tasks} & {t.request_id for t in other.tasks}
    assert estimate(plan_trial(trial_bundle, Config()))["max_cost_cny"] is None


def test_reject_bad_scope_or_mixed_versions(trial_bundle, llm_config):
    for patch in ({"dataset_version": "new"}, {"course_id": "db"}):
        with pytest.raises(ValueError):
            plan_trial([*trial_bundle[:-1], trial_bundle[-1] | patch], llm_config)
    with pytest.raises(ValueError):
        plan_trial(trial_bundle[:-1], llm_config)
    with pytest.raises(ValueError):
        plan_trial(trial_bundle + [trial_bundle[-1]], llm_config)


def test_extended_estimate_counts_judgments_three_times_and_generation_once(trial_bundle, llm_config):
    plan = plan_trial(trial_bundle, llm_config)
    report = estimate(plan, {"synonym": 2, "relation": 1, "fact": 2, "x01": 3,
                             "card_generation": 2, "answer_generation": 1, "answer_validation": 1})
    assert report["requests"] == 6
    assert report["additional_requests"]["x01"] == 9
    assert report["total_requests"] == 34
    assert report["total_max_attempts"] == 102
    assert report["total_max_output_tokens"] == 10200
    assert report["total_max_cost_cny"] == "0.2448"
    for bad in ({"x01": -1}, {"synonym": True}, {"other": 7}):
        with pytest.raises(ValueError):
            estimate(plan, bad)


@pytest.mark.parametrize("provider,field,value,absent", [
    ("aliyun", "enable_thinking", False, "thinking"),
    ("deepseek", "thinking", {"type": "disabled"}, "enable_thinking"),
])
def test_provider_thinking_mode_is_bound_to_extraction_and_judgment_requests(
        trial_bundle, llm_config, provider, field, value, absent):
    from kg_pipeline.graph.judgments import judgments

    config = llm_config.model_copy(update={"provider": provider, "thinking": "disabled"})
    base = plan_trial(trial_bundle, config)
    review = judgments(base, "ppt", "explanation", {
        "object": {"target": {"name": "甲"}, "evidence": {"evidence:ds:1": "课件甲"}}
    }, "m1")
    for task in (*base.tasks, *review.tasks):
        assert task.body[field] == value
        assert absent not in task.body
    assert len({task.request_id for task in review.tasks}) == 3
