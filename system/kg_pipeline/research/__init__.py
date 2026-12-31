"""Offline analysis of verified source snapshots."""

from collections import defaultdict

from ..config import VERSION
from ..contracts import relation_key, stable_id
from ..graph.course_mapping import canonical_labels, usage as mapping_usage
from .fusion import Input, fuse, linked
from .metrics import compare, describe
from .review import review
from .recount import recount
from .retrospective import historical_projection
from .sampling import inspection

__all__ = ["analyze", "review", "recount", "historical_projection"]

POLICY = "research-1"


def canonical(src, key):
    h, kind, t = key
    return relation_key(src.ids[h], kind, src.ids[t])


def exclusions(src):
    reasons, targets = defaultdict(set), defaultdict(set)
    for row in src.audit["excluded"]:
        if "key" in row:
            reasons[canonical(src, row["key"])].add(row["reason"])
        if "target" in row:
            targets[row["target"]].add(row["reason"])
    for edge in src.audit["edges"]:
        ids = src.mentions
        h, t = ids[edge["head"]]["concept_id"], ids[edge["tail"]]["concept_id"]
        if not h or not t or h == t:
            continue
        original = relation_key(h, edge["type"], t)
        target = stable_id("group", src.snap["course_id"], [src.kind, original, edge["condition"]])
        reasons[canonical(src, original)].update(targets.get(target, ()))
    return reasons


def analyze(*graphs):
    if not graphs:
        raise ValueError("at least one graph required")
    inputs = sorted(map(Input, graphs), key=lambda s: s.kind)
    result = fuse(inputs)
    result.update(version=VERSION, policy=POLICY)
    for src in inputs:
        src.mentions = src.index("Mention", "mention_id")
        src.stable = {canonical(src, key) for key in src.audit["stages"]["stable"]}
    nodes = {n["id"]: n for n in result["nodes"]}
    result["statistics"] = {src.kind: describe(src, nodes) for src in inputs}
    receipt = inputs[0].audit.get("course_mapping")
    if receipt is not None:
        result["statistics"]["course_mapping"] = mapping_usage(receipt)
        labels = canonical_labels(result["snapshot"]["course_id"], receipt)
        result["canonical_names"] = {cid: labels[cid] for cid in nodes if cid in labels}
    if result["unavailable"]:
        return result
    ppt, sub = inputs
    snap = result["snapshot"]
    course = snap["course_id"]
    comparison = stable_id("comparison", course, [POLICY, snap["input_snapshot_ids"]])
    candidates = []
    rejected = exclusions(ppt)
    for edge in result["edges"]:
        if edge["state"] == "subtitle_only_candidate":
            h, kind, t = edge["key"]
            cid = stable_id("relation", course, [comparison, edge["key"]])
            chapters = [nodes[n]["primary_chapter"] for n in (h, t)]
            candidates.append(dict(id=cid, comparison_id=comparison, key=edge["key"],
                primary_chapters=chapters, cross_chapter=chapters[0] != chapters[1] if all(chapters) else None,
                ppt_exclusions=sorted(rejected[tuple(edge["key"])]), subtitle=edge["sources"][0]))
    record = dict(record_type="Comparison", schema_version="1.0", course_id=course,
                  comparison_id=comparison, scope_id=snap["scope_id"], mapping_version=snap["mapping_version"],
                  ppt_snapshot_id=ppt.snap["snapshot_id"], subtitle_snapshot_id=sub.snap["snapshot_id"],
                  raw_diff=[c["id"] for c in candidates], metrics={}, created_at=snap["created_at"])
    record["metrics"] = compare(result["statistics"], ppt, sub, nodes)
    linked(inputs, [snap, record])
    result.update(comparison=record, candidates=candidates,
                  stable_diff=[list(key) for key in sorted(sub.stable - ppt.stable)])
    result["inspection"] = inspection(inputs, candidates)
    return result
