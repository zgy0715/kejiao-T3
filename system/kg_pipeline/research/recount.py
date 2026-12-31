"""Derived research scopes reuse extractions, never the parent semantic judgments."""

from collections import defaultdict

from ..contracts import relation_key, stable_id, validate_bundle
from ..graph.extraction import extraction_config
from ..graph.judgments import decide, judgment_plan
from ..graph.names import normalize
from ..graph.snapshot import supported
from ..llm import execute, records, status
from ..llm.plan import digest
from .fusion import Input
from .metrics import KINDS, cross, delta, jaccard


def project(src, report, chapter, round_no, surface, *, chunk_ids=None):
    course = src.snap["course_id"]
    selected = {k for k, c in src.chunks.items() if chapter is None or chapter in c["chapter_ids"]}
    if chunk_ids is not None:
        requested = set(chunk_ids)
        if not requested <= selected:
            raise ValueError("material selection differs from source scope")
        selected = requested
    if not selected or chapter and any(len(src.chunks[k]["chapter_ids"]) != 1 for k in selected):
        raise ValueError("chapter missing or inseparable, prepare and extract separate chunks")
    runs = {k for k, run in src.runs.items() if not round_no or run["replicate_no"] == round_no}
    mentions = src.index("Mention", "mention_id")
    ids, names = {}, defaultdict(set)
    explain, edges = defaultdict(list), defaultdict(list)
    for row in src.audit["items"]:
        mid = row["mention_id"]
        m = mentions[mid]
        if m["chunk_id"] not in selected or row["run_id"] not in runs or not m["concept_id"]:
            continue
        name = src.audit["naming"].get(mid, {}).get("term", row["clean_name"])
        cid = (stable_id("concept", course, ["term-v1", normalize(name)]) if surface else
               report["redirects"].get(m["concept_id"], m["concept_id"]))
        ids[mid] = cid
        names[cid].add(name)
        if row["role"] == "explained":
            explain[cid].append(row)
    for edge in src.audit["edges"]:
        a, b = ids.get(edge["head"]), ids.get(edge["tail"])
        if a and b and a != b:
            edges[relation_key(a, edge["type"], b)].append(edge)
    threshold = 1 if round_no else 2
    groups = {}

    def eligible(rows):
        return len({r["run_id"] for r in rows}) >= threshold

    strict = src.snap["policy_version"] == "source-2"

    def obj(target, rows):
        result = dict(target=target, evidence={r["evidence_id"]: src.evidence[r["evidence_id"]]["quote"]
                                               for r in rows})
        if strict:
            from ..graph.structured import stable_object_context
            context = stable_object_context(rows, src.audit["structured_input"]["chunks"])
            if context:
                result["structured_evidence"] = context
        return result

    explanations = {cid: obj(dict(names=sorted(names[cid]), naming=[
        src.audit["naming"][r["mention_id"]] for r in rows if r["implicit"]]), rows)
        for cid, rows in explain.items() if eligible(rows)}
    relations = {}
    for key, rows in edges.items():
        if not eligible(rows):
            continue
        h, kind, t = key
        for condition in sorted({r["condition"] for r in rows}):
            target = stable_id("group", course, [src.kind, key, condition])
            condition_rows = [r for r in rows if r["condition"] == condition]
            if strict and not eligible(condition_rows):
                continue
            groups[target] = (key, condition_rows)
            relations[target] = obj(dict(head=sorted(names[h]), type=kind, tail=sorted(names[t]),
                                         condition=condition), condition_rows)
    return dict(explanation=explanations, relation=relations), groups, explain, threshold


def recount(*graphs, data, config, chapter=None, round_no=None, surface=False, send=None):
    from . import analyze

    report = analyze(*graphs)
    if not report["comparison"] or round_no not in (None, 1, 2, 3) or (round_no and surface):
        raise ValueError("need comparable snapshots and at most one changed factor")
    course = report["snapshot"]["course_id"]
    parent = report["comparison"]["comparison_id"]
    scope = stable_id("scope", course, [parent, chapter, round_no, surface])
    result = dict(scope_id=scope, parent_comparison_id=parent, status="pending", chapter=chapter,
                  round_no=round_no, surface=surface, judgments=[], sources={}, purpose="diagnostic")
    cfg = extraction_config(config)
    cfg_hash = digest(cfg.model_dump(exclude={"account", "budget_cny"}))
    nodes = {n["id"]: n for n in report["nodes"]}
    inputs = sorted(map(Input, graphs), key=lambda s: s.kind)
    projections = [project(src, report, chapter, round_no, surface) for src in inputs]
    root = data / "runs"
    for src, (objects, groups, explain, threshold) in zip(inputs, projections, strict=True):
        if cfg_hash != src.snap["config_hash"]:
            raise ValueError("recount model configuration mismatch")
        run = next(iter(src.runs.values()))
        context = {k: run[k] for k in ("course_id", "experiment_id", "group_no", "model",
                                        "config_hash", "dataset_version", "prompt_hash")}
        context.update(scope_id=scope, parent=parent)
        keys, knowledge = set(), set()
        for stage, targets in objects.items():
            if not targets:
                continue
            plan = judgment_plan(cfg, context, src.kind, stage, targets, scope,
                                 relation_prompt=src.audit.get("relation_prompt", "original"))
            result["judgments"].append(dict(job_id=plan.job_id, source=src.kind, stage=stage,
                                            requests=len(plan.tasks), inputs=targets))
            if send is not None:
                execute(plan, root, send)
            try:
                if status(root, plan.job_id)["status"] != "complete":
                    return result
            except FileNotFoundError:
                return result
            decisions = decide(plan, root)
            validate_bundle(records(root, plan.job_id) + decisions)
            result["judgments"][-1]["decisions"] = decisions
            for d in decisions:
                refs = supported(d)
                if not refs:
                    continue
                target = d["target_id"]
                if stage == "relation":
                    key, condition_rows = groups[target]
                    if src.snap["policy_version"] != "source-2" or len({
                            r["run_id"] for r in condition_rows if r["evidence_id"] in refs}) >= threshold:
                        keys.add(key)
                elif len({r["run_id"] for r in explain[target] if r["evidence_id"] in refs}) >= threshold:
                    knowledge.add(target)
        vertices = knowledge | {n for h, _, t in keys for n in (h, t)}
        for cid in vertices:
            root_id = report["redirects"].get(cid, cid)
            nodes.setdefault(cid, nodes.get(root_id, dict(primary_chapter=None, chapters=[])))
        result["sources"][src.kind] = dict(knowledge=sorted(knowledge), edges=[list(k) for k in sorted(keys)],
            K=len(knowledge), R=len(vertices-knowledge), V=len(vertices), E=len(keys),
            types={kind: sum(k[1] == kind for k in keys) for kind in KINDS}, cross=cross(keys, nodes))
    p, s = (result["sources"][k] for k in ("ppt", "sub"))
    left, right = (set(map(tuple, r["edges"])) for r in (p, s))
    candidate, shared = cross(right-left, nodes), cross(left & right, nodes)
    result.update(status="complete", comparison_id=stable_id("comparison", course, [scope, result["sources"]]),
        statistics=dict(shared=len(left & right), subtitle_only=len(right-left),
                        knowledge_jaccard=jaccard(set(p["knowledge"]), set(s["knowledge"])),
                        edge_jaccard=jaccard(left, right), cross_delta_pp=delta(candidate, shared),
                        candidate_cross=candidate, shared_cross=shared))
    return result
