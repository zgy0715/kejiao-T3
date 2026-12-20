"""Stratified development checklists are read-only derivatives of the comparison."""

from collections import defaultdict
from random import Random

from ..contracts import relation_key

SEED = 20261219


def sample(rows, category, limit):
    random = Random(SEED)
    buckets = defaultdict(list)
    for row in rows:
        buckets[category(row)].append(row)
    for bucket in buckets.values():
        random.shuffle(bucket)
    chosen = []
    while len(chosen) < min(len(rows), limit):
        for label in sorted(buckets):
            if buckets[label] and len(chosen) < limit:
                chosen.append(buckets[label].pop())
    return chosen


def inspection(inputs, candidates):
    result = dict(seed=SEED, purpose="development_only", population={})
    for src in inputs:
        evidence = defaultdict(set)
        for row in src.audit["edges"]:
            h, t = (src.mentions[row[k]]["concept_id"] for k in ("head", "tail"))
            if h and t and h != t:
                key = relation_key(src.ids[h], row["type"], src.ids[t])
                evidence[key].add(row["evidence_id"])
        rows = [dict(key=list(k), evidence_ids=sorted(evidence[k])) for k in sorted(src.stable)]
        result["population"][src.kind] = len(rows)
        result[src.kind] = sample(rows, lambda r: r["key"][1], 50)
    result["population"]["candidates"] = len(candidates)
    result["candidates"] = [r["id"] for r in sample(candidates,
        lambda r: (r["key"][1], str(r["cross_chapter"])), 50)]
    return result
