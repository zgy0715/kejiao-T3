"""Reconstruct extraction rounds separately from semantic decisions."""

from collections import Counter, defaultdict
from pathlib import Path

from ..graph.snapshot import supported
from ..llm.cli import read
from ..portal.cards import materialize
from ..research.export import verify
from ..research.fusion import Input
from .reading import recommend_reading
from .segments import inspect_excerpt


def _excerpts(src, items, accepted):
    by_quote = defaultdict(set)
    for item in items:
        by_quote[item["evidence_id"]].add(src.runs[item["run_id"]]["replicate_no"])
    for eid, rounds in sorted(by_quote.items()):
        evidence = src.evidence[eid]
        chunk = src.chunks[evidence["chunk_id"]]
        diagnosis = inspect_excerpt(chunk, evidence)
        if diagnosis["candidate"] is not None:
            diagnosis["candidate"]["status"] = "pending_review"
        yield dict(evidence_id=eid, chunk_id=chunk["chunk_id"], asset_id=evidence["asset_id"],
                   chapter_ids=chunk["chapter_ids"], rounds=sorted(rounds), consensus=eid in accepted,
                   original_spans=evidence["original_spans"], quote=evidence["quote"],
                   **diagnosis)


def _concepts(src, report):
    mentions = src.index("Mention", "mention_id")
    decisions = {d["target_id"]: d for d in src.decisions.values() if d["stage"] == "explanation"}
    groups = defaultdict(list)
    for item in src.audit["items"]:
        local = mentions[item["mention_id"]]["concept_id"]
        if local:
            groups[local].append(item)

    for local, items in sorted(groups.items()):
        cid = report["redirects"].get(local, local)
        node = src.nodes.get(local)
        role = node["role"] if node else "excluded"
        decision = decisions.get(local)
        accepted = supported(decision) if decision else set()
        explained = [o for o in items if o["role"] == "explained"]
        rounds = {o["run_id"] for o in explained}
        matched = {o["run_id"] for o in explained if o["evidence_id"] in accepted}
        gaps = []
        if not explained:
            gaps.append("reference_only" if role == "reference" else "no_explanation")
        elif len(rounds) < 2:
            gaps.append("unstable_extraction")
        elif not decision:
            gaps.append("missing_decision")
        elif decision["verdict"] != "support":
            gaps.append(decision["verdict"])
        elif not accepted:
            gaps.append("no_consensus_quote")
        elif len(matched) < 2:
            gaps.append("insufficient_explanation_runs")
        yield dict(source=src.kind, concept_id=cid,
                   local_concept_id=local, source_snapshot_id=src.snap["snapshot_id"],
                   names=sorted({o["clean_name"] for o in items}), role=role,
                   extraction_rounds=sorted(src.runs[r]["replicate_no"] for r in rounds),
                   consensus_rounds=sorted(src.runs[r]["replicate_no"] for r in matched),
                   decision_id=decision["decision_id"] if decision else None,
                   vote_requests=decision["request_ids"] if decision else [],
                   votes=[v["verdict"] for v in decision["votes"]] if decision else [],
                   gaps=gaps, excerpts=list(_excerpts(src, explained, accepted)))


def _cards(sources, report):
    # Use the release builder, never promote a proposed excerpt into a block.
    existing = materialize(report, sources)
    blocks = existing["blocks"]
    by_snapshot = {s.snap["snapshot_id"]: s for s in sources}
    for node in report["nodes"]:
        cid = node["id"]
        card = existing["cards"].get(cid)
        if not card:
            continue
        reading = recommend_reading(card, blocks)
        for suggestion in reading:
            block = blocks[suggestion["block_id"]]
            src = by_snapshot[block["source_snapshot_id"]]
            eid, = block["evidence_ids"]
            evidence = src.evidence[eid]
            suggestion.update(source=src.kind, text=block["text"], evidence_id=eid,
                              original_spans=evidence["original_spans"], asset_id=evidence["asset_id"])
        yield dict(concept_id=cid, names=node["names"], original_summary=card["summary_block_id"],
                   reading=reading)


def _summary(concepts):
    excerpts = [q for row in concepts for q in row["excerpts"]]
    return dict(reviewed_groups=len(concepts),
                explanation_groups=sum(bool(r["extraction_rounds"]) for r in concepts),
                published_explanations=sum(r["role"] == "explained" for r in concepts),
                candidate_excerpts=sum(q["candidate"] is not None for q in excerpts),
                excerpt_issues=dict(sorted(Counter(i for q in excerpts for i in q["issues"]).items())),
                group_gaps=dict(sorted(Counter(g for row in concepts for g in row["gaps"]).items())))


def audit_teaching(directory):
    """Read and verify a package without opening a model account or creating a release."""
    directory = Path(directory)
    report = verify(directory)
    sources = [Input(read(p)) for p in (directory / "ppt.json", directory / "sub.json") if p.is_file()]
    if [src.snap["snapshot_id"] for src in sources] != report["snapshot"]["input_snapshot_ids"]:
        raise ValueError("research package changed during audit")
    concepts = [row for src in sources for row in _concepts(src, report)]
    cards = list(_cards(sources, report))
    summary = _summary(concepts)
    summary.update(cards=len(cards), blocks=sum(len(c["reading"]) for c in cards))
    return dict(policy="teaching-audit-1", purpose=report["purpose"],
                course_id=report["snapshot"]["course_id"], coverage=report["coverage"],
                snapshot_id=report["snapshot"]["snapshot_id"], summary=summary,
                sources={src.kind: dict(_summary([r for r in concepts if r["source"] == src.kind]),
                                        snapshot_id=src.snap["snapshot_id"])
                         for src in sources}, concepts=concepts, cards=cards)
