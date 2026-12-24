import pytest

from kg_pipeline.contracts import validate_bundle
from kg_pipeline.llm import execute, plan_trial, records, replay, status


def ok(n):
    return {"id": str(n), "usage": {"prompt_tokens": 55, "completion_tokens": 4},
            "choices": [{"finish_reason": "stop", "message": {"content": '{"items":[]}'}}]}


def test_keyboard_interrupt_concurrent_writer_and_corrupted_cache(tmp_path, trial_bundle, llm_config):
    plan = plan_trial(trial_bundle, llm_config)

    def interrupt(*_):
        with pytest.raises(ValueError, match="already in use"):
            execute(plan, tmp_path, lambda *_: pytest.fail("nested provider call"))
        raise KeyboardInterrupt

    summary = execute(plan, tmp_path, interrupt)
    assert summary["status"] == "cancelled" and summary["uncertain_cny"] == "0.0024"
    assert summary["accepted"] == 0
    sent = []
    done = execute(plan, tmp_path, lambda *_: ok(sent.append(1) or len(sent)))
    assert done["accepted"] == 6 and done["attempts"] == 7 and len(sent) == 6
    validate_bundle(records(tmp_path, plan.job_id))
    response = next(tmp_path.rglob("a2.json"))
    response.write_text('{"items":[{"name":"x","quote":"altered"}]}', "utf8")
    with pytest.raises(ValueError, match="checksum"):
        replay(tmp_path, plan.job_id)
    with pytest.raises(ValueError, match="checksum"):
        execute(plan, tmp_path, lambda *_: pytest.fail("must not reissue"))


def test_recover_disconnected_process_conservatively(tmp_path, trial_bundle, llm_config):
    plan = plan_trial(trial_bundle, llm_config)

    def crash(*_):
        raise SystemExit(42)

    with pytest.raises(SystemExit):
        execute(plan, tmp_path, crash)
    assert status(tmp_path, plan.job_id)["reserved_cny"] == "0.0024"
    done = execute(plan, tmp_path, lambda *_: ok(1), limit=1)
    assert done["accepted"] == 1 and done["uncertain_cny"] == "0.0024"
    assert len(replay(tmp_path, plan.job_id)) == 1


def test_transient_checkpoint_sharing_violation_does_not_repeat_requests(tmp_path, trial_bundle, llm_config, monkeypatch):
    import os

    original_replace = os.replace
    failures = []

    def transient(source, target):
        if target.name == "state.json" and target.exists() and not failures:
            failures.append(1)
            raise PermissionError("temporary file sharing violation")
        return original_replace(source, target)

    monkeypatch.setattr(os, "replace", transient)
    plan = plan_trial(trial_bundle, llm_config)
    sent = []

    def sender(*_):
        sent.append(1)
        return ok(len(sent))

    result = execute(plan, tmp_path, sender)
    assert failures == [1]
    assert result["accepted"] == result["attempts"] == len(sent) == 6
    assert result["uncertain_cny"] == result["reserved_cny"] == "0"
    assert len(replay(tmp_path, plan.job_id)) == 6


def test_known_usage_missing_or_over_cap_blocks_automatic_resume(tmp_path, trial_bundle, llm_config):
    plan = plan_trial(trial_bundle, llm_config)
    err = execute(plan, tmp_path, lambda *_: ok(1) | {"usage": {}})
    assert err["reason"] == "missing_usage" and err["uncertain_cny"] == "0.0024"
    resumed = execute(plan, tmp_path, lambda *_: pytest.fail("pricing still unknown"))
    assert resumed["reason"] == "missing_usage"


def test_all_empty_responses_are_disclosed_and_price_cap_too_small_stops(tmp_path, trial_bundle, llm_config):
    plan = plan_trial(trial_bundle, llm_config)
    summary = execute(plan, tmp_path, lambda *_: ok(1))
    assert summary["empty_results"] == 6
    assert summary["first_pass_ratio"] == 1
    low = plan_trial(trial_bundle, llm_config.model_copy(update={"input_token_cap": 1}))
    assert execute(low, tmp_path, lambda *_: pytest.fail("known input too long"))["reason"] == "input_cap_too_small"
