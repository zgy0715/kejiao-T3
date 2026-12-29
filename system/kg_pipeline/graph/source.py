"""Materialize local mentions, freeze identities, then group by run and canonical key."""

from collections import defaultdict
import re

from ..contracts import stable_id, relation_key
from ..llm.plan import digest
from ..preparation.segments import trace
from .extraction import (COMPACT_VERSIONS, COMPLETION_VERSIONS, COURSE_MAPPING_VERSIONS, INDEPENDENT_VERSIONS,
                         STRUCTURED_VERSIONS, FORMAL_VERSIONS, HINT_VERSIONS, ROLE_VERSIONS, PAIR_VERSION, Citation, locate)
from .names import candidates, freeze, normalize


def by_run(rows):
    return sorted({row["run_id"] for row in rows})


def direction_correction(head, tail, kind, quote, *, explicit_equation=False):
    """Correct an explicitly reversed textual definition or application before voting."""
    left, right = (re.escape(re.split(r"[（(]", name, maxsplit=1)[0].strip()) for name in (head, tail))
    if not left or not right or left == right:
        return None
    ending = r"(?=[，。；、：\s（(]|$)"
    if kind == "contains":
        def subclass(child, parent):
            suffix = r"(?:\s*[（(][^）)\n]{1,100}[）)])?"
            direct = rf"{child}{suffix}\s*(?:一定|也)?(?:是|属于)\s*(?:一种|一类|特殊的)?{parent}{ending}"
            definition = rf"{child}{suffix}\s*[：:\n]\s*[^。；\n]{{0,100}}的{parent}{ending}"
            named = rf"(?:的|[，、：\s]){parent}{ending}[^；]{{0,170}}?称为\s*{child}{ending}"
            equation = rf"的\s*{parent}\s*(?:均|就|即|也)?(?:是|叫做|称为)\s*{child}{ending}"
            patterns = (direct, definition, named, equation) if explicit_equation else (direct, definition, named)
            return any(re.search(pattern, quote, flags=re.I) for pattern in patterns)
        if subclass(left, right) and not subclass(right, left):
            return "explicit_class_definition"
    if kind == "applied_in":
        def basis(method, tool):
            return re.search(rf"{method}[^。；\n]{{0,32}}基于[^。；\n]{{0,30}}{tool}{ending}", quote, flags=re.I)
        if basis(left, right) and not basis(right, left):
            return "explicit_application_basis"
    return None


