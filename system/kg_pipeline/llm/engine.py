"""Serialize reservations, perform bounded calls and atomically adopt one response per key."""

from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import deque
from decimal import Decimal
import json
import platform
import subprocess
import time

from ..config import ROOT, VERSION
from ..contracts import stable_id, validate_record
from ..contracts.cli import reject_constant, unique_object
from .plan import digest, money
from .storage import checkpoint, folder, load, other_spending, replay, save, status, writer


def now():
    return datetime.now(timezone.utc).isoformat()


def environment():
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, timeout=5,
                                         stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        commit = None
    return dict(version=VERSION, python=platform.python_version(), commit=commit,
                lock_hash=digest((ROOT / "uv.lock").read_text(encoding="utf8")))


def new_state(plan):
    meta = plan.metadata
    runs, requests = {}, {}
    for task in plan.tasks:
        base = dict(course_id=meta["course_id"], schema_version="1.0", status="pending",
                    run_id=task.run_id, config_hash=meta["config_hash"])
        if task.run_id and task.run_id not in runs:
            run = dict(base, record_type="Run", source_kind=task.source, replicate_no=task.number,
                       started_at=None, finished_at=None, request_attempts=0,
                       token_usage=dict(input_tokens=0, output_tokens=0),
                       **{k: meta[k] for k in ("experiment_id", "group_no", "scope_id",
                                              "dataset_version", "prompt_hash", "model")})
            validate_record(run)
            runs[task.run_id] = run
        request = dict(base, record_type="Request", request_id=task.request_id, stage=task.stage,
                       object_key=task.chunk_id, decision_id=task.decision_id, vote_no=task.number,
                       input_hash=task.input_hash, accepted_attempt_id=None)
        validate_record(request)
        requests[task.request_id] = request
    state = dict(job_id=plan.job_id, metadata=meta, environment=environment(), created_at=now(),
                settings=plan.config.model_dump(exclude={"budget_cny"}),
                system_prompt=plan.tasks[0].body["messages"][0]["content"],
                runs=runs, requests=requests, attempts=[], accounting={})
    if "extraction_inputs" in meta and all(task.stage == "extraction" for task in plan.tasks):
        state["system_prompts"] = {task.lane: task.body["messages"][0]["content"] for task in plan.tasks}
    return state


class ProviderError(Exception):
    def __init__(self, code, retryable=True, detail=None):
        self.code = code
        self.retryable = retryable
        self.detail = detail
        super().__init__(code)


def _content(reply, task):
    try:
        choice = reply["choices"][0]
        message = choice["message"]
        if choice["finish_reason"] != "stop" or not isinstance(message, dict) or message.get("tool_calls"):
            raise ValueError
        raw = message["content"]
        if not isinstance(raw, str):
            raise ValueError
        result = json.loads(raw, parse_constant=reject_constant, object_pairs_hook=unique_object)
        if task.validate:
            task.validate(result)
            return result
        text = task.body["messages"][1]["content"]
        if not isinstance(result, dict) or set(result) != {"items"} or not isinstance(result["items"], list):
            raise ValueError
        for item in result["items"]:
            if (not isinstance(item, dict) or set(item) != {"name", "quote"}
                    or not all(isinstance(v, str) and v.strip() for v in item.values())
                    or item["quote"] not in text):
                raise ValueError
        return result
    except (KeyError, ValueError, IndexError, TypeError, RecursionError):
        raise ProviderError("invalid_output") from None


