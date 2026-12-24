"""Frozen denominators. Symmetric edges count once, and never enter directed means."""

from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from graphlib import TopologicalSorter
from itertools import combinations
from typing import get_args

from ..contracts import relation_key
from ..contracts.graph import RelationType

KINDS = get_args(RelationType)


def ratio(n, d):
    return n / d if d else None


def jaccard(a, b):
    return ratio(len(a & b), len(a | b))


def structure(nodes, edges):
    """Iterative Kosaraju followed by longest path on the component DAG."""
    forward, reverse = defaultdict(set), defaultdict(set)
    for h, kind, t in edges:
        if kind == "contains":
            forward[h].add(t)
            reverse[t].add(h)
    order, visited = [], set()
    for start in nodes:
        stack = [(start, False)]
        while stack:
            n, exiting = stack.pop()
            if exiting:
                order.append(n)
            elif n not in visited:
                visited.add(n)
                stack.append((n, True))
                stack.extend((x, False) for x in forward[n] if x not in visited)
    roots = {}
    for start in reversed(order):
        stack = [start]
        while stack:
            n = stack.pop()
            if n not in roots:
                roots[n] = start
                stack.extend(reverse[n])
    parents = {k: set() for k in roots.values()}
    for n in nodes:
        parents[roots[n]].update(roots[p] for p in reverse[n] if roots[p] != roots[n])
    lengths = {}
    for n in TopologicalSorter(parents).static_order():
        lengths[n] = max((lengths[p] + 1 for p in parents[n]), default=0)
    cycles = [n for n in Counter(roots.values()).values() if n > 1]
    return dict(depth=max(lengths.values(), default=None), cyclic_components=len(cycles), cycle_nodes=sum(cycles))


def cross(keys, nodes):
    counts = Counter()
    disjoint = known = 0
    for h, _, t in keys:
        left, right = nodes[h], nodes[t]
        a, b = left["primary_chapter"], right["primary_chapter"]
        counts["unknown" if not (a and b) else "same" if a == b else "cross"] += 1
        if left["chapters"] and right["chapters"]:
            known += 1
            disjoint += set(left["chapters"]).isdisjoint(right["chapters"])
    denominator = counts["cross"] + counts["same"]
    return dict(cross=counts["cross"], same=counts["same"], unknown=counts["unknown"],
                denominator=denominator, rate=ratio(counts["cross"], denominator),
                multi=known-denominator, unassigned=len(keys)-known,
                conservative_n=disjoint, conservative_d=known, conservative_rate=ratio(disjoint, known))


def delta(a, b):
    return None if a["rate"] is None or b["rate"] is None else (a["rate"] - b["rate"]) * 100


def stability(src):
    rounds = {i: set() for i in (1, 2, 3)}
    located = set()
    for edge in src.audit["edges"]:
        h, t = (src.mentions[edge[k]]["concept_id"] for k in ("head", "tail"))
        if not h or not t or h == t:
            continue
        key = relation_key(src.ids[h], edge["type"], src.ids[t])
        rounds[src.runs[edge["run_id"]]["replicate_no"]].add(key)
        if src.evidence[edge["evidence_id"]]["valid"]:
            located.add(key)
    votes = Counter(k for keys in rounds.values() for k in keys)
    if {k for k, n in votes.items() if n >= 2} != src.stable or not src.keys <= src.stable:
        raise ValueError("stability does not match source rounds")
    return dict(pairs={f"{i}-{j}": jaccard(rounds[i], rounds[j]) for i, j in combinations(rounds, 2)},
                frequency={str(i): sum(v == i for v in votes.values()) for i in rounds},
                round_counts=[len(v) for v in rounds.values()], raw=len(votes), located=len(located),
                location_rate=ratio(len(located), len(votes)))


def usage(src):
    requests = src.index("Request", "request_id")
    stats = defaultdict(Counter)
    for req in requests.values():
        stats[req["stage"]]["requests"] += 1
        if req.get("revalidation"):
            stats[req["stage"]]["revalidated"] += 1
    for a in src.rows["Attempt"]:
        stage = stats[requests[a["request_id"]]["stage"]]
        stage["attempts"] += 1
        stage["failures"] += int(bool(a["error"]))
        stage.update(a["usage"])
        if a["finished_at"]:
            elapsed = datetime.fromisoformat(a["finished_at"]) - datetime.fromisoformat(a["started_at"])
            stage["attempt_ms"] += round(elapsed.total_seconds() * 1000)
    for row in stats.values():
        row["retries"] = row["attempts"] - row["requests"]
    return {k: dict(v) for k, v in stats.items()}


