"""One writer per budget account. Readers see only atomic JSON checkpoints."""

from contextlib import contextmanager
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import time
from tempfile import NamedTemporaryFile

from ..contracts.cli import reject_constant, unique_object
from .plan import digest, money


def folder(root: Path, job_id: str) -> Path:
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,30}\.[0-9a-f]{32}", job_id):
        raise ValueError("invalid job ID")
    account, key = job_id.split(".")
    return root / account / key


def save(path, data):
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf8", delete=False) as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        stream.flush()
        os.fsync(stream.fileno())
    # A reader or indexer may briefly hold the destination open on Windows.
    # Keep the fsynced temporary file and retry the same atomic replacement.
    for delay in (0.05, 0.1, 0.2, 0.4, 0.8):
        try:
            os.replace(stream.name, path)
            return
        except PermissionError:
            time.sleep(delay)
    os.replace(stream.name, path)


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


@contextmanager
def writer(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory.parent / "writer.lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("budget account already in use") from exc
        yield


def other_spending(directory):
    total = Decimal(0)
    for path in directory.parent.glob("*/state.json"):
        if path.parent != directory:
            summary = load(path)["summary"]
            total += sum(Decimal(summary[k]) for k in ("spent_cny", "uncertain_cny", "reserved_cny"))
    return total


def _usage_totals(attempts):
    return {key: sum(attempt["usage"][key] for attempt in attempts)
            for key in ("input_tokens", "output_tokens")}


def status(root, job_id):
    state = load(folder(root, job_id) / "state.json")
    return state["summary"] | _usage_totals(state["attempts"])


def records(root, job_id):
    state = load(folder(root, job_id) / "state.json")
    return list(state["runs"].values()) + list(state["requests"].values()) + state["attempts"]


def rejected_payload(directory, position, attempt, charge):
    """Read the original model text under its original attempt identity."""
    name = f"rejected-{position}.json"
    if (charge.get("rejected_ref") != name or charge["state"] != "actual"
            or attempt["error"] != "invalid_output" or attempt["response_ref"]
            or not attempt["finished_at"] or attempt["cache_hit"]
            or not attempt["provider_request_id"] or not attempt["usage"]["input_tokens"]):
        raise ValueError("invalid rejected attempt")
    rejection = load(directory / name)
    if (rejection["request_id"] != attempt["request_id"] or rejection["invalid_reason"] != attempt["error"]
            or charge.get("rejected_hash", digest(rejection)) != digest(rejection)):
        raise ValueError("rejected response checksum or identity mismatch")
    if "finish_reason" in rejection or "tool_calls" in rejection or "rejected_hash" in charge:
        if rejection.get("finish_reason") != "stop" or rejection.get("tool_calls") is not False:
            return rejection, None, None
        finish = "stop"
    else:
        # Older checkpoints saved only text, error and request ID.
        finish = "legacy_unrecorded"
    try:
        payload = json.loads(rejection["content"], parse_constant=reject_constant, object_pairs_hook=unique_object)
    except (ValueError, TypeError, RecursionError):
        payload = None
    return rejection, payload, finish


def replay(root, job_id):
    directory = folder(root, job_id)
    state = load(directory / "state.json")
    attempts = {a["attempt_id"]: (i, a) for i, a in enumerate(state["attempts"], 1)}
    if len(attempts) != len(state["attempts"]):
        raise ValueError("duplicate attempt identity")
    results = {}
    for key, req in state["requests"].items():
        accepted = req["accepted_attempt_id"]
        if not accepted:
            continue
        position, attempt = attempts[accepted]
        if (attempt["request_id"] != key or req["request_id"] != key
                or attempt["cache_hit"] or req["status"] != "complete"):
            raise ValueError("invalid accepted attempt")
        charge = state["accounting"][accepted]
        receipt = req.get("revalidation")
        if receipt is not None:
            from ..contracts import validate_record

            validate_record(req)
            rejection, content, finish = rejected_payload(directory, position, attempt, charge)
            if (content is None or finish != receipt["finish_reason"]
                    or receipt["rejected_ref"] != charge["rejected_ref"]
                    or digest(rejection) != receipt["rejected_hash"]
                    or digest(content) != receipt["response_hash"]):
                raise ValueError("revalidated response checksum mismatch")
        else:
            name = attempt["response_ref"]
            if name != f"a{position}.json" or attempt["error"]:
                raise ValueError("invalid accepted attempt")
            content = load(directory / name)
            if digest(content) != charge["response_hash"]:
                raise ValueError("cached response checksum mismatch")
        results[key] = content
    return results


def cancel(root, job_id):
    directory = folder(root, job_id)
    if status(root, job_id)["status"] != "running":
        raise ValueError("job is not running")
    (directory / "cancel").touch()


def checkpoint(directory, state, reason, budget, previous):
    """Refresh derived run records and totals in the same commit as accepted IDs."""
    requests = state["requests"]
    attempts = state["attempts"]
    costs = state["accounting"]
    runs = state["runs"]
    paid, unknown, reserved = Decimal(0), Decimal(0), Decimal(0)
    first, seen = 0, set()
    for run in runs.values():
        run.update(request_attempts=0, token_usage={"input_tokens": 0, "output_tokens": 0})
    for attempt in attempts:
        key = attempt["request_id"]
        run = runs.get(requests[key]["run_id"])
        if run:
            run["request_attempts"] += 1
            for token, amount in attempt["usage"].items():
                run["token_usage"][token] += amount
        charge = costs[attempt["attempt_id"]]
        value = Decimal(charge["amount_cny"])
        if charge["state"] == "reserved":
            reserved += value
        elif charge["state"] == "uncertain":
            unknown += value
        else:
            paid += value
        if (key not in seen and not attempt["error"]
                and attempt["attempt_id"] == requests[key]["accepted_attempt_id"]):
            first += 1
        seen.add(key)
    for key, run in runs.items():
        members = [r for r in requests.values() if r["run_id"] == key]
        if all(r["status"] == "complete" for r in members):
            run["status"] = "complete"
        elif reason == "running":
            run["status"] = "running" if run["started_at"] else "pending"
        else:
            run["status"] = "cancelled" if reason == "cancelled" else "incomplete"
    accepted = sum(bool(r["accepted_attempt_id"]) for r in requests.values())
    failures = [k for k, r in requests.items() if r["status"] == "failed"]
    complete = accepted == len(requests)
    status_name = "complete" if complete else reason if reason in ("running", "cancelled") else "incomplete"
    sources = {}
    for source in ("ppt", "sub"):
        if not runs and state["metadata"].get("source_kind") == source:
            sources[source] = dict(attempts=len(attempts), complete_rounds=0,
                                   **{k: sum(a["usage"][k] for a in attempts)
                                      for k in ("input_tokens", "output_tokens")})
            continue
        group = [r for r in runs.values() if r["source_kind"] == source]
        sources[source] = dict(attempts=sum(r["request_attempts"] for r in group),
                               complete_rounds=sum(r["status"] == "complete" for r in group),
                               **{k: sum(r["token_usage"][k] for r in group)
                                  for k in ("input_tokens", "output_tokens")})
    state["summary"] = dict(
        job_id=state["job_id"], status=status_name, reason="complete" if complete else reason,
        planned=len(requests), accepted=accepted, attempts=len(attempts), first_pass=first,
        revalidated=sum(bool(r.get("revalidation")) for r in requests.values()),
        first_pass_ratio=first / len(seen) if seen else None,
        empty_results=sum(bool(c.get("empty")) for c in costs.values()),
        failures=failures, sources=sources, spent_cny=money(paid), uncertain_cny=money(unknown),
        reserved_cny=money(reserved), account_other_cny=money(previous), budget_cny=money(budget),
        remaining_cny=money(max(Decimal(0), budget-previous-paid-unknown-reserved)),
        **_usage_totals(attempts))
    save(directory / "state.json", state)
    return state["summary"]
