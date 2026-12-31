"""Audit a material subset against its original independent extraction and judgment receipts."""

from collections import defaultdict

from ..graph.extraction import PAIR_SELECTION_POLICY
from ..graph.judgments import judgment_plan
from ..graph.names import normalize
from ..graph.snapshot import supported
from ..llm import Config, replay
from ..llm.plan import digest
from ..llm.storage import folder, load
from .fusion import Input, fuse
from .recount import project


def _ledger(root, job_id):
    state = load(folder(root, job_id) / "state.json")
    responses = replay(root, job_id)
    if state["summary"]["status"] != "complete" or set(responses) != set(state["requests"]):
        raise ValueError("historical job is incomplete")
    return state, responses, {a["attempt_id"]: a for a in state["attempts"]}


def _receipt(request, attempts, ledger):
    state, responses, original_attempts = ledger
    rid = request["request_id"]
    aid = request["accepted_attempt_id"]
    attempt = original_attempts.get(aid)
    if (state["requests"].get(rid) != request or rid not in responses or not attempt
            or attempts.get(aid) != attempt or attempt["request_id"] != rid
            or not attempt["provider_request_id"] or attempt["cache_hit"]
            or attempt["usage"]["input_tokens"] <= 0):
        raise ValueError("historical independent receipt differs from its ledger")
    return dict(request_id=rid, accepted_attempt_id=aid,
                provider_request_id=attempt["provider_request_id"],
                input_hash=request["input_hash"], response_hash=digest(responses[rid]))


def _original_groups(src, stage, root, extraction):
    audit = src.audit["judgments"].get(stage)
    if not audit:
        return None, {}
    ledger = _ledger(root, audit["job_id"])
    state = ledger[0]
    cfg = Config.model_validate(state["settings"])
    plan = judgment_plan(cfg, extraction[0]["metadata"], src.kind, stage,
                         state["metadata"]["objects"], state["metadata"]["version"],
                         relation_prompt=src.audit.get("relation_prompt", "original"))
    if (plan.job_id != audit["job_id"] or plan.metadata != state["metadata"]
            or plan.metadata["prompt_hash"] != audit["prompt_hash"]
            or set(state["requests"]) != {task.request_id for task in plan.tasks}):
        raise ValueError("historical judgment plan identity differs")
    groups = defaultdict(list)
    for task in plan.tasks:
        groups[task.chunk_id].append(task)
    return ledger, groups


