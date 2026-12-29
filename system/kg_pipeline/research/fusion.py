"""Read verified source snapshots. Never combine extraction votes across sources."""

from collections import Counter, defaultdict

from ..contracts import relation_key, stable_id, validate_bundle
from ..graph.cli import verify_graph
from ..graph.snapshot import supported
from ..llm.plan import digest


class Input:
    def __init__(self, graph):
        self.snap = verify_graph(graph)
        self.kind = self.snap["source_kind"]
        self.audit = graph["audit"]
        self.rows = defaultdict(list)
        for r in graph["records"]:
            self.rows[r["record_type"]].append(r)
            if (r["course_id"] != self.snap["course_id"] or
                    r.get("source_kind", self.kind) != self.kind):
                raise ValueError("mixed source or course")
        self.scope, = self.rows["Scope"]
        self.mapping, = self.rows["Mapping"]
        if (self.scope["purpose"] != graph["purpose"] or self.snap["snapshot_type"] != "source"
                or self.mapping["mapping_version"] != self.snap["mapping_version"]):
            raise ValueError("invalid scope or mapping")
        self.concepts = self.index("Concept", "concept_id")
        self.nodes = self.index("SourceConcept", "concept_id")
        self.decisions = self.index("Decision", "decision_id")
        self.evidence = self.index("Evidence", "evidence_id")
        self.runs = self.index("Run", "run_id")
        self.chunks = self.index("Chunk", "chunk_id")
        planned = {(run, chunk) for run in self.runs for chunk in self.chunks}
        actual = [(r["run_id"], r["object_key"]) for r in self.rows["Request"] if r["run_id"]]
        # Source verification has already matched every lane to its exact request hash.
        from ..graph.extraction import (COMPLETION_SELECTION_POLICY, QUALITY_SELECTION_POLICY,
                                        CONTEXT_SELECTION_POLICY, CONTINUATION_SELECTION_POLICY, FORMAL_SELECTION_POLICY, HINT_SELECTION_POLICY, ROLE_SELECTION_POLICY, PAIR_SELECTION_POLICY)
        policy = self.audit.get("structured_input",{}).get("plan_metadata",{}).get("structured_selection_policy")
        lanes = 2 if policy in {COMPLETION_SELECTION_POLICY,QUALITY_SELECTION_POLICY,
                                CONTEXT_SELECTION_POLICY,CONTINUATION_SELECTION_POLICY,FORMAL_SELECTION_POLICY,HINT_SELECTION_POLICY,ROLE_SELECTION_POLICY,PAIR_SELECTION_POLICY} else 1
        if (not planned or Counter(actual) != Counter({pair:lanes for pair in planned})
                or set(self.runs) != set(self.snap["run_ids"])
                or any(r["status"] != "complete" for r in self.rows["Request"])
                or any(len(d["votes"]) != 3 or not d["verdict"] for d in self.decisions.values())):
            raise ValueError("incomplete source manifest")
        if self.nodes.keys() != self.concepts.keys():
            raise ValueError("source node missing")
        for r in self.rows["Relation"]:
            if (r["head_id"] not in self.nodes or r["tail_id"] not in self.nodes
                    or len(r["present_in_runs"]) < 2):
                raise ValueError("invalid final endpoints or votes")

    def index(self, kind, field):
        result = {r[field]: r for r in self.rows[kind]}
        if len(result) != len(self.rows[kind]):
            raise ValueError("duplicate " + kind)
        return result

    def trace(self, row):
        if "role" in row:
            runs = sorted(set(row["explained_runs"] + row["endpoint_runs"]))
            rid = row["source_concept_id"]
        else:
            runs, rid = row["present_in_runs"], row["relation_id"]
        return dict(source_snapshot_id=self.snap["snapshot_id"], source_record_id=rid,
                    present_in_runs=runs, evidence_ids=row["evidence_ids"])

    def conditions(self, edge):
        groups = []
        for did in edge["decision_ids"]:
            d = self.decisions[did]
            data = self.audit["judgments"]["relation"]["inputs"][d["target_id"]]
            refs = supported(d)
            if (d["stage"] != "relation" or not refs or digest(data) != d["evidence_hash"]
                    or not refs <= set(edge["evidence_ids"])):
                raise ValueError("unverified condition")
            groups.append(dict(condition=data["target"]["condition"], evidence_ids=sorted(refs),
                               decision_id=did))
        if {e for g in groups for e in g["evidence_ids"]} != set(edge["evidence_ids"]):
            raise ValueError("missing group evidence")
        return groups


def identities(inputs):
    redirects = {}
    for src in inputs:
        for old, new in src.mapping["redirects"].items():
            if redirects.setdefault(old, new) != new:
                raise ValueError("incompatible alias redirects")
    resolved = {}
    for start in redirects:
        node, seen = start, set()
        while node in redirects:
            if node in seen:
                raise ValueError("cross-source redirect cycle")
            seen.add(node)
            node = redirects[node]
        resolved[start] = node
    for src in inputs:
        before = set(src.audit["normalized_ids"].values())
        if len({resolved.get(x, x) for x in before}) != len(before):
            raise ValueError("alias collision requires source recount")
    return resolved


