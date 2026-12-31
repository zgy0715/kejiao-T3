import json
from decimal import Decimal
from threading import Barrier, Lock

import pytest

from kg_pipeline.contracts import validate_bundle
from kg_pipeline.llm import execute, plan_trial, replay, status, records


def reply(seq, content='{"items": []}'):
    return {"id": f"provider-{seq}", "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            "choices": [{"finish_reason": "stop", "message": {"content": content}}]}


def test_null_message_is_billed_and_retried(tmp_path, trial_bundle, llm_config):
    plan = plan_trial(trial_bundle, llm_config)
    malformed = reply(1)
    malformed["choices"][0]["message"] = None
    responses = iter([malformed, reply(2)])
    result = execute(plan, tmp_path, lambda *_: next(responses), limit=1)
    assert result["attempts"] == 2 and result["accepted"] == 1
    assert result["input_tokens"] == 200 and result["first_pass"] == 0
    assert records(tmp_path, plan.job_id)[-2]["error"] == "invalid_output"


@pytest.mark.parametrize("change", [
    {"budget_cny": "0"}, {"budget_cny": None}, {"budget_cny": "0.00239"},
    {"input_token_cap": None}, {"input_cny_per_million": None}, {"output_cny_per_million": None},
])
def test_block_before_sending_when_ceiling_unavailable(tmp_path, trial_bundle, llm_config, change):
    plan = plan_trial(trial_bundle, llm_config.model_copy(update=change))
    result = execute(plan, tmp_path, lambda *_: pytest.fail("unexpected provider call"))
    assert result["status"] == "incomplete" and result["attempts"] == 0
    assert result["reason"] in {"missing_price_or_cap", "budget_exhausted"}
    assert status(tmp_path, plan.job_id)["accepted"] == 0


def test_reserve_then_charge_retry_resume_and_offline_replay(tmp_path, trial_bundle, llm_config):
    plan = plan_trial(trial_bundle, llm_config)
    sent = []

    def send(body, timeout):
        before = status(tmp_path, plan.job_id)
        assert before["reserved_cny"] == "0.0024"
        sent.append(body)
        if len(sent) == 1:
            return reply(1, "not JSON")
        if len(sent) == 2:
            return reply(2, '{"items":[{"name":"x","quote":"伪造"}]}')
        return reply(len(sent))

    first = execute(plan, tmp_path, send, limit=2)
    assert first["accepted"] == 2 and first["attempts"] == 4
    assert first["status"] == "incomplete"
    assert len(replay(tmp_path, plan.job_id)) == 2
    done = execute(plan, tmp_path, send)
    assert done["accepted"] == 6 and done["attempts"] == 8
    assert done["status"] == "complete" and done["first_pass"] == 5
    assert done["input_tokens"] == 800 and done["output_tokens"] == 160
    assert Decimal(done["spent_cny"]) == Decimal("0.00224")
    assert len(replay(tmp_path, plan.job_id)) == 6
    received = records(tmp_path, plan.job_id)
    validate_bundle(received)
    assert len([r for r in received if r["record_type"] == "Run" and r["status"] == "complete"]) == 6
    assert len([r for r in received if r["record_type"] == "Request"]) == 6
    assert len({r["attempt_id"] for r in received if r["record_type"] == "Attempt"}) == 8
    execute(plan, tmp_path, send)
    assert len(sent) == 8
    assert "课件甲" not in json.dumps(status(tmp_path, plan.job_id), ensure_ascii=False)


def test_shared_budget_across_model_configs_and_lost_usage(tmp_path, trial_bundle, llm_config):
    config = llm_config.model_copy(update={"budget_cny": "0.004"})
    plan = plan_trial(trial_bundle, config)

    def timeout(*_):
        raise TimeoutError("private token must never appear")

    result = execute(plan, tmp_path, timeout)
    assert result["attempts"] == 1 and result["accepted"] == 0
    assert result["reason"] == "budget_exhausted"
    assert result["uncertain_cny"] == "0.0024"
    assert result["remaining_cny"] == "0.0016"
    other = plan_trial(trial_bundle, config.model_copy(update={"model": "second"}))
    assert execute(other, tmp_path, lambda *_: pytest.fail("over budget"))["attempts"] == 0
    assert all("private token" not in p.read_text("utf8") for p in tmp_path.rglob("*.json"))


def test_parallel_calls_reserve_together_and_resume_the_same_manifest(tmp_path, trial_bundle, llm_config):
    plan = plan_trial(trial_bundle, llm_config)
    barrier, lock = Barrier(3), Lock()
    calls = []

    def send(body, timeout):
        assert Decimal(status(tmp_path, plan.job_id)["reserved_cny"]) == Decimal("0.0072")
        with lock:
            calls.append(body)
            number = len(calls)
        barrier.wait(timeout=5)
        return reply(number)

    first = execute(plan, tmp_path, send, limit=3, workers=3)
    assert first["accepted"] == first["attempts"] == 3
    assert first["reserved_cny"] == "0"
    done = execute(plan, tmp_path, send, workers=3)
    assert done["accepted"] == done["attempts"] == done["first_pass"] == len(calls) == 6
    assert len(replay(tmp_path, plan.job_id)) == 6
    validate_bundle(records(tmp_path, plan.job_id))


def test_parallel_budget_reserves_only_affordable_requests(tmp_path, trial_bundle, llm_config):
    plan = plan_trial(trial_bundle, llm_config.model_copy(update={"budget_cny":"0.004"}))
    calls = []

    def send(*_):
        calls.append(True)
        raise TimeoutError()

    result = execute(plan, tmp_path, send, workers=3)
    assert result["reason"] == "budget_exhausted" and len(calls) == result["attempts"] == 1
    assert result["uncertain_cny"] == "0.0024" and result["reserved_cny"] == "0"


def test_parallel_transport_outage_drains_then_stops_with_reservations(tmp_path, trial_bundle, llm_config):
    plan = plan_trial(trial_bundle, llm_config)
    calls = []

    def send(*_):
        calls.append(True)
        raise TimeoutError()

    result = execute(plan, tmp_path, send, workers=3)
    assert result["reason"] == "transport_unstable" and result["attempts"] == len(calls) == 3
    assert result["accepted"] == 0 and Decimal(result["uncertain_cny"]) == Decimal("0.0072")
    assert result["reserved_cny"] == "0"