class Source:
    def __init__(self, source, bundle, plan, offsets, responses, credentials, *, structured=None):
        self.source = source
        self.course = plan.metadata["course_id"]
        self.prompt_version = plan.config.prompt_version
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
        if self.prompt_version in COMPLETION_VERSIONS:
            self.audit["extraction_receipts"] = {}
        self.structured_entries = {}
        if self.prompt_version in STRUCTURED_VERSIONS:
            self.structured_entries = {cid: structured["chunks"][cid] for cid in self.chunks}
            self.audit["structured_input"] = dict(policy=structured["policy"], chunks=self.structured_entries,
                sources=structured["sources"], manifest_hash=structured["manifest_hash"], plan_metadata=plan.metadata)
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
                self.collect(task, offsets[task.chunk_id], task.validate(payload))
        self.records.extend(self.evidence.values())
        self.records.extend(self.items.values())

    def record(self, kind, **fields):
        return dict(record_type=kind, schema_version="1.0", course_id=self.course, **fields)

    def collect(self, task, offsets, result):
        chunk = self.chunks[task.chunk_id]
        item_start, edge_start = len(self.audit["items"]), len(self.edges)
        if self.prompt_version == "graph-5" or self.prompt_version in STRUCTURED_VERSIONS:
            self.audit.setdefault("candidate_rejections", []).extend(
                dict(r, request_id=task.request_id, chunk_id=task.chunk_id, round=task.number)
                for r in result.candidate_rejections)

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
            name_anchor = item.name_literal if self.prompt_version in INDEPENDENT_VERSIONS else item
            start = name_anchor.start if name_anchor.start is not None else chunk["text"].index(name_anchor.quote)
            start += name_anchor.quote.index(item.name)
            name_span = trace(chunk, offsets, start, start + len(item.name))
            mid = stable_id("mention", self.course, [task.request_id, i, item.name])
            self.items[mid] = self.record("Mention", mention_id=mid, run_id=task.run_id,
                chunk_id=task.chunk_id, raw_name=name_span["quote"], context=proof["quote"],
                spans=name_span["original_spans"], concept_id=None)
            self.mentions.append((mid, item.name, proof["evidence_id"]))
            self.audit["items"].append(dict(mention_id=mid, role=item.role, implicit=item.implicit, run_id=task.run_id,
                clean_name=item.name, evidence_id=proof["evidence_id"], details=[
                    dict(kind=d.kind, evidence_id=citation(d)["evidence_id"]) for d in item.details]))
            if self.prompt_version in STRUCTURED_VERSIONS:
                details = []
                for detail in item.typed_details:
                    literal = detail["literal"]
                    details.append(dict(kind=detail["kind"], status="pending_review",
                        evidence_id=citation(Citation.model_validate(literal))["evidence_id"] if literal else None,
                        object_refs=detail["object_refs"], selected_units=detail["selected_units"]))
                self.audit["items"][-1].update(chunk_id=task.chunk_id, original_role=item.original_role,
                    diagnostics=item.diagnostics, object_refs=item.object_refs, selected_units=item.selected_units,
                    typed_details=details, missing=item.missing)
            if self.prompt_version in INDEPENDENT_VERSIONS:
                self.audit["items"][-1].update(local_id=item.local_id,
                    name_evidence_id=citation(item.name_literal)["evidence_id"],
                    name_selected_units=item.name_selected_units,
                    primary_selected_units=item.primary_selected_units, primary_error=item.primary_error,
                    primary_evidence_id=proof["evidence_id"] if item.primary_selected_units and not item.primary_error else None)
            if self.prompt_version in COMPLETION_VERSIONS:
                self.audit["items"][-1].update(request_id=task.request_id)
            local.append(mid)
        for edge in result.relations:
            row = dict(head=local[edge.head], tail=local[edge.tail], type=edge.type,
                       basis=edge.basis, condition=edge.condition.strip(), run_id=task.run_id,
                       evidence_id=citation(edge)["evidence_id"])
            if self.prompt_version in STRUCTURED_VERSIONS:
                row.update(chunk_id=task.chunk_id, object_refs=edge.object_refs,
                           selected_units=edge.selected_units)
            if self.prompt_version in INDEPENDENT_VERSIONS:
                row.update(head_ref=edge.head_ref, tail_ref=edge.tail_ref)
            if self.prompt_version in COMPLETION_VERSIONS:
                row.update(request_id=task.request_id, condition_status=edge.condition_status, polarity=edge.polarity)
            if self.prompt_version in COMPACT_VERSIONS:
                row["span_ref"] = edge.span_ref
                if self.prompt_version in FORMAL_VERSIONS:
                    row["raw_condition"] = edge.raw_condition
            if self.prompt_version in COURSE_MAPPING_VERSIONS and edge.type == "contains":
                child = re.escape(result.items[edge.head].name)
                parent = re.escape(result.items[edge.tail].name)
                phrase = rf"{child}\s*是\s*{parent}\s*的\s*(?:特殊情况|特例|子类|一种)"
                reverse = rf"{parent}\s*是\s*{child}\s*的\s*(?:特殊情况|特例|子类|一种)"
                if re.search(phrase, edge.quote) and not re.search(reverse, edge.quote):
                    row["raw_endpoints"] = [row["head"], row["tail"]]
                    row["head"], row["tail"] = row["tail"], row["head"]
                    row["direction_basis"] = "explicit_subclass_phrase"
                    if self.prompt_version in COMPLETION_VERSIONS:
                        row["head_ref"], row["tail_ref"] = row["tail_ref"], row["head_ref"]
            if self.prompt_version in HINT_VERSIONS and "raw_endpoints" not in row:
                correction = direction_correction(result.items[edge.head].name, result.items[edge.tail].name,
                                                  edge.type, edge.quote, explicit_equation=self.prompt_version in ROLE_VERSIONS)
                if correction:
                    row["raw_endpoints"] = [row["head"], row["tail"]]
                    row["head"], row["tail"] = row["tail"], row["head"]
                    row["head_ref"], row["tail_ref"] = row["tail_ref"], row["head_ref"]
                    row["direction_basis"] = correction
            self.edges.append(row)
        if self.prompt_version in COMPLETION_VERSIONS:
            from .completion_reply import coverage
            reviews = [dict(review, evidence_id=citation(Citation.model_validate(review["literal"]))["evidence_id"]
                            if review["literal"] else None,
                            filter_evidence_id=citation(Citation.model_validate(review["filter"]["literal"]))["evidence_id"]
                            if review["filter"] else None) for review in result.object_reviews]
            items, edges = self.audit["items"][item_start:], self.edges[edge_start:]
            self.audit["extraction_receipts"][task.request_id] = dict(lane=task.lane, object_reviews=reviews,
                coverage=coverage(self.structured_entries[task.chunk_id], items, edges, reviews))
            if self.prompt_version == PAIR_VERSION and task.lane == "relations":
                self.audit["extraction_receipts"][task.request_id]["pair_review"] = result.pair_review

    def review(self, target, refs, rows=()):
        result = dict(target=target, evidence={key: self.evidence[key]["quote"] for key in sorted(set(refs))})
        if self.prompt_version in STRUCTURED_VERSIONS:
            from .structured import stable_object_context
            context = stable_object_context(rows, self.structured_entries)
            if context:
                result["structured_evidence"] = context
        return result

    def prepare_names(self, lexicon):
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

    def synonyms(self, lexicon):
        self.prepare_names(lexicon)
        self.pairs, self.scores = candidates(self.mentions, lexicon)
        proofs = {mid: eid for mid, _, eid in self.mentions}
        names = {mid: name for mid, name, _ in self.mentions}
        return {key: self.review(dict(pair=[dict(name=names[mid], evidence_id=proofs[mid])
                                             for mid in key.split("|")]),
                                 [proofs[mid] for mid in key.split("|")]) for key in self.pairs}

    def resolve(self, decisions, lexicon):
        verdicts = {d["target_id"]: d["verdict"] for d in decisions}
        ids, conflicts = freeze(self.course, self.mentions, self.pairs, verdicts, lexicon.aliases)
        self.apply_identities(ids, conflicts, self.scores, decisions, lexicon)
        return digest([self.mapping, ids, verdicts])

    def apply_identities(self, ids, conflicts, scores, decisions, lexicon):
        ids = {name: ids[name] for name in {normalize(raw) for _, raw, _ in self.mentions}}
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
        self.mapping = self.record("Mapping", candidate_scores=scores, redirects=redirects,
            decisions=[d["decision_id"] for d in decisions], encoder_revision=lexicon.revision)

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
        if self.prompt_version in STRUCTURED_VERSIONS:
            self.audit["condition_stability"] = {}
        for key, edges in sorted(self.relations.items()):
            if len(by_run(edges)) < 2:
                self.audit["excluded"].append(dict(key=key, reason="unstable"))
                continue
            stable.append(key)
            for condition in sorted({e["condition"] for e in edges}):
                target = stable_id("group", self.course, [self.source, key, condition])
                rows = [e for e in edges if e["condition"] == condition]
                if self.prompt_version in STRUCTURED_VERSIONS:
                    stable_condition = len(by_run(rows)) >= 2
                    self.audit["condition_stability"][target] = dict(key=list(key), condition=condition,
                        runs=by_run(rows), state="stable" if stable_condition else "unstable")
                    if not stable_condition:
                        audit_row = dict(target=target, key=list(key), condition=condition,
                                         reason="unstable_condition", runs=by_run(rows))
                        self.audit["excluded"].append(audit_row)
                        continue
                self.groups[target] = (key, condition, rows)
        # Invalid locations never pass the extraction checkpoint.
        self.audit["stages"].update(stable=stable, located=stable)
        explanations = {}
        for cid, rows in self.explanations.items():
            if len(by_run(rows)) >= 2:
                naming = [self.audit["naming"][r["mention_id"]] for r in rows if r["implicit"]]
                explanations[cid] = self.review(dict(names=self.names[cid], naming=naming),
                                                [r["evidence_id"] for r in rows], rows)
        relations = {target: self.review(dict(head=self.names[h], type=kind, tail=self.names[t],
                                              condition=condition), [r["evidence_id"] for r in rows], rows)
                     for target, ((h, kind, t), condition, rows) in self.groups.items()}
        return {"explanation": explanations, "relation": relations}
