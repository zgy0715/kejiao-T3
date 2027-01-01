"""X01 reverse lookup. Keep the source comparison immutable."""

from collections import Counter, defaultdict
from functools import partial
import hashlib
import json
import re
from typing import Literal

from ..contracts import judgment_ids, stable_id, validate_bundle
from ..contracts.base import Model, Text
from ..graph.extraction import Citation, RULES, identity_offsets, locate
from ..graph.names import normalize
from ..llm import execute, records, replay
from ..llm.engine import ProviderError
from ..llm.plan import GUARD, Plan, Task, digest
from ..llm.storage import folder, load
from .fusion import Input, linked
from .metrics import cross, delta, ratio


def retrieve(chunks, left, right):
    pages = defaultdict(list)
    for chunk in chunks:
        spans = chunk["source_spans"]
        page, = {s["page_no"] for s in spans}
        pages[chunk["asset_id"], page].append(dict(chunk_id=chunk["chunk_id"],
            text="".join(s["original_text"] for s in spans), start=spans[0]["start"]))
    hits = {}
    # A term nested inside the longer endpoint is not a second mention.
    terms = {normalize(term): i for i, names in enumerate((left, right)) for term in names}
    pattern = re.compile("|".join(re.escape(t) for t in sorted(terms, key=lambda t: (-len(t), t))))
    for key, parts in pages.items():
        parts.sort(key=lambda row: (row["start"], row["chunk_id"]))
        text = normalize("".join(p["text"] for p in parts))
        hits[key] = {terms[m.group()] for m in pattern.finditer(text)}
    ranked = sorted((key for key in hits if hits[key]), key=lambda k: (-len(hits[k]), k))
    selected = ranked[:8]
    included = {(asset, n) for asset, page in selected for n in range(page-1, page+2) if (asset, n) in pages}
    enough = any(len(hits[key] | hits.get((key[0], key[1]+d), set())) == 2
                 for key in selected for d in (-1, 1))
    return dict(terms=[left, right], selected=[list(k) for k in selected],
                ranking=[dict(asset_id=k[0], page_no=k[1], endpoints=sorted(hits[k])) for k in ranked],
                truncated=max(0, len(ranked)-8), pages=[dict(asset_id=k[0], page_no=k[1], parts=pages[k])
                                                      for k in sorted(included)],
                reason=None if enough else "insufficient_coverage" if ranked else "no_candidate_pages")
FOUND = "ppt_support_found"
NOT_FOUND = "ppt_support_not_found"
UNSURE = "insufficient_evidence"
PROMPT = GUARD + RULES + """
对照所给课件文字核查候选关系。核对两端身份、类型、方向、适用条件和对比维度。
仅明确支持时判 ppt_support_found，必须逐字引用送审片段原句。覆盖充分但未检出支持时判
ppt_support_not_found，语境不足、条件不明或冲突时判 insufficient_evidence。
只返回 JSON {"verdict":"标签","reason":"简短理由","quotes":[{"chunk_id":"片段编号","quote":"原句"}]}。
引用重复时给出从零开始的 start 字符下标，无引文时用空数组。"""

RETROSPECTIVE_POLICY = "x01-retrospective-1"
RETROSPECTIVE_PROMPT = GUARD + RULES + """
仅用送审课件文字核查候选关系，核对两端身份、类型、方向、适用条件及对比维度。
conditions 为实际候选的条件列表，空字符串表示未明示条件。对每个条件分别判断。
至少一个条件的完整候选断言得到明确支持，判 ppt_support_found；覆盖充分但所有条件均未检出支持，判
ppt_support_not_found；语境不足、条件不明或证据冲突时判 insufficient_evidence。
支持票的每条引文必须逐字出自送审片段，并标明它实际支持的 conditions 下标（从 0 开始）。
未检出支持或证据不足的引文如有，只用于说明判断，condition_index 填 null。
只返回 JSON {"verdict":"标签","reason":"简短理由","quotes":[{"chunk_id":"片段编号","quote":"原句","condition_index":0}]}。
保留原句的文字、空格、标点及大小写。引用重复时另给从零开始的 start 字符下标。无引文时用空数组。"""


class Quote(Citation):
    chunk_id: Text


class Reply(Model):
    verdict: Literal["ppt_support_found", "ppt_support_not_found", "insufficient_evidence"]
    reason: Text
    quotes: list[Quote]


class ConditionQuote(Quote):
    condition_index: int | None = None


class ConditionReply(Reply):
    quotes: list[ConditionQuote]


def _locate_quote(chunks, quote):
    if quote.chunk_id not in chunks:
        raise ProviderError("outside_review_pages")
    chunk = chunks[quote.chunk_id]
    raw = dict(chunk, text="".join(s["original_text"] for s in chunk["source_spans"]))
    return locate(raw, identity_offsets(raw), quote)


