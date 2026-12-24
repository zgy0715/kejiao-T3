"""Reconsider rejected graph-5 responses without creating attempts or changing charges."""

from collections import Counter
from decimal import Decimal

from pydantic import ValidationError

from ..contracts import validate_bundle
from ..llm.engine import ProviderError, now
from ..llm.plan import digest, money
from ..llm.storage import checkpoint, folder, load, other_spending, rejected_payload, replay, writer


POLICY = "graph-5-candidate-2"
SCHEMA_ERRORS = {"invalid_item_schema", "invalid_relation_schema", "invalid_detail_schema"}


def revalidate(plan, root, *, apply=False):
    """Preview or atomically adopt the first newly valid reply for each unaccepted request."""
    if plan.config.prompt_version != "graph-5" or any(t.stage != "extraction" for t in plan.tasks):
        raise ValueError("offline revalidation is restricted to graph-5 extraction")
    if plan.config.reserve is None:
        raise ValueError("offline revalidation requires original price and token limits")
    directory = folder(root, plan.job_id)
    path = directory / "state.json"
    if not path.is_file():
        raise ValueError("missing extraction checkpoint")

    with writer(directory):
        state = load(path)
        tasks = {t.request_id: t for t in plan.tasks}
        if (state["job_id"] != plan.job_id or state["metadata"] != plan.metadata
                or set(state["requests"]) != set(tasks)):
            raise ValueError("run manifest mismatch")
        if (state["summary"]["status"] == "running" or state.get("blocked")
                or any(not a["finished_at"] for a in state["attempts"])):
            raise ValueError("only a stopped, unblocked job can be revalidated")

        def validate_credentials():
            validate_bundle(list(state["runs"].values()) + list(state["requests"].values()) + state["attempts"])

        validate_credentials()
        for key, task in tasks.items():
            req = state["requests"][key]
            if (req["request_id"] != key or req["run_id"] != task.run_id
                    or req["object_key"] != task.chunk_id or req["vote_no"] != task.number
                    or req["stage"] != task.stage or req["config_hash"] != plan.metadata["config_hash"]
                    or req["input_hash"] != task.input_hash or digest(task.body) != task.input_hash):
                raise ValueError("checkpoint request differs from plan")
        for key, payload in replay(root, plan.job_id).items():
            tasks[key].validate(payload)

        provider_ids = Counter(a["provider_request_id"] for a in state["attempts"])
        recoverable, rejected = [], Counter()
        for position, attempt in enumerate(state["attempts"], 1):
            key = attempt["request_id"]
            req = state["requests"][key]
            charge = state["accounting"][attempt["attempt_id"]]
            if req["accepted_attempt_id"] or not charge.get("rejected_ref"):
                continue
            inputs, outputs = attempt["usage"]["input_tokens"], attempt["usage"]["output_tokens"]
            if (attempt["error"] != "invalid_output" or charge["state"] != "actual"
                    or not attempt["provider_request_id"] or provider_ids[attempt["provider_request_id"]] != 1
                    or not 0 < inputs <= plan.config.input_token_cap or not 0 < outputs <= plan.config.max_tokens
                    or charge["amount_cny"] != money(plan.config.price(inputs, outputs))):
                rejected["ineligible_attempt"] += 1
                continue
            raw, payload, finish = rejected_payload(directory, position, attempt, charge)
            if payload is None or (finish == "legacy_unrecorded" and outputs == plan.config.max_tokens):
                rejected["unverifiable_response"] += 1
                continue
            try:
                result = tasks[key].validate(payload)
            except (ProviderError, ValidationError) as exc:
                rejected[getattr(exc, "code", "invalid_output")] += 1
                continue
            reasons = Counter(r["reason"] for r in result.candidate_rejections)
            # Legacy files do not record finish_reason. Require complete strict JSON,
            # a grounded result and a schema error that explains the original rejection.
            if not result.items or not (SCHEMA_ERRORS & reasons.keys()):
                rejected["no_candidate_schema_recovery"] += 1
                continue
            receipt = dict(policy=POLICY, reviewed_at=now(), rejected_ref=charge["rejected_ref"],
                           rejected_hash=digest(raw), response_hash=digest(payload), finish_reason=finish,
                           candidate_rejections=len(result.candidate_rejections))
            req.update(status="complete", accepted_attempt_id=attempt["attempt_id"], revalidation=receipt)
            recoverable.append(dict(request_id=key, attempt_id=attempt["attempt_id"],
                                    source=tasks[key].source, round=tasks[key].number,
                                    items=len(result.items), relations=len(result.relations),
                                    rejections=dict(reasons), finish_reason=finish))

        validate_credentials()
        if apply and recoverable:
            current = checkpoint(directory, state, state["summary"]["reason"],
                                 Decimal(plan.config.budget_cny or "0"), other_spending(directory))
        else:
            current = state["summary"]
        return dict(job_id=plan.job_id, applied=apply, recoverable=len(recoverable),
                    recovered=recoverable, rejected=dict(rejected), summary=current)
