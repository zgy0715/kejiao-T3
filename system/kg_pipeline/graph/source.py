"""Materialize local mentions, freeze identities, then group by run and canonical key."""

from collections import defaultdict

from ..contracts import stable_id, relation_key
from ..llm.plan import digest
from ..preparation.segments import trace
from .extraction import Extraction, locate
from .names import candidates, freeze, normalize


def by_run(rows):
    return sorted({row["run_id"] for row in rows})


class Source:
    def __init__(self, source, bundle, plan, offsets, responses, credentials):
        self.source = source
        self.course = plan.metadata["course_id"]
        self.chunks = {r["chunk_id"]: r for r in bundle
                       if r["record_type"] == "Chunk" and r["source_kind"] == source}
        self.records = [r for r in bundle if r["record_type"] == "Scope"
                        or r.get("asset_kind") == source] + list(self.chunks.values())
        self.runs = [r for r in credentials if r["record_type"] == "Run" and r["source_kind"] == source]
        runs = {r["run_id"] for r in self.runs}
        requests = {r["request_id"] for r in credentials if r.get("run_id") in runs
                    and r["record_type"] == "Request"}
        self.records.extend(self.runs)
        self.records.extend(r for r in credentials if r.get("request_id") in requests)
        self.evidence = {}
        self.positions = {}
        self.mentions = []
        self.items = {}
        self.edges = []
        self.audit = dict(items=[], edges=self.edges, excluded=[], stages={}, judgments={}, naming={})
        if source == "sub":
            selected = set(next(r["segment_ids"] for r in bundle if r["record_type"] == "Scope"))
            lectures = {}
            for row in bundle:
                if row["record_type"] != "LectureMap":
                    continue
                for segment in row["segments"]:
                    if segment["segment_id"] in selected:
                        aid = segment["asset_id"]
                        if lectures.setdefault(aid, row["lecture_id"]) != row["lecture_id"]:
                            raise ValueError("ambiguous subtitle lecture")
            self.audit["subtitle_lectures"] = lectures
        for task in plan.tasks:
            if task.source == source:
                payload = responses[task.request_id]
                task.validate(payload)
                self.collect(task, offsets[task.chunk_id], Extraction.model_validate(payload))
        self.records.extend(self.evidence.values())
        self.records.extend(self.items.values())

    def record(self, kind, **fields):
        return dict(record_type=kind, schema_version="1.0", course_id=self.course, **fields)

    def collect(self, task, offsets, result):
        chunk = self.chunks[task.chunk_id]

        def citation(row):
            proof = locate(chunk, offsets, row)
            location = digest([proof["asset_id"], proof["original_spans"]])
            first = self.positions.setdefault(location, proof)
            if first["quote"] != proof["quote"]:
                raise ValueError("inconsistent original text in overlapping chunks")
            return self.evidence.setdefault(first["evidence_id"], first)

        local = []
        for i, item in enumerate(result.items):
            proof = citation(item)
            start = item.start if item.start is not None else chunk["text"].index(item.quote)
            start += item.quote.index(item.name)
            name_span = trace(chunk, offsets, start, start + len(item.name))
            mid = stable_id("mention", self.course, [task.request_id, i, item.name])
            self.items[mid] = self.record("Mention", mention_id=mid, run_id=task.run_id,
                chunk_id=task.chunk_id, raw_name=name_span["quote"], context=proof["quote"],
                spans=name_span["original_spans"], concept_id=None)
            self.mentions.append((mid, item.name, proof["evidence_id"]))
            self.audit["items"].append(dict(mention_id=mid, role=item.role, implicit=item.implicit, run_id=task.run_id,
                clean_name=item.name, evidence_id=proof["evidence_id"], details=[
                    dict(kind=d.kind, evidence_id=citation(d)["evidence_id"]) for d in item.details]))
            local.append(mid)
        for edge in result.relations:
            self.edges.append(dict(head=local[edge.head], tail=local[edge.tail], type=edge.type,
                basis=edge.basis, condition=edge.condition.strip(), run_id=task.run_id,
                evidence_id=citation(edge)["evidence_id"]))

    def review(self, target, refs):
        return dict(target=target, evidence={key: self.evidence[key]["quote"] for key in sorted(set(refs))})

    def synonyms(self, lexicon):
        resolved = []
        for (mid, name, eid), row in zip(self.mentions, self.audit["items"], strict=True):
            if row["implicit"]:
                quote = self.evidence[eid]["quote"]
                matches = [term for term, rule in lexicon.features.items()
                           if len(set(rule.required)) >= 2 and all(part in quote for part in rule.required)]
                if len(matches) != 1:
                    self.audit["excluded"].append(dict(mention_id=mid, reason="unresolved_implicit"))
                    continue
                name = matches[0]
                self.audit["naming"][mid] = dict(term=name, **lexicon.features[name].model_dump())
            resolved.append((mid, name, eid))
        self.mentions = resolved
        self.pairs, self.scores = candidates(self.mentions, lexicon)
        proofs = {mid: eid for mid, _, eid in self.mentions}
        names = {mid: name for mid, name, _ in self.mentions}
        return {key: self.review(dict(pair=[dict(name=names[mid], evidence_id=proofs[mid])
                                             for mid in key.split("|")]),
                                 [proofs[mid] for mid in key.split("|")]) for key in self.pairs}

    def resolve(self, decisions, lexicon):
        verdicts = {d["target_id"]: d["verdict"] for d in decisions}
        ids, conflicts = freeze(self.course, self.mentions, self.pairs, verdicts, lexicon.aliases)
        self.audit.update(conflicts=conflicts, normalized_ids=ids)
        redirects = {}
        names = defaultdict(set)
        for mid, raw, _ in self.mentions:
            name = normalize(raw)
            cid = ids[name]
            self.items[mid]["concept_id"] = cid
            names[cid].add(raw)
            old = stable_id("concept", self.course, ["term-v1", name])
            if old != cid:
                redirects[old] = cid
        preferred = {normalize(n) for n in lexicon.aliases}
        self.names = {cid: sorted(values, key=lambda x: (normalize(x) not in preferred, normalize(x), x))
                      for cid, values in names.items()}
        self.mapping = self.record("Mapping", candidate_scores=self.scores, redirects=redirects,
            decisions=[d["decision_id"] for d in decisions], encoder_revision=lexicon.revision)
        return digest([self.mapping, ids, verdicts])

    def group(self, version):
        self.mapping["mapping_version"] = version
        self.records.append(self.mapping)
        self.explanations = defaultdict(list)
        self.endpoints = defaultdict(list)
        self.relations = defaultdict(list)
        for item in self.audit["items"]:
            cid = self.items[item["mention_id"]]["concept_id"]
            if cid and item["role"] == "explained":
                self.explanations[cid].append(item)
        for edge in self.edges:
            head, tail = (self.items[edge[k]]["concept_id"] for k in ("head", "tail"))
            if not head or not tail:
                self.audit["excluded"].append(dict(reason="unresolved_endpoint", edge=edge))
                continue
            if head == tail:
                self.audit["excluded"].append(dict(reason="self_loop", edge=edge))
                continue
            key = relation_key(head, edge["type"], tail)
            self.relations[key].append(edge)
            self.endpoints[head].append(edge)
            self.endpoints[tail].append(edge)
        self.audit["votes"] = {cid: dict(explained=by_run(self.explanations[cid]),
                                         endpoint=by_run(self.endpoints[cid])) for cid in self.names}
        self.audit["stages"]["raw"] = sorted(self.relations)
        self.groups = {}
        stable = []
        for key, edges in sorted(self.relations.items()):
            if len(by_run(edges)) < 2:
                self.audit["excluded"].append(dict(key=key, reason="unstable"))
                continue
            stable.append(key)
            for condition in sorted({e["condition"] for e in edges}):
                target = stable_id("group", self.course, [self.source, key, condition])
                self.groups[target] = (key, condition, [e for e in edges if e["condition"] == condition])
        # Invalid locations never pass the extraction checkpoint.
        self.audit["stages"].update(stable=stable, located=stable)
        explanations = {}
        for cid, rows in self.explanations.items():
            if len(by_run(rows)) >= 2:
                naming = [self.audit["naming"][r["mention_id"]] for r in rows if r["implicit"]]
                explanations[cid] = self.review(dict(names=self.names[cid], naming=naming),
                                                [r["evidence_id"] for r in rows])
        relations = {target: self.review(dict(head=self.names[h], type=kind, tail=self.names[t],
                                              condition=condition), [r["evidence_id"] for r in rows])
                     for target, ((h, kind, t), condition, rows) in self.groups.items()}
        return {"explanation": explanations, "relation": relations}