def citations(chunks, data):
    vote = Reply.model_validate(data)
    if vote.verdict == FOUND and not vote.quotes:
        raise ProviderError("missing_support")
    proofs = {}
    for q in vote.quotes:
        proof = _locate_quote(chunks, q)
        proofs[proof["evidence_id"]] = proof
    return proofs


def condition_citations(chunks, conditions, data):
    vote = ConditionReply.model_validate(data)
    if vote.verdict == FOUND and not vote.quotes:
        raise ProviderError("missing_support")
    proofs, support = {}, defaultdict(set)
    for quote in vote.quotes:
        idx = quote.condition_index
        if vote.verdict == FOUND and (idx is None or not 0 <= idx < len(conditions)):
            raise ProviderError("invalid_condition_index")
        if vote.verdict != FOUND and idx is not None:
            raise ProviderError("unsupported_condition_index")
        proof = _locate_quote(chunks, quote)
        eid = proof["evidence_id"]
        proofs[eid] = proof
        if vote.verdict == FOUND:
            support[idx].add(eid)
    return dict(proofs=proofs, support={i: sorted(ids) for i, ids in support.items()})


def plan_review(src, comparison, objects, cfg, *, policy="x01-1"):
    if policy not in ("x01-1", RETROSPECTIVE_POLICY):
        raise ValueError("unknown X01 policy")
    conditioned = policy == RETROSPECTIVE_POLICY
    prompt = RETROSPECTIVE_PROMPT if conditioned else PROMPT
    run = next(iter(src.runs.values()))
    common = dict(course_id=run["course_id"], scope_id=run["scope_id"], stage="x01",
        experiment_id=run["experiment_id"], group_no=run["group_no"], policy_version=policy,
        model=cfg.model, provider=cfg.provider, model_revision=cfg.model_revision,
        config_hash=digest(cfg.model_dump(exclude={"account", "budget_cny"})),
        prompt_hash=hashlib.sha256(prompt.encode()).hexdigest())
    meta = dict(common, source_kind="ppt", comparison_id=comparison["comparison_id"],
                dataset_version=run["dataset_version"], objects=objects)
    tasks = []
    for cid, obj in sorted(objects.items()):
        body = dict(model=cfg.model, temperature=cfg.temperature, max_tokens=cfg.max_tokens,
                    response_format={"type": "json_object"}, messages=[
                        dict(role="system", content=prompt),
                        dict(role="user", content=json.dumps(obj, sort_keys=True, ensure_ascii=False))])
        body.update(cfg.thinking_fields())
        allowed = {p["chunk_id"]: src.chunks[p["chunk_id"]] for page in obj["pages"] for p in page["parts"]}
        validator = partial(condition_citations, allowed, obj["conditions"]) if conditioned else partial(citations, allowed)
        did, requests = judgment_ids(**common, object_key=cid, evidence_ids=[],
            input_hash=digest([comparison["comparison_id"], body, list(allowed)]))
        for i, rid in enumerate(requests, 1):
            tasks.append(Task(rid, None, "ppt", i, cid, body, digest(body), validator,
                              "x01", did))
    return Plan(cfg, cfg.account + "." + digest(meta)[:32], meta, tuple(tasks))


def summary(reviews, report):
    complete = [r for r in reviews if r["status"] == "complete"]
    model = [r for r in complete if r["decision_id"]]
    selected = {r["candidate_id"] for r in complete if r["verdict"] == NOT_FOUND}
    keys = [c["key"] for c in report["candidates"] if c["id"] in selected]
    split = cross(keys, {n["id"]: n for n in report["nodes"]})

    def distribution(rows):
        counts = Counter(r["verdict"] for r in rows)
        return {k: dict(count=counts[k], share=ratio(counts[k], len(rows))) for k in (FOUND, NOT_FOUND, UNSURE)}

    return dict(total=len(reviews), completed=len(complete), model_completed=len(model),
                failed=sum(r["status"] == "failed" for r in reviews),
                pending=sum(r["status"] == "pending" for r in reviews),
                all_results=distribution(complete), model_results=distribution(model),
                not_found_cross=split, cross_delta_pp=delta(split, report["statistics"]["shared_cross"]))