def quality(src):
    requests = src.rows["Request"]
    attempts = src.index("Attempt", "attempt_id")
    receipts = {r["accepted_attempt_id"] for r in requests if r["accepted_attempt_id"] in attempts
                and not attempts[r["accepted_attempt_id"]]["cache_hit"]}
    ledger = src.audit.get("accounting")
    accounting = dict(attempts=len(attempts), actual_cny=None, uncertain_cny=None)
    if ledger is not None:
        if set(ledger) != set(attempts):
            raise ValueError("accounting mismatch")
        for state in ("actual", "uncertain"):
            accounting[state + "_cny"] = str(sum((Decimal(v["amount_cny"]) for v in ledger.values()
                                                  if v["state"] == state), Decimal(0)))
    return dict(planned_chunks=len(src.chunks), completed_chunks=len(src.chunks),
                independent_receipts_rate=ratio(len(receipts), len(requests)),
                semantic_pass=len(src.keys), scope_only=sum(not e["valid"] and
                    e["locator_method"] in ("page_scope", "seg_scope") for e in src.evidence.values()),
                accounting=accounting)


def describe(src, nodes):
    vertices = {src.ids[c] for c in src.nodes}
    src.knowledge = {src.ids[c] for c, r in src.nodes.items() if r["role"] == "explained"}
    refs = vertices - src.knowledge
    n, m = len(vertices), len(src.keys)
    directed = sum(k != "contrasts" for _, k, _ in src.keys)
    types = Counter(k for _, k, _ in src.keys)
    stages = src.audit["stage_counts"]
    decisions = [d for d in src.decisions.values() if d["stage"] == "relation"]
    counts = dict(K=len(src.knowledge), R=len(refs), V=n, E=m,
                  with_reference=sum(a in refs or b in refs for a, _, b in src.keys))
    return dict(counts=counts, quality=quality(src),
                types={k: dict(count=types[k], share=ratio(types[k], m)) for k in KINDS},
                edges_per_node=ratio(m, n), total_degree_mean=ratio(2*m, n),
                directed_in_mean=ratio(directed, n), directed_out_mean=ratio(directed, n),
                containment=structure(vertices, src.keys), cross=cross(src.keys, nodes),
                stability=stability(src), stages=stages,
                exclusions={b: stages[a]-stages[b] for a, b in zip(
                    ("raw", "stable", "located", "verified"), ("stable", "located", "verified", "final"))},
                usage=usage(src), chunks=len(src.chunks), characters=sum(len(c["text"]) for c in src.chunks.values()),
                judgments=dict(completed=len(decisions), conflicts=sum(d["verdict"] == "conflict" for d in decisions),
                    support_rate=ratio(sum(d["verdict"] == "support" for d in decisions), len(decisions))))


def compare(stats, ppt, sub, nodes):
    candidates, shared = sub.keys - ppt.keys, sub.keys & ppt.keys
    a, b = cross(candidates, nodes), cross(shared, nodes)
    stats.update(candidate_cross=a, shared_cross=b, candidate_types={},
                 knowledge_intersection=len(ppt.knowledge & sub.knowledge),
                 knowledge_union=len(ppt.knowledge | sub.knowledge), shared=len(shared),
                 union=len(ppt.keys | sub.keys), ppt_only=len(ppt.keys - sub.keys),
                 subtitle_only=len(candidates), stable_shared=len(sub.stable & ppt.stable))
    for kind in KINDS:
        subset = {k for k in candidates if k[1] == kind}
        common = cross({k for k in shared if k[1] == kind}, nodes)
        split = cross(subset, nodes)
        total = sum(k[1] == kind for k in sub.keys)
        row = dict(count=len(subset), composition=ratio(len(subset), len(candidates)),
                   within_type=ratio(len(subset), total), subtitle_count=total,
                   cross_delta_pp=delta(split, common), shared=common, candidate=split)
        for col in ("cross", "same", "unknown"):
            row[col] = dict(count=split[col], share=ratio(split[col], len(candidates)))
        stats["candidate_types"][kind] = row
    return dict(knowledge_jaccard=jaccard(ppt.knowledge, sub.knowledge),
                edge_jaccard=jaccard(ppt.keys, sub.keys), subtitle_only_rate=ratio(len(candidates), len(sub.keys)),
                stable_jaccard=jaccard(ppt.stable, sub.stable), cross_delta_pp=delta(a, b))