def linked(inputs, extra):
    # Each complete file was validated on its own. Shared concept rows have source-local mentions.
    rows = [inputs[0].scope]
    concepts = {}
    for src in inputs:
        concepts.update(src.concepts)
        for kind in ("Asset", "Chunk", "Evidence", "Run", "SourceConcept", "Relation", "Snapshot"):
            rows.extend(src.rows[kind])
    validate_bundle(rows + list(concepts.values()) + extra)


def fuse(inputs):
    first = inputs[0]
    base = first.snap
    course = base["course_id"]
    if len({s.kind for s in inputs}) != len(inputs):
        raise ValueError("duplicate source")
    for src in inputs:
        if src.scope != first.scope or any(src.snap[k] != base[k] for k in
                ("course_id", "scope_id", "mapping_version", "policy_version")):
            raise ValueError("incompatible source scope, mapping or policy")
    unavailable = None
    if len(inputs) != 2:
        unavailable = "missing_source"
    elif set(first.scope["coverage"].values()) != {"complete"}:
        unavailable = "incomplete_coverage"
    elif any(set(s.snap["chapter_ids"]) != set(base["chapter_ids"]) for s in inputs):
        unavailable = "chapter_mismatch"
    elif len({s.audit.get("relation_prompt", "original") for s in inputs}) > 1:
        unavailable = "experiment_mismatch"
    elif any(any(s.snap[k] != base[k] for k in ("dataset_version", "config_hash", "prompt_hash", "model"))
             for s in inputs) or len({(r["experiment_id"], r["group_no"]) for s in inputs
                                      for r in s.runs.values()}) != 1:
        unavailable = "experiment_mismatch"

    redirects = identities(inputs)
    nodes, edges = {}, {}
    for src in inputs:
        src.ids = {x: redirects.get(x, x) for x in src.audit["normalized_ids"].values()}
        src.keys = set()
        for old, row in src.nodes.items():
            cid = src.ids[old]
            concept = src.concepts[old]
            node = nodes.setdefault(cid, dict(id=cid, names=[], sources=[], chapters=[], role="reference"))
            node["names"] = sorted(set(node["names"] + [concept["canonical_name"]] + concept["aliases"]))
            if row["role"] == "explained":
                node["role"] = "explained"
                node["chapters"] = sorted(set(node["chapters"] + concept["chapter_assignments"]))
            node["sources"].append(dict(src.trace(row), source=src.kind, role=row["role"],
                                        explained_runs=row["explained_runs"], endpoint_runs=row["endpoint_runs"]))
        for row in src.rows["Relation"]:
            key = relation_key(src.ids[row["head_id"]], row["type"], src.ids[row["tail_id"]])
            if key in src.keys:
                raise ValueError("duplicate canonical edge")
            src.keys.add(key)
            edge = edges.setdefault(key, dict(id=stable_id("relation", course, ["merged", key]),
                                               key=list(key), sources=[], state=None, conflicts=[]))
            edge["sources"].append(dict(src.trace(row), source=src.kind, groups=src.conditions(row),
                                        chapters=row["occurrence_chapters"]))
    for node in nodes.values():
        chapters = node["chapters"]
        node["primary_chapter"] = chapters[0] if len(chapters) == 1 else None
        node["basis"] = "verified_explanations" if chapters else "no_chapter_evidence"
    types = defaultdict(set)
    for h, kind, t in edges:
        types[frozenset((h, t))].add(kind)
    for (h, kind, t), edge in edges.items():
        sources = edge["sources"]
        if not unavailable:
            edge["state"] = ("shared" if len(sources) == 2 else "ppt_only"
                             if sources[0]["source"] == "ppt" else "subtitle_only_candidate")
        if kind != "contrasts" and (t, kind, h) in edges:
            edge["conflicts"].append("opposite_direction")
        if len(types[frozenset((h, t))]) > 1:
            edge["conflicts"].append("multiple_types")
        edge["conditional"] = any(g["condition"] for s in sources for g in s["groups"])
    objects = [nodes[k] for k in sorted(nodes)] + [edges[k] for k in sorted(edges)]
    provenance = [dict(object_id=obj["id"], sources=[
        {k: row[k] for k in ("source_snapshot_id", "source_record_id", "present_in_runs", "evidence_ids")}
        for row in obj["sources"]]) for obj in objects]
    ids = [s.snap["snapshot_id"] for s in inputs]
    stamp = max(s.snap["created_at"] for s in inputs)
    content = digest([ids, objects, redirects])
    snap = dict(base, source_kind=None, snapshot_type="merged", run_ids=[], created_at=stamp,
                snapshot_id=stable_id("snapshot", course, ["merged", content]), input_snapshot_ids=ids,
                content_hash=content, provenance=provenance, parent_snapshot_id=None, layout_version=None,
                chapter_ids=sorted({c for s in inputs for c in s.snap["chapter_ids"]}))
    linked(inputs, [snap])
    return dict(purpose=first.scope["purpose"], coverage=first.scope["coverage"], snapshot=snap,
                nodes=[nodes[k] for k in sorted(nodes)], edges=[edges[k] for k in sorted(edges)],
                redirects=redirects, unavailable=unavailable, comparison=None)