def _prepare(graphs, data, config):
    from . import analyze

    report = analyze(*graphs)
    comp = report["comparison"]
    if not comp:
        raise ValueError("review requires comparable snapshots")
    inputs = sorted(map(Input, graphs), key=lambda s: s.kind)
    ppt = inputs[0]
    root = data / "runs"
    nodes = {n["id"]: n for n in report["nodes"]}
    objects, searches = {}, {}
    for candidate in report["candidates"]:
        cid = candidate["id"]
        h, kind, t = candidate["key"]
        search = retrieve(ppt.chunks.values(), nodes[h]["names"], nodes[t]["names"])
        searches[cid] = search
        if not search["reason"]:
            objects[cid] = dict(head=search["terms"][0], type=kind, tail=search["terms"][1],
                conditions=[g["condition"] for g in candidate["subtitle"]["groups"]], pages=search["pages"])
    plan = plan_review(ppt, comp, objects, config)
    if plan.tasks:
        for src in inputs:
            provider = src.audit.get("provider")
            if not provider:
                path = folder(root, src.audit["extraction_job"]) / "state.json"
                if path.exists():
                    provider = load(path)["settings"]["provider"]
            if not provider or config.provider.casefold() in {provider.casefold(), "unconfigured"}:
                raise ValueError("review requires a distinct known provider")
    return report, inputs, searches, plan


def review_estimate(*graphs, data, config):
    from ..llm import estimate

    report, _, searches, plan = _prepare(graphs, data, config)
    return dict(estimate(plan), comparison_id=report["comparison"]["comparison_id"],
                candidates=len(searches), eligible=len(plan.metadata["objects"]),
                pages=sorted({(p["asset_id"], p["page_no"]) for s in searches.values()
                              if not s["reason"] for p in s["pages"]}))


def review(*graphs, data, config, send=None, limit=None, request_id=None, expected_job=None):
    """Run only through an injected sender. Without one, return pending or replayed reviews."""
    report, inputs, searches, plan = _prepare(graphs, data, config)
    if expected_job is not None and expected_job != plan.job_id:
        raise ValueError("review job differs from the approved estimate")
    comp, ppt, objects = report["comparison"], inputs[0], plan.metadata["objects"]
    root = data / "runs"
    credentials, results, decisions, reviews, proofs = [], {}, [], [], {}
    job = None
    stamp = comp["created_at"]
    if plan.tasks:
        if send is not None:
            execute(plan, root, send, limit=limit, request_id=request_id)
        path = folder(root, plan.job_id) / "state.json"
        if path.exists():
            state = load(path)
            if state["metadata"] != plan.metadata:
                raise ValueError("review manifest mismatch")
            job, stamp = state["summary"], state["created_at"]
            credentials, results = records(root, plan.job_id), replay(root, plan.job_id)
    for cid, search in searches.items():
        votes = []
        group = [task for task in plan.tasks if task.chunk_id == cid]
        ids = [t.request_id for t in group]
        for task in group:
            if task.request_id in results:
                raw = results[task.request_id]
                evidence = task.validate(raw)
                proofs.update(evidence)
                votes.append(dict(request_id=task.request_id, verdict=raw["verdict"],
                                  evidence_ids=sorted(evidence), reason=raw["reason"]))
        counts = Counter(v["verdict"] for v in votes)
        reason, status, verdict = search["reason"], "complete", UNSURE
        did = None
        if group:
            if len(votes) < 3:
                status = "failed" if job and set(ids).intersection(job["failures"]) else "pending"
                verdict, reason = None, "missing_votes"
            else:
                label, n = counts.most_common(1)[0]
                verdict, reason = (label, "majority") if n >= 2 else (UNSURE, "three_way_split")
            if job:
                did = group[0].decision_id
                decisions.append(dict(record_type="Decision", schema_version="1.0", course_id=comp["course_id"],
                    scope_id=comp["scope_id"], stage="x01", decision_id=did, target_id=cid,
                    input_refs=[p["chunk_id"] for page in search["pages"] for p in page["parts"]],
                    evidence_hash=digest(objects[cid]), policy_version="x01-1", request_ids=ids,
                    votes=votes, verdict=verdict, reason=reason))
        review = dict(record_type="Review", schema_version="1.0", course_id=comp["course_id"],
            comparison_id=comp["comparison_id"], candidate_id=cid, decision_id=did,
            status=status, verdict=verdict, reason=reason, vote_counts=dict(counts),
            page_ids=sorted({p["asset_id"] for p in search["pages"]}),
            quotes=sorted({e for v in votes if v["verdict"] == verdict for e in v["evidence_ids"]}),
            model=config.model, config_hash=plan.metadata["config_hash"],
            query_terms=sorted(set(sum(search["terms"], []))), searched_at=stamp)
        review["review_id"] = stable_id("review", comp["course_id"], [review, search, votes])
        reviews.append(review)
    extra = credentials + decisions + [e for k, e in proofs.items() if k not in ppt.evidence]
    linked(inputs, [comp, *extra, *reviews])
    return dict(comparison_id=comp["comparison_id"], reviews=reviews, searches=searches,
                records=credentials + decisions + list(proofs.values()), job=job,
                summary=summary(reviews, report))
