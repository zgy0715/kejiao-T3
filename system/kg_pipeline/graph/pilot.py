"""Local inspection of raw extraction candidates. This is not a published graph."""

from collections import Counter, defaultdict
from statistics import median

from ..llm.plan import digest
from ..llm.storage import folder, load, replay, save
from .extraction import extraction_plan, identity_offsets, locate


def register(data, pilot, bundle, offsets, configs):
    return register_index(data, [(pilot/"runs", extraction_plan(bundle, cfg, offsets), bundle, offsets)
                                 for cfg in configs])


def register_index(data, jobs):
    runs = []
    for root, plan, bundle, offsets in jobs:
        scope, = [c for c in bundle if c["record_type"] == "Scope"]
        if scope["purpose"] != "trial":
            raise ValueError("only development trials may be inspected here")
        runs.append(summarize(root, plan, bundle, offsets))
    if not runs or len({r["job"] for r in runs}) != len(runs):
        raise ValueError("choose distinct pilot jobs")
    path = data / "indexes/pilots.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    save(path, dict(runs=runs, checksum=digest(runs)))
    return [{k: v for k, v in run.items() if k != "rows"} for run in runs]


def inspection(data):
    path = data / "indexes/pilots.json"
    if not path.exists():
        return dict(runs=[])
    index = load(path)
    if digest(index["runs"]) != index["checksum"]:
        raise ValueError("changed pilot index")
    return dict(runs=index["runs"])


def summarize(root, plan, bundle, offsets=None):
    state = load(folder(root, plan.job_id) / "state.json")
    if (state["metadata"] != plan.metadata or state["summary"]["status"] == "running"
            or set(state["requests"]) != {t.request_id for t in plan.tasks}):
        raise ValueError("pilot checkpoint is running or inconsistent")
    results = replay(root, plan.job_id)
    attempts = defaultdict(list)
    errors = Counter()
    for attempt in state["attempts"]:
        attempts[attempt["request_id"]].append(attempt)
        if attempt["error"]:
            errors[attempt["error"]] += 1
    chunks = {c["chunk_id"]: c for c in bundle if c["record_type"] == "Chunk"}
    rows = []
    for t in plan.tasks:
        req = state["requests"][t.request_id]
        if req["input_hash"] != t.input_hash or req["object_key"] != t.chunk_id:
            raise ValueError("wrong pilot input")
        history = attempts[t.request_id]
        first = history[0]["error"] if history else "pending"
        chunk = chunks[t.chunk_id]
        spans = chunk["source_spans"]
        label = (f'课件第 {spans[0]["page_no"]} 页' if t.source == "ppt" else
                 f'字幕第 {spans[0]["entry_id"]}–{spans[-1]["entry_id"]} 条')
        row = dict(source=t.source, label=label, round=t.number, first=first,
                   accepted=t.request_id in results, attempts=len(history), items=[], relations=[])
        rows.append(row)
        if not row["accepted"]:
            continue
        if req.get("revalidation"):
            row["revalidation"] = dict(attempt_id=req["accepted_attempt_id"], **req["revalidation"])
        response = t.validate(results[t.request_id])
        if hasattr(response, "candidate_rejections"):
            row["rejections"] = response.candidate_rejections
            row["rejection_count"] = len(response.candidate_rejections)
        mapping = offsets[t.chunk_id] if offsets is not None else identity_offsets(chunk)
        for item in response.items:
            proof = locate(chunk, mapping, item)
            row["items"].append(dict(name=item.name, role=item.role, quote=proof["quote"],
                                     pages=proof["page_refs"], times=proof["time_refs"]))
        for edge in response.relations:
            proof = locate(chunk, mapping, edge)
            row["relations"].append(dict(head=response.items[edge.head].name, tail=response.items[edge.tail].name,
                                         kind=edge.type, condition=edge.condition, quote=proof["quote"]))
    # Only failures emitted after schema validation count as structurally valid.
    structural = sum(r["first"] in {None, "unsupported_name", "unlocated_quote", "ambiguous_quote",
                                    "invalid_endpoint", "no_grounded_items"} for r in rows)
    elapsed = [a["elapsed_ms"] for a in state["accounting"].values() if "elapsed_ms" in a]
    return dict(job=plan.job_id, prompt=plan.config.prompt_version, model=plan.config.model,
                scope_id=plan.metadata["scope_id"], dataset_version=plan.metadata["dataset_version"],
                chunk_count=len(chunks), status=state["summary"]["status"], reason=state["summary"]["reason"],
                rejection_count=sum(row.get("rejection_count",0) for row in rows),
                revalidated=sum("revalidation" in row for row in rows),
                rows=rows, errors=dict(errors), structural=structural,
                median_ms=median(elapsed) if elapsed else None,
                **{k: state["summary"][k] for k in ("planned", "accepted", "attempts", "first_pass",
                    "spent_cny", "uncertain_cny", "input_tokens", "output_tokens", "sources")})