def _attempt(state, task, config, directory, send, *, position=None, started=None):
    position = len(state["attempts"]) if position is None else position
    attempt = state["attempts"][position-1]
    charge = state["accounting"][attempt["attempt_id"]]
    req = state["requests"][task.request_id]
    started = time.monotonic() if started is None else started
    retryable = True
    detail = None
    try:
        response = send(task.body, config.timeout_seconds)
        if not isinstance(response, dict):
            raise ProviderError("invalid_response")
        rid = response.get("id")
        if isinstance(rid, str) and rid.strip():
            attempt["provider_request_id"] = rid
        usage = response.get("usage")
        inputs = usage.get("prompt_tokens") if isinstance(usage, dict) else None
        outputs = usage.get("completion_tokens") if isinstance(usage, dict) else None
        if type(inputs) is not int or type(outputs) is not int or inputs <= 0 or outputs < 0:
            raise ProviderError("missing_usage", False)
        attempt["usage"] = dict(input_tokens=inputs, output_tokens=outputs)
        charge.update(state="actual", amount_cny=money(config.price(inputs, outputs)))
        if inputs > config.input_token_cap or outputs > config.max_tokens:
            raise ProviderError("usage_exceeds_cap", False)
        try:
            payload = _content(response, task)
        except ProviderError as exc:
            if task.validate:
                # Isolate model text only. Never cache headers, credentials or a usable response ref.
                try:
                    choice = response["choices"][0]
                    raw = choice["message"]["content"]
                    finish_reason = choice.get("finish_reason")
                    tool_calls = bool(choice["message"].get("tool_calls"))
                except (TypeError, KeyError, IndexError):
                    raw = None
                    finish_reason = None
                    tool_calls = None
                name = f"rejected-{position}.json"
                rejection = dict(request_id=task.request_id, invalid_reason=exc.code,
                                 content=raw if isinstance(raw, str) else None,
                                 finish_reason=finish_reason, tool_calls=tool_calls)
                save(directory / name, rejection)
                charge.update(rejected_ref=name, rejected_hash=digest(rejection))
            raise
    except (TimeoutError, OSError) as exc:
        attempt["error"] = "timeout" if isinstance(exc, TimeoutError) else "transport_error"
    except ProviderError as exc:
        attempt["error"], retryable, detail = exc.code, exc.retryable, exc.detail
    else:
        name = f"a{position}.json"
        save(directory / name, payload)
        charge.update(response_hash=digest(payload), empty=payload.get("items") == [])
        attempt["response_ref"] = name
        req.update(status="complete", accepted_attempt_id=attempt["attempt_id"])
    if attempt["error"]:
        req["status"] = "failed"
        if charge["state"] == "reserved":
            charge["state"] = "uncertain"
        if detail:
            charge["error_detail"] = str(detail)[:240]
    charge["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    attempt["finished_at"] = now()
    validate_record(attempt)
    validate_record(req)
    return retryable


def _recover(state):
    for attempt in state["attempts"]:
        if not attempt["finished_at"]:
            attempt.update(error="interrupted", finished_at=now())
            state["requests"][attempt["request_id"]]["status"] = "failed"
            state["accounting"][attempt["attempt_id"]]["state"] = "uncertain"


def _reserve(state, task, reserve):
    req = state["requests"][task.request_id]
    run = state["runs"].get(task.run_id)
    used = sum(a["request_id"] == task.request_id for a in state["attempts"])
    started = now()
    if run:
        run.update(started_at=run["started_at"] or started, finished_at=None)
    req["status"] = "running"
    course = req["course_id"]
    aid = stable_id("attempt", course, [task.request_id, used+1])
    state["attempts"].append(dict(record_type="Attempt", schema_version="1.0",
        course_id=course, request_id=task.request_id, attempt_id=aid,
        provider_request_id=None, started_at=started, finished_at=None,
        usage=dict(input_tokens=0, output_tokens=0), error=None, response_ref=None, cache_hit=False))
    state["accounting"][aid] = dict(state="reserved", amount_cny=money(reserve))
    return len(state["attempts"])


def _rate_limit_delay(state, task):
    """Bounded pause before re-sending one rate-limited request; never adds attempts."""
    used = sum(attempt["request_id"] == task.request_id for attempt in state["attempts"])
    return min(2 ** max(0, used - 1), 20)


def _parallel(plan, state, directory, send, commit, stop, *, limit, workers, progress):
    """One writer reserves each wave before dispatch and adopts each independent reply."""
    cfg = plan.config
    recent_transport = deque(maxlen=6)
    transient = {"transport_error", "timeout", "http_408", "http_429", "http_500", "http_502", "http_503", "http_504"}
    pending = [t for t in plan.tasks if not state["requests"][t.request_id]["accepted_attempt_id"]]
    if limit is not None:
        pending = pending[:limit]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for start in range(0, len(pending), workers):
            wave = pending[start:start+workers]
            while wave:
                if stop.exists():
                    return commit("cancelled")
                if cfg.reserve is None:
                    return commit("missing_price_or_cap")
                if Decimal(cfg.budget_cny or "0") <= 0 and not cfg.free:
                    return commit("budget_exhausted")
                available = Decimal(state["summary"]["remaining_cny"])
                dispatch, retry = [], []
                for task in wave:
                    used = sum(a["request_id"] == task.request_id for a in state["attempts"])
                    if used >= cfg.retries+1:
                        continue
                    if available < cfg.reserve:
                        retry.append(task)
                        continue
                    if digest(task.body) != task.input_hash:
                        raise ValueError("request changed after planning")
                    available -= cfg.reserve
                    dispatch.append((task, _reserve(state, task, cfg.reserve), time.monotonic()))
                if not dispatch:
                    if retry:
                        return commit("budget_exhausted")
                    break
                commit("running")
                futures = {pool.submit(send, t.body, cfg.timeout_seconds):(t, pos, begun) for t, pos, begun in dispatch}
                terminal = None
                pause = 0
                for future in as_completed(futures):
                    task, pos, begun = futures[future]
                    retryable = _attempt(state, task, cfg, directory, lambda *_: future.result(),
                                         position=pos, started=begun)
                    run = state["runs"].get(task.run_id)
                    if run:
                        run["finished_at"] = state["attempts"][pos-1]["finished_at"]
                    error = state["attempts"][pos-1]["error"]
                    recent_transport.append(error in transient)
                    if error in ("missing_usage", "usage_exceeds_cap"):
                        state["blocked"] = error
                        terminal = error
                    elif error and not retryable:
                        terminal = error
                    elif error:
                        retry.append(task)
                        if error == "http_429":
                            pause = max(pause, _rate_limit_delay(state, task))
                    result = commit("running")
                    if progress:
                        progress(result)
                if terminal:
                    return commit(terminal)
                if sum(recent_transport) >= 3:
                    return commit("transport_unstable")
                if retry and pause:
                    time.sleep(pause)
                wave = retry
    return commit("limit" if limit is not None and len(pending) == limit else
                  "failed_requests" if any(r["status"] == "failed" for r in state["requests"].values()) else "partial")


def execute(plan, root, send, *, limit=None, request_id=None, progress=None, workers=1):
    """One account writer; optionally reserve and dispatch batched independent calls."""
    if type(workers) is not int or not 1 <= workers <= 8:
        raise ValueError("workers must be between one and eight")
    config = plan.config
    directory = folder(root, plan.job_id)
    budget = Decimal(config.budget_cny or "0")
    with writer(directory):
        path = directory / "state.json"
        previous = other_spending(directory)
        state = load(path) if path.exists() else new_state(plan)
        if state["metadata"] != plan.metadata or set(state["requests"]) != {t.request_id for t in plan.tasks}:
            raise ValueError("run manifest mismatch")
        if request_id is not None and request_id not in state["requests"]:
            raise ValueError("unknown request ID")
        if path.exists():
            replay(root, plan.job_id)
            if state.get("blocked"):
                return status(root, plan.job_id)
        _recover(state)
        stop = directory / "cancel"
        stop.unlink(missing_ok=True)

        def commit(reason):
            return checkpoint(directory, state, reason, budget, previous)

        current = commit("running")
        if config.input_token_cap and max(t.input_bytes for t in plan.tasks) > config.input_token_cap:
            return commit("input_cap_too_small")
        completed = 0
        try:
            if workers > 1 and request_id is None:
                return _parallel(plan, state, directory, send, commit, stop, limit=limit, workers=workers,
                                 progress=progress)
            for task in plan.tasks:
                req = state["requests"][task.request_id]
                if req["accepted_attempt_id"] or (request_id and task.request_id != request_id):
                    continue
                if limit is not None and completed >= limit:
                    return commit("limit")
                run = state["runs"].get(task.run_id)
                used = sum(a["request_id"] == task.request_id for a in state["attempts"])
                # An explicit single-item rerun gets one new attempt, preserving prior charges.
                allowance = 1 if request_id else config.retries + 1 - used
                for turn in range(allowance):
                    if stop.exists():
                        return commit("cancelled")
                    reserve = config.reserve
                    if reserve is None:
                        return commit("missing_price_or_cap")
                    if (budget <= 0 and not config.free) or Decimal(current["remaining_cny"]) < reserve:
                        return commit("budget_exhausted")
                    if digest(task.body) != task.input_hash:
                        raise ValueError("request changed after planning")
                    _reserve(state, task, reserve)
                    commit("running")
                    retryable = _attempt(state, task, config, directory, send)
                    if run:
                        run["finished_at"] = state["attempts"][-1]["finished_at"]
                    error = state["attempts"][-1]["error"]
                    if error in ("missing_usage", "usage_exceeds_cap"):
                        state["blocked"] = error
                        return commit(error)
                    current = commit("running")
                    if progress:
                        progress(current)
                    if req["accepted_attempt_id"]:
                        break
                    if not retryable:
                        return commit(state["attempts"][-1]["error"])
                    if error == "http_429" and turn + 1 < allowance:
                        time.sleep(_rate_limit_delay(state, task))
                completed += 1
        except KeyboardInterrupt:
            # Read the last atomic checkpoint, not a half-updated in-memory attempt.
            state = load(path)
            _recover(state)
            return commit("cancelled")
        return commit("failed_requests" if current["failures"] else "partial")