def historical_projection(*graphs, selected_chunks, data, frozen_names=False):
    """Recount original chapter votes and audit exact judgment reuse, without a formal comparison.

    Existing literal hints and course naming are frozen historical inputs. Optionally retain
    the original verified alias labels while requiring every judgment's evidence and other
    fields to match. Changed groups remain pending.
    """
    inputs = sorted(map(Input, graphs), key=lambda src: src.kind)
    if [src.kind for src in inputs] != ["ppt", "sub"] or any(
            src.audit.get("structured_input", {}).get("plan_metadata", {}).get(
                "structured_selection_policy") != PAIR_SELECTION_POLICY for src in inputs):
        raise ValueError("historical projection requires two verified graph-6.10 sources")
    report = fuse(inputs)
    known = set().union(*(set(src.chunks) for src in inputs))
    selected = set(selected_chunks)
    if (len(selected) != len(selected_chunks) or not selected <= known
            or any(not selected.intersection(src.chunks) for src in inputs)):
        raise ValueError("invalid historical material selection")
    root = data / "runs"
    job_id, = {src.audit["extraction_job"] for src in inputs}
    extraction = _ledger(root, job_id)
    sources, receipts = {}, []

    for src in inputs:
        if extraction[0]["metadata"] != src.audit["structured_input"]["plan_metadata"]:
            raise ValueError("historical extraction plan identity differs")
        selected_source = selected.intersection(src.chunks)
        requests = src.index("Request", "request_id")
        attempts = src.index("Attempt", "attempt_id")
        extracted = []
        for request in requests.values():
            if request["stage"] == "extraction" and request["object_key"] in selected_source:
                receipt = _receipt(request, attempts, extraction)
                receipt.update(chunk_id=request["object_key"], round_no=request["vote_no"],
                               lane=src.audit["extraction_receipts"][request["request_id"]]["lane"])
                extracted.append(receipt)
        if len(extracted) != 6 * len(selected_source):
            raise ValueError("historical selection lacks three teaching and relation rounds")
        receipts.extend(extracted)

        objects, relation_groups, explanations, threshold = project(
            src, report, None, None, False, chunk_ids=selected_source)
        preferred = {normalize(name) for name in src.audit["course_mapping"]["alias_heads"]}
        decisions = {(d["stage"], d["target_id"]): d for d in src.decisions.values()}
        knowledge, edges, judgments = set(), set(), {}
        for stage, targets in objects.items():
            ledger, original = _original_groups(src, stage, root, extraction)
            reused, pending = [], []
            for target_id, obj in targets.items():
                rows = explanations[target_id] if stage == "explanation" else relation_groups[target_id][1]
                relation_fields = (dict(relation_key=list(relation_groups[target_id][0]),
                                        condition=obj["target"]["condition"]) if stage == "relation" else {})
                historical_input = ledger[0]["metadata"]["objects"].get(target_id) if target_id in original else None
                expanded_names = False
                for key in ("names", "head", "tail"):
                    if key in obj["target"]:
                        obj["target"][key].sort(key=lambda name: (normalize(name) not in preferred,
                                                                normalize(name), name))
                        if frozen_names and historical_input:
                            prior_names = historical_input["target"].get(key, [])
                            if set(obj["target"][key]) < set(prior_names):
                                obj["target"][key] = list(prior_names)
                                expanded_names = True
                if obj != historical_input:
                    pending.append(dict(target_id=target_id, input=obj, requests=3,
                                        selected_evidence_runs=[dict(evidence_id=eid, run_id=rid) for eid, rid in
                                            sorted({(r["evidence_id"], r["run_id"]) for r in rows})],
                                        **relation_fields,
                                        reason="changed_input" if target_id in original else "new_target"))
                    continue
                tasks = original[target_id]
                decision = decisions[(stage, target_id)]
                if (len(tasks) != 3 or decision["evidence_hash"] != digest(obj)
                        or decision["request_ids"] != [task.request_id for task in tasks]):
                    raise ValueError("historical judgment decision differs from exact input")
                votes, original_receipts = [], []
                for task in tasks:
                    request = requests[task.request_id]
                    if request["input_hash"] != task.input_hash:
                        raise ValueError("historical judgment request body differs")
                    original_receipts.append(_receipt(request, attempts, ledger))
                    votes.append(dict(task.validate(ledger[1][task.request_id]), request_id=task.request_id))
                if votes != decision["votes"]:
                    raise ValueError("historical judgment votes differ from the raw responses")
                receipts.extend(original_receipts)
                common = supported(decision)
                present = sorted({row["run_id"] for row in rows if row["evidence_id"] in common})
                accepted = len(present) >= threshold
                if accepted:
                    if stage == "explanation":
                        knowledge.add(target_id)
                    else:
                        edges.add(relation_groups[target_id][0])
                reused.append(dict(target_id=target_id, decision_id=decision["decision_id"],
                                   evidence_hash=digest(obj), accepted=accepted,
                                   used_frozen_names=expanded_names,
                                   evidence_ids=sorted(common), present_in_runs=present, **relation_fields,
                                   request_ids=[r["request_id"] for r in original_receipts],
                                   accepted_attempt_ids=[r["accepted_attempt_id"] for r in original_receipts],
                                   provider_request_ids=[r["provider_request_id"] for r in original_receipts]))
            judgments[stage] = dict(reusable=reused, pending=pending)
        vertices = knowledge | {cid for h, _, t in edges for cid in (h, t)}
        sources[src.kind] = dict(snapshot_id=src.snap["snapshot_id"],
                                 chunks=sorted(selected_source), extraction_receipts=extracted,
                                 judgments=judgments,
                                 counts_basis="exact_reused_judgments",
                                 counts=dict(K=len(knowledge), R=len(vertices-knowledge), V=len(vertices), E=len(edges)),
                                 knowledge=sorted(knowledge), edges=[list(key) for key in sorted(edges)])

    for field in ("accepted_attempt_id", "provider_request_id"):
        if len({r[field] for r in receipts}) != len(receipts):
            raise ValueError("historical projection repeats an independent receipt")
    return dict(status="diagnostic", name_scope="historical_chapter" if frozen_names else "selected_materials",
                parent_scope_id=inputs[0].scope["scope_id"],
                parent_coverage=inputs[0].scope["coverage"], sources=sources,
                mapping_version=inputs[0].snap["mapping_version"],
                model=extraction[0]["settings"]["model"],
                prompt_version=extraction[0]["settings"]["prompt_version"],
                extraction_job=job_id, extraction_requests=6 * len(selected),
                judgment_requests_reusable=3 * sum(len(stage["reusable"]) for source in sources.values()
                                                  for stage in source["judgments"].values()),
                judgment_requests_pending=3 * sum(len(stage["pending"]) for source in sources.values()
                                                 for stage in source["judgments"].values()))
