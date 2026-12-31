"""Keep accepted evidence separate from diagnostic candidates."""

from collections import Counter, defaultdict

from ..contracts import stable_id, validate_bundle
from ..llm.plan import digest
from .extraction import STRUCTURED_VERSIONS
from .judgments import POLICY, STRUCTURED_POLICY
from .source import by_run


def supported(decision):
    if decision["verdict"] != "support":
        return set()
    counts = Counter(e for v in decision["votes"] if v["verdict"] == "support" for e in v["evidence_ids"])
    return {eid for eid, n in counts.items() if n >= 2}


def content_digest(graph):
    records = graph["records"]
    metadata = {k: v for k, v in records[-1].items() if k not in {"snapshot_id", "content_hash"}}
    return digest(dict(graph, records=[*records[:-1], metadata]))


def finalize(src, decisions, plan):
    audit = src.audit
    passed = defaultdict(list)
    qualified_runs = defaultdict(set)
    explained = {}
    for d in decisions:
        target = d["target_id"]
        refs = supported(d)
        if not refs:
            reason = d["verdict"] if d["verdict"] != "support" else "no_consensus_quote"
            audit["excluded"].append(dict(target=target, reason=reason))
            if src.prompt_version in STRUCTURED_VERSIONS and d["stage"] == "relation":
                audit["condition_stability"][target]["state"] = reason
        elif d["stage"] == "relation":
            key, condition, rows = src.groups[target]
            if src.prompt_version in STRUCTURED_VERSIONS:
                matched = by_run([r for r in rows if r["evidence_id"] in refs])
                check = audit["condition_stability"][target]
                check["consensus_runs"] = matched
                if len(matched) < 2:
                    check["state"] = "insufficient_condition_runs"
                    audit["excluded"].append(dict(target=target, reason="insufficient_condition_runs"))
                    continue
                check["state"] = "confirmed"
                qualified_runs[key].update(matched)
            passed[key].append((condition, refs, d["decision_id"]))
        else:
            runs = by_run([r for r in src.explanations[target] if r["evidence_id"] in refs])
            if len(runs) >= 2:
                explained[target] = (runs, refs, d["decision_id"])
            else:
                audit["excluded"].append(dict(target=target, reason="insufficient_explanation_runs"))

    def chapters(refs):
        return sorted({c for ref in refs for c in src.chunks[src.evidence[ref]["chunk_id"]]["chapter_ids"]})

    def identity(kind, key):
        return stable_id(kind, src.course, [src.source, key])

    endpoints = defaultdict(list)
    for key, groups in sorted(passed.items()):
        head, kind, tail = key
        refs = sorted({e for _, ids, _ in groups for e in ids})
        relation = src.record("Relation", relation_id=identity("relation", key),
            head_id=head, tail_id=tail, type=kind, source_kind=src.source,
            conditions=list(dict.fromkeys(c for c, _, _ in groups if c)), occurrence_chapters=chapters(refs),
            evidence_ids=refs, decision_ids=[d for _, _, d in groups],
            present_in_runs=sorted(qualified_runs[key]) if src.prompt_version in STRUCTURED_VERSIONS else by_run(src.relations[key]))
        src.records.append(relation)
        for cid in (head, tail):
            endpoints[cid].append(relation)
    audit["stages"].update(verified=sorted(passed), final=sorted(passed))
    audit["stage_counts"] = {k: len(v) for k, v in audit["stages"].items()}
    nodes = set(explained) | set(endpoints)
    for cid in sorted(nodes):
        mentions = [m for m in src.items.values() if m["concept_id"] == cid]
        names = src.names[cid]
        runs, refs, decision = explained.get(cid, ([], set(), None))
        assign = chapters(refs)
        src.records.append(src.record("Concept", concept_id=cid, canonical_name=names[0],
            aliases=names[1:], mentions=[m["mention_id"] for m in mentions],
            chapter_assignments=assign, present_in_runs=by_run(mentions)))
        if not decision:
            refs = {e for edge in endpoints[cid] for e in edge["evidence_ids"]}
        endpoint_runs = (sorted({run for edge in endpoints[cid] for run in edge["present_in_runs"]})
                         if src.prompt_version in STRUCTURED_VERSIONS else by_run(src.endpoints[cid]))
        src.records.append(src.record("SourceConcept", concept_id=cid,
            source_concept_id=identity("source_concept", cid), source_kind=src.source,
            role="explained" if decision else "reference", explained_runs=runs,
            endpoint_runs=endpoint_runs, evidence_ids=sorted(refs),
            decision_ids=[decision] if decision else sorted({d for r in endpoints[cid] for d in r["decision_ids"]}),
            naming_basis=src.mapping["mapping_version"],
            mention_chapters=sorted({c for m in mentions for c in src.chunks[m["chunk_id"]]["chapter_ids"]})))
    counts = dict(K=len(explained), R=len(nodes - explained.keys()), V=len(nodes), E=len(passed),
                  with_reference=sum(h not in explained or t not in explained for h, _, t in passed))
    purpose = plan.metadata.get("purpose", "trial")
    if purpose != "trial":
        audit["frozen_plan"] = plan.metadata
    graph = dict(purpose=purpose, counts=counts, records=src.records, audit=audit)
    fields = {k: plan.metadata[k] for k in ("scope_id", "dataset_version", "config_hash", "prompt_hash", "model")}
    snapshot = src.record("Snapshot", **fields, source_kind=src.source,
        snapshot_type="source", stage="final", status="complete", layout_version=None,
        chapter_ids=sorted({ch for c in src.chunks.values() for ch in c["chapter_ids"]}),
        mapping_version=src.mapping["mapping_version"],
        policy_version=STRUCTURED_POLICY if src.prompt_version in STRUCTURED_VERSIONS else POLICY,
        parent_snapshot_id=None, input_snapshot_ids=[], run_ids=[r["run_id"] for r in src.runs],
        created_at=max(r["finished_at"] for r in src.records if r["record_type"] == "Attempt"))
    src.records.append(snapshot)
    content_hash = content_digest(graph)
    snapshot.update(snapshot_id=identity("snapshot", content_hash), content_hash=content_hash)
    validate_bundle(src.records)
    return graph
