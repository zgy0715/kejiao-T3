import json
from threading import Lock

import pytest

from kg_pipeline.contracts import validate_bundle
from kg_pipeline.llm import Config, execute, plan_trial, records, replay, status
from kg_pipeline.llm.cli import online_sender
from kg_pipeline.llm.transport import ChatClient


def free_config(**changes):
    values = dict(
        account="free-trial",
        provider="zhipu",
        model="glm-4.7-flash",
        model_revision="GLM-4.7-Flash",
        endpoint="https://open.bigmodel.cn/api/paas/v4/chat/completions",
        prompt_version="graph-6.10",
        temperature=0.2,
        max_tokens=100,
        thinking="disabled",
        timeout_seconds=120,
        retries=2,
        input_token_cap=1000,
        input_cny_per_million="0",
        output_cny_per_million="0",
        budget_cny="0",
    )
    values.update(changes)
    return Config(**values)


def reply(seq, content='{"items": []}'):
    return {"id": f"provider-{seq}", "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            "choices": [{"finish_reason": "stop", "message": {"content": content}}]}


def test_explicit_free_configuration_is_recognised():
    assert free_config().free is True
    for change in (
        {"budget_cny": None},
        {"budget_cny": "1"},
        {"input_cny_per_million": None},
        {"output_cny_per_million": None},
        {"input_cny_per_million": "0", "output_cny_per_million": "1"},
        {"input_cny_per_million": "1", "output_cny_per_million": "0"},
        {"input_token_cap": None},
    ):
        assert free_config(**change).free is False


def test_zero_price_plan_runs_records_usage_and_replays_without_cost(tmp_path, trial_bundle):
    config = free_config()
    plan = plan_trial(trial_bundle, config)
    sent = []

    def send(body, timeout):
        sent.append(body)
        return reply(len(sent))

    done = execute(plan, tmp_path, send)
    assert done["status"] == "complete" and done["accepted"] == done["attempts"] == 6
    assert done["first_pass"] == 6 and done["first_pass_ratio"] == 1
    assert done["spent_cny"] == done["uncertain_cny"] == done["reserved_cny"] == "0"
    assert done["budget_cny"] == "0" and done["remaining_cny"] == "0"
    assert done["input_tokens"] == 600 and done["output_tokens"] == 120
    assert len(sent) == 6 and len({json.dumps(b, sort_keys=True) for b in sent}) == 2
    assert all(set(b) == {"model", "temperature", "max_tokens", "response_format", "messages", "thinking"}
               for b in sent)
    assert all(b["thinking"] == {"type": "disabled"} for b in sent)
    received = records(tmp_path, plan.job_id)
    validate_bundle(received)
    encoded = json.dumps(received, ensure_ascii=False, sort_keys=True)
    assert all(f"provider-{i}" in encoded for i in range(1, 7))
    assert sum(r["record_type"] == "Attempt" and r["usage"]["input_tokens"] == 100 for r in received) == 6
    assert len(replay(tmp_path, plan.job_id)) == 6
    execute(plan, tmp_path, lambda *_: pytest.fail("completed free job must not call again"))
    assert len(sent) == 6


def test_zero_price_retry_pause_and_resume_keep_real_attempts(tmp_path, trial_bundle):
    plan = plan_trial(trial_bundle, free_config())
    sent = []

    def send(body, timeout):
        sent.append(body)
        if len(sent) == 1:
            raise TimeoutError()
        if len(sent) == 2:
            return reply(2, "not JSON")
        return reply(len(sent))

    first = execute(plan, tmp_path, send, limit=1)
    assert first["status"] == "incomplete" and first["accepted"] == 1
    assert first["attempts"] == 3 and first["first_pass"] == 0
    assert first["spent_cny"] == "0" and first["uncertain_cny"] == "0"
    assert first["reserved_cny"] == "0"
    done = execute(plan, tmp_path, send)
    assert done["status"] == "complete" and done["accepted"] == 6
    assert done["attempts"] == 8 and done["first_pass"] == 5
    assert done["spent_cny"] == "0" and done["budget_cny"] == "0"
    assert len(replay(tmp_path, plan.job_id)) == 6
    validate_bundle(records(tmp_path, plan.job_id))


def test_zero_price_missing_usage_blocks_until_resolved(tmp_path, trial_bundle):
    plan = plan_trial(trial_bundle, free_config())

    def send(*_):
        return {"id": "missing-usage", "choices": [
            {"finish_reason": "stop", "message": {"content": '{"items": []}'}}]}

    result = execute(plan, tmp_path, send)
    assert result["reason"] == "missing_usage" and result["attempts"] == 1
    assert result["accepted"] == 0
    assert status(tmp_path, plan.job_id)["reason"] == "missing_usage"
    execute(plan, tmp_path, lambda *_: pytest.fail("blocked job must not call again"))
    assert status(tmp_path, plan.job_id)["attempts"] == 1


def test_parallel_zero_price_ledger_reserves_zero_and_resumes(tmp_path, trial_bundle):
    plan = plan_trial(trial_bundle, free_config())
    lock, calls = Lock(), []

    def send(body, timeout):
        current = status(tmp_path, plan.job_id)
        assert current["reserved_cny"] == "0" and current["budget_cny"] == "0"
        with lock:
            calls.append(body)
            number = len(calls)
        if number == 1:
            raise TimeoutError()
        return reply(number)

    first = execute(plan, tmp_path, send, workers=3)
    assert first["status"] == "complete" and first["accepted"] == 6
    assert first["attempts"] == 7 and first["first_pass"] == 5
    assert first["spent_cny"] == "0" and first["reserved_cny"] == "0" and first["uncertain_cny"] == "0"
    assert len(calls) == 7
    assert len(replay(tmp_path, plan.job_id)) == 6
    validate_bundle(records(tmp_path, plan.job_id))


def test_course_synonym_usage_is_reported_for_new_and_existing_jobs(tmp_path, trial_bundle):
    from kg_pipeline.graph.judgments import judgments
    from kg_pipeline.llm.storage import folder, load, save

    base = plan_trial(trial_bundle, free_config())
    plan = judgments(base, "course", "synonym", {
        "pair": {
            "target": {"pair": [
                {"name": "二分查找", "evidence_id": "evidence:ds:1"},
                {"name": "折半查找", "evidence_id": "evidence:ds:2"},
            ]},
            "evidence": {"evidence:ds:1": "二分查找", "evidence:ds:2": "折半查找"},
        }
    }, "m1")
    calls = []

    def send(body, timeout):
        calls.append(body)
        return reply(len(calls), '{"verdict":"same","reason":"同一算法","evidence_ids":["E1","E2"]}')

    result = execute(plan, tmp_path, send)
    assert result["status"] == "complete" and result["accepted"] == 3
    assert result["input_tokens"] == 300 and result["output_tokens"] == 60
    assert result["spent_cny"] == "0"
    assert sum(result["sources"][source]["input_tokens"] for source in ("ppt", "sub")) == 0

    # Older course-wide judgments used the source-only subtotal in their checkpoints.
    path = folder(tmp_path, plan.job_id) / "state.json"
    state = load(path)
    state["summary"].update(input_tokens=0, output_tokens=0)
    save(path, state)
    existing = status(tmp_path, plan.job_id)
    assert existing["input_tokens"] == 300 and existing["output_tokens"] == 60
    assert load(path)["summary"]["input_tokens"] == 0


@pytest.mark.parametrize("change", [
    {"budget_cny": None},
    {"input_cny_per_million": None},
    {"output_cny_per_million": None},
    {"input_token_cap": None},
    {"input_cny_per_million": "0", "output_cny_per_million": "1"},
    {"input_cny_per_million": "1", "output_cny_per_million": "0"},
    {"input_cny_per_million": "1", "output_cny_per_million": "1", "budget_cny": "0"},
    {"input_cny_per_million": "1", "output_cny_per_million": "1", "budget_cny": "0.001"},
])
def test_free_terms_are_required_before_any_call(tmp_path, trial_bundle, change):
    plan = plan_trial(trial_bundle, free_config(**change))
    assert plan.config.free is False
    result = execute(plan, tmp_path, lambda *_: pytest.fail("unexpected provider call"))
    assert result["attempts"] == 0 and result["accepted"] == 0
    assert result["reason"] in {"missing_price_or_cap", "budget_exhausted"}
    assert status(tmp_path, plan.job_id)["spent_cny"] == "0"


def test_online_sender_allows_only_explicit_free_configuration(tmp_path, monkeypatch):
    monkeypatch.setenv("KG_LLM_API_KEY", "fixture-key")
    assert isinstance(online_sender(free_config()), ChatClient)
    for change in ({"budget_cny": None}, {"input_cny_per_million": None},
                   {"input_token_cap": None},
                   {"input_cny_per_million": "1", "output_cny_per_million": "1",
                    "budget_cny": "0"}):
        blocked = online_sender(free_config(**change))
        with pytest.raises(ValueError, match="unpriced request blocked"):
            blocked({}, 1)


def test_rate_limit_backoff_serial_is_bounded_without_extra_attempts(tmp_path, trial_bundle, monkeypatch):
    from kg_pipeline.llm.engine import ProviderError

    sleeps = []
    monkeypatch.setattr("kg_pipeline.llm.engine.time.sleep", lambda seconds: sleeps.append(seconds))
    plan = plan_trial(trial_bundle, free_config())
    calls = []

    def send(body, timeout):
        calls.append(body)
        if len(calls) == 1:
            raise ProviderError("http_429")
        return reply(len(calls))

    result = execute(plan, tmp_path, send)
    assert result["status"] == "complete" and result["accepted"] == 6
    assert result["attempts"] == 7 and result["first_pass"] == 5
    assert sleeps == [1] and result["spent_cny"] == "0"


def test_rate_limit_backoff_parallel_keeps_zero_ledger(tmp_path, trial_bundle, monkeypatch):
    from kg_pipeline.llm.engine import ProviderError

    sleeps = []
    monkeypatch.setattr("kg_pipeline.llm.engine.time.sleep", lambda seconds: sleeps.append(seconds))
    plan = plan_trial(trial_bundle, free_config())
    lock, calls = Lock(), []

    def send(body, timeout):
        with lock:
            calls.append(body)
            number = len(calls)
        if number == 1:
            raise ProviderError("http_429")
        return reply(number)

    result = execute(plan, tmp_path, send, workers=3)
    assert result["status"] == "complete" and result["accepted"] == 6
    assert result["attempts"] == 7 and result["first_pass"] == 5
    assert sleeps == [1] and result["spent_cny"] == "0" and result["reserved_cny"] == "0"
    validate_bundle(records(tmp_path, plan.job_id))


def test_provider_error_detail_is_recorded_for_rate_limit(tmp_path, trial_bundle, monkeypatch):
    from kg_pipeline.llm.engine import ProviderError
    from kg_pipeline.llm.storage import folder, load

    monkeypatch.setattr("kg_pipeline.llm.engine.time.sleep", lambda seconds: None)
    plan = plan_trial(trial_bundle, free_config(retries=0))

    def send(*_):
        raise ProviderError("http_429", True, "1305: busy")

    result = execute(plan, tmp_path, send)
    assert result["attempts"] == 6 and result["accepted"] == 0
    state = load(folder(tmp_path, plan.job_id) / "state.json")
    assert {row.get("error_detail") for row in state["accounting"].values()} == {"1305: busy"}
    assert result["spent_cny"] == result["uncertain_cny"] == "0"


def test_chat_client_reports_provider_error_body_code():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading

    from kg_pipeline.llm.engine import ProviderError

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps({"error": {"code": "1305", "message": "busy"}}, ensure_ascii=False).encode()
            self.send_response(429)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            client = ChatClient(f"http://127.0.0.1:{server.server_port}/chat", None)
            with pytest.raises(ProviderError) as caught:
                client({}, 2)
            assert caught.value.code == "http_429" and caught.value.retryable
            assert caught.value.detail == "1305: busy"
        finally:
            server.shutdown()
            thread.join()
