"""Freeze layout and verified quotations, never promote a reference to a lesson."""

from collections import Counter
from math import cos, pi, sin

from ..contracts import stable_id
from ..graph.snapshot import supported
from ..research.fusion import linked


def positions(count):
    offset = 0.5 if count <= 2 else pi / 2
    angles = [2 * pi * i / count - offset for i in range(count)]
    return [[round(300 * cos(a), 3), round(240 * sin(a), 3)] for a in angles]


def materialize(report, inputs):
    snap = report["snapshot"]
    by_source = {src.kind: src for src in inputs}
    base = dict(schema_version="1.0", course_id=snap["course_id"])
    cards, nodes, blocks = {}, [], {}
    rankings = {node["id"]: {} for node in report["nodes"]}
    for edge in report["edges"]:
        if not edge["conflicts"]:
            for cid in edge["key"][::2]:
                rankings[cid][edge["id"]] = float(len(edge["sources"]))
    for i, node in enumerate(report["nodes"]):
        cid = node["id"]
        names, refs, mentioned = {}, [], set()
        for trace in node["sources"]:
            src = by_source[trace["source"]]
            row = next(x for x in src.nodes.values() if x["source_concept_id"] == trace["source_record_id"])
            original = row["concept_id"]
            concept = src.concepts[original]
            names[src.kind] = [concept["canonical_name"], *concept["aliases"]]
            mentioned.update(row["mention_chapters"])
            if row["role"] != "explained":
                continue
            for did in row["decision_ids"]:
                decision = src.decisions[did]
                if decision["stage"] != "explanation" or decision["target_id"] != original:
                    raise ValueError("mismatched explanation")
                for eid in sorted(supported(decision).intersection(row["evidence_ids"])):
                    bid = stable_id("block", snap["course_id"], [cid, did, eid])
                    blocks[bid] = dict(
                        base,
                        record_type="FactBlock",
                        block_id=bid,
                        concept_id=cid,
                        source_snapshot_id=src.snap["snapshot_id"],
                        kind="quote",
                        text=src.evidence[eid]["quote"],
                        conditions=[],
                        evidence_ids=[eid],
                        decision_ids=[did],
                        demo_id=None,
                        status="verified",
                    )
                    refs.append(bid)
        if refs:
            cards[cid] = dict(
                base,
                record_type="LearningCard",
                snapshot_id=snap["snapshot_id"],
                concept_id=cid,
                kind="课程概念",
                summary_block_id=refs[0],
                blocks=refs,
                ranking_inputs=rankings[cid],
                missing_fields=["example"],
            )
        angle = 2 * pi * i / len(report["nodes"]) - pi / 2
        nodes.append(
            dict(
                id=cid,
                names=names,
                chapter=node["primary_chapter"],
                mentions=sorted(mentioned),
                roles={s["source"]: s["role"] for s in node["sources"]},
                x=round(300 * cos(angle), 3),
                y=round(240 * sin(angle), 3),
            )
        )
    linked(inputs, [snap, *blocks.values(), *cards.values()])
    degrees = Counter(cid for e in report["edges"] for cid in e["key"][::2])
    slots = {str(n): positions(n) for n in set(range(9)) | set(degrees.values())}
    return dict(nodes=nodes, cards=cards, blocks=blocks, slots=slots, layout_version="ellipse-2")
