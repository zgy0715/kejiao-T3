"""Independent X01 on a fixed, completed retrospective material selection."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

from ..contracts import relation_key, stable_id
from ..graph.names import normalize
from ..llm import replay
from ..llm.plan import Plan, digest
from ..llm.storage import folder, load
from .metrics import cross, delta, ratio
from .review import FOUND, NOT_FOUND, RETROSPECTIVE_POLICY, UNSURE, plan_review, retrieve


@dataclass(frozen=True)
class PreparedReview:
    report: dict
    searches: dict
    plan: Plan
    page_count: int
    report_hash: str
    search_hash: str


def validate_study(report, projections):
    scope = report["study_scope"]
    course, sid = scope["course"], scope["study_scope_id"]
    protocol = "retrospective-strata-1"
    if (report["status"] != "retrospective_selected_materials_complete" or
            report["pending_semantic_requests"] or scope["protocol"] != protocol or
            sid != stable_id("scope", course, [protocol, {k: v for k, v in scope.items() if k != "study_scope_id"}])):
        raise ValueError("X01 requires a completed, frozen retrospective scope")
    comparison = stable_id("comparison", course, [protocol, sid,
        {chapter: digest(projection) for chapter, projection in projections.items()}])
    if report["comparison_id"] != comparison or set(projections) != set(scope["chapters"]):
        raise ValueError("retrospective comparison differs from its frozen projections")
    for chapter, projection in projections.items():
        sources = projection["sources"]
        if (projection["status"] != "retrospective_chapter_complete" or projection["study_scope_id"] != sid or
                projection["judgment_requests_pending"] or
                sum(len(sources[k]["chunks"]) for k in ("ppt", "sub")) != scope["selected_chunks"][chapter]):
            raise ValueError("retrospective chapter selection differs")
    return scope


def _selected_pages(report, projections):
    scope = validate_study(report, projections)
    course = scope["course"]
    chunks = {}
    for projection in projections.values():
        source = projection["sources"]["ppt"]
        reference = projection["source_files"]["ppt"]
        original = Path(reference["path"]).read_bytes()
        if sha256(original).hexdigest() != reference["sha256"]:
            raise ValueError("selected PPT snapshot checksum differs")
        records = json.loads(original)["records"]
        if records[-1]["snapshot_id"] != source["snapshot_id"]:
            raise ValueError("selected PPT snapshot identity differs")
        selected = set(source["chunks"])
        pages = {row["chunk_id"]: row for row in records if row["record_type"] == "Chunk"
                 and row["chunk_id"] in selected}
        if (set(pages) != selected or len(selected) != len(source["chunks"]) or set(pages) & chunks.keys() or
                any(row["source_kind"] != "ppt" or row["course_id"] != course for row in pages.values())):
            raise ValueError("selected PPT chunks differ")
        chunks.update(pages)
    return chunks


def prepare_review(report, projections, config):
    """Check the comparison and original PPT hashes, then plan only covered candidates."""
    scope = report["study_scope"]
    provider = scope["controls"]["provider"]
    if not provider or config.provider.casefold() in {provider.casefold(), "unconfigured"}:
        raise ValueError("review requires a distinct known provider")
    chunks = _selected_pages(report, projections)
    course, comparison = scope["course"], report["comparison_id"]
    edges = {tuple(edge["key"]): edge for edge in report["edges"] if edge["state"] == "subtitle_only_candidate"}
    candidates = {tuple(row["key"]): row for row in report["candidates"]}
    if set(edges) != set(candidates) or len(candidates) != len(report["candidates"]):
        raise ValueError("retrospective subtitle difference differs")
    searches, objects = {}, {}
    for key, candidate in sorted(candidates.items()):
        cid = candidate["id"]
        if (key != relation_key(*key) or cid != stable_id("relation", course, [comparison, "subtitle_candidate", key])):
            raise ValueError("retrospective candidate identity differs")
        groups = edges[key]["groups"]
        if not groups or any(group["source"] != "sub" for group in groups) or set(candidate["evidence_ids"]) != {
                eid for group in groups for eid in group["evidence_ids"]}:
            raise ValueError("retrospective candidate evidence differs")
        head, kind, tail = key
        left, right = (report["nodes"][node]["names"] for node in (head, tail))
        if not left or not right or set(map(normalize, left)) & set(map(normalize, right)):
            raise ValueError("retrospective candidate endpoint aliases are ambiguous")
        search = retrieve(chunks.values(), left, right)
        searches[cid] = search
        if not search["reason"]:
            objects[cid] = dict(head=left, type=kind, tail=right,
                conditions=sorted({group["condition"] for group in groups}), pages=search["pages"])
    context = SimpleNamespace(chunks=chunks, runs={"retrospective": dict(course_id=course,
        scope_id=scope["study_scope_id"], experiment_id=f"experiment:{course}:{config.experiment}",
        group_no=config.group, dataset_version=digest([comparison, chunks])[:24])})
    plan = plan_review(context, {"comparison_id": comparison}, objects, config, policy=RETROSPECTIVE_POLICY)
    pages = {(chunk["asset_id"], span["page_no"]) for chunk in chunks.values() for span in chunk["source_spans"]}
    return PreparedReview(report, searches, plan, len(pages), digest(report), digest(searches))


def review_groups(plan, root):
    """Replay every independent receipt, preserving condition-level votes and missing votes."""
    if plan.metadata["policy_version"] != RETROSPECTIVE_POLICY:
        raise ValueError("expected condition-aware X01 plan")
    if plan.job_id != plan.config.account + "." + digest(plan.metadata)[:32]:
        raise ValueError("review plan changed after freezing")
    path = folder(root, plan.job_id) / "state.json"
    state = load(path) if path.exists() else None
    job = state["summary"] if state else None
    results = replay(root, plan.job_id) if state else {}
    if state and (state["metadata"] != plan.metadata or state["settings"] != plan.config.model_dump(exclude={"budget_cny"}) or
            set(state["requests"]) != {t.request_id for t in plan.tasks}):
        raise ValueError("review manifest mismatch")
    attempts = {a["attempt_id"]: a for a in state["attempts"]} if state else {}
    grouped = defaultdict(list)
    for task in plan.tasks:
        grouped[task.chunk_id].append(task)
    groups, proofs, provider_ids = {}, {}, set()
    for cid, tasks in grouped.items():
        votes = []
        conditions = plan.metadata["objects"][cid]["conditions"]
        for task in tasks:
            if task.request_id not in results:
                continue
            request = state["requests"][task.request_id]
            receipt = attempts[request["accepted_attempt_id"]]
            pid = receipt["provider_request_id"]
            if (request["input_hash"] != task.input_hash or request.get("revalidation") or not pid or pid in provider_ids or
                    receipt["cache_hit"] or receipt["error"] or not receipt["finished_at"] or
                    receipt["usage"]["input_tokens"] <= 0 or state["accounting"][receipt["attempt_id"]]["state"] != "actual"):
                raise ValueError("review requires distinct original provider receipts")
            provider_ids.add(pid)
            raw = results[task.request_id]
            evidence = task.validate(raw)
            proofs.update(evidence["proofs"])
            votes.append(dict(request_id=task.request_id, attempt_id=receipt["attempt_id"], provider_request_id=pid,
                verdict=raw["verdict"], reason=raw["reason"], evidence_ids=sorted(evidence["proofs"]),
                condition_evidence=[dict(index=i, evidence_ids=ids) for i, ids in sorted(evidence["support"].items())]))
        counts = Counter(v["verdict"] for v in votes)
        confirmed, quote_ids = [], set()
        status, verdict, reason = "complete", None, "missing_votes"
        if len(votes) != 3:
            status = "failed" if job and set(job["failures"]) & {t.request_id for t in tasks} else "pending"
        else:
            label, count = counts.most_common(1)[0]
            verdict, reason = (label, "majority") if count >= 2 else (UNSURE, "three_way_split")
            if verdict == FOUND:
                condition_counts = Counter(row["index"] for v in votes for row in v["condition_evidence"])
                confirmed = sorted(i for i, n in condition_counts.items() if n >= 2)
                if not confirmed:
                    verdict, reason = UNSURE, "condition_vote_split"
                quote_ids = {eid for v in votes for row in v["condition_evidence"] if row["index"] in confirmed
                             for eid in row["evidence_ids"]}
            else:
                quote_ids = {eid for v in votes if v["verdict"] == verdict for eid in v["evidence_ids"]}
        groups[cid] = dict(decision_id=tasks[0].decision_id, status=status, verdict=verdict, reason=reason,
            request_ids=[t.request_id for t in tasks], votes=votes, vote_counts=dict(counts),
            matched_conditions=[conditions[i] for i in confirmed], matched_condition_indices=confirmed,
            quotes=sorted(quote_ids))
    return dict(groups=groups, job=job, evidence=proofs, unique_provider_receipts=len(provider_ids),
                searched_at=state["created_at"] if state else None)


def _distribution(rows):
    complete = [row for row in rows if row["status"] == "complete"]
    counts = Counter(row["verdict"] for row in complete)
    return dict(total=len(rows), completed=len(complete), model_completed=sum(bool(r["request_ids"]) for r in complete),
        pending=sum(r["status"] == "pending" for r in rows), failed=sum(r["status"] == "failed" for r in rows),
        all_results={label: dict(count=counts[label], share=ratio(counts[label], len(complete)))
                     for label in (FOUND, NOT_FOUND, UNSURE)})


def review_result(prepared, root):
    """Return the immutable comparison's separate review, including retrieval-only dispositions."""
    report, plan = prepared.report, prepared.plan
    if prepared.report_hash != digest(report) or prepared.search_hash != digest(prepared.searches):
        raise ValueError("retrospective comparison or retrieval changed after planning")
    evidence = review_groups(plan, root)
    reviews = []
    edges = {tuple(edge["key"]): edge for edge in report["edges"]}
    for candidate in report["candidates"]:
        cid = candidate["id"]
        search = prepared.searches[cid]
        decision = evidence["groups"].get(cid, dict(decision_id=None, status="complete", verdict=UNSURE,
            reason=search["reason"], request_ids=[], votes=[], vote_counts={}, matched_conditions=[],
            matched_condition_indices=[], quotes=[]))
        row = dict(candidate_id=cid, key=candidate["key"], occurrence_chapters=candidate["occurrence_chapters"],
            cross_chapter=candidate["cross_chapter"], **decision,
            subtitle_evidence_ids=candidate["evidence_ids"],
            conditions=sorted({group["condition"] for group in edges[tuple(candidate["key"])]["groups"]}),
            query_terms=search["terms"], page_ids=[dict(asset_id=p["asset_id"], page_no=p["page_no"]) for p in search["pages"]])
        reviews.append(row)
    summary = _distribution(reviews)
    summary["model_results"] = _distribution([row for row in reviews if row["request_ids"]])["all_results"]
    summary["not_found_cross"] = cross([row["key"] for row in reviews if row["verdict"] == NOT_FOUND], report["nodes"])
    shared = cross([row["key"] for row in report["edges"] if row["state"] == "shared"], report["nodes"])
    summary["shared_cross"] = shared
    summary["cross_delta_pp"] = delta(summary["not_found_cross"], shared)
    summary["by_chapter"] = {}
    for chapter in report["study_scope"]["chapters"]:
        rows = [r for r in reviews if chapter in r["occurrence_chapters"]]
        chart = _distribution(rows)
        chart["not_found_cross"] = cross([r["key"] for r in rows if r["verdict"] == NOT_FOUND], report["nodes"])
        chart["shared_cross"] = cross([e["key"] for e in report["edges"] if e["state"] == "shared" and
            any(g["chapter"] == chapter for g in e["groups"])], report["nodes"])
        chart["cross_delta_pp"] = delta(chart["not_found_cross"], chart["shared_cross"])
        summary["by_chapter"][chapter] = chart
    summary["by_type"] = {kind: _distribution([r for r in reviews if r["key"][1] == kind])
                          for kind in sorted({r["key"][1] for r in reviews})}
    version = stable_id("review", report["study_scope"]["course"], [plan.job_id, reviews])
    return dict(status="complete" if summary["completed"] == summary["total"] else "incomplete",
        review_id=version, comparison_id=report["comparison_id"], study_scope_id=report["study_scope"]["study_scope_id"],
        comparison_hash=prepared.report_hash, policy=RETROSPECTIVE_POLICY, page_count=prepared.page_count,
        model=plan.config.model, provider=plan.config.provider, config_hash=plan.metadata["config_hash"],
        prompt_hash=plan.metadata["prompt_hash"], job_id=plan.job_id, searched_at=evidence["searched_at"],
        reviews=reviews, summary=summary, job=evidence["job"], searches=prepared.searches,
        evidence=evidence["evidence"], unique_provider_receipts=evidence["unique_provider_receipts"])
