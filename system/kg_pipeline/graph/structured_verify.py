"""Recompute source-2 admissibility from the frozen input and recorded selections."""

from collections import defaultdict
from hashlib import sha256
import re

from ..contracts import relation_key, stable_id
from ..llm.engine import ProviderError
from ..llm.plan import DIAGNOSTIC_TRIAL, GUARD, digest
from ..preparation.segments import trace
from .extraction import (COMPLETION_SELECTION_POLICY, INDEPENDENT_SELECTION_POLICY, RELATION_EXTRACTION_PROMPT,
                         CONTEXT_SELECTION_POLICY, CONTEXT_TEACHING_PROMPT, CONTEXT_RELATION_PROMPT,
                         CONTINUATION_SELECTION_POLICY, CONTINUATION_TEACHING_PROMPT,
                         FORMAL_SELECTION_POLICY, FORMAL_TEACHING_PROMPT, FORMAL_RELATION_PROMPT,
                         HINT_SELECTION_POLICY, HINT_TEACHING_PROMPT, HINT_RELATION_PROMPT,
                         ROLE_SELECTION_POLICY, ROLE_TEACHING_PROMPT, ROLE_RELATION_PROMPT,
                         PAIR_SELECTION_POLICY, PAIR_TEACHING_PROMPT, PAIR_RELATION_PROMPT,
                         QUALITY_SELECTION_POLICY, QUALITY_TEACHING_PROMPT, QUALITY_RELATION_PROMPT,
                         TEACHING_PROMPT, Citation, locate)
from .independent_reply import select_name, select_primary
from .quality_reply import contextual_units, span_units, trim_condition
from .snapshot import supported
from .structured import POLICY, stable_object_context, validate_entry
from .structured_reply import NamedStructuredDetail, _selection, inspect_role


def _rounds(rows):
    return sorted({r["run_id"] for r in rows})


def _verify(graph):
    records, audit = graph["records"], graph["audit"]
    snap = records[-1]
    course, source = snap["course_id"], snap["source_kind"]

    def index(kind, key):
        return {r[key]: r for r in records if r["record_type"] == kind}

    chunks = index("Chunk", "chunk_id")
    assets = index("Asset", "asset_id")
    evidence = index("Evidence", "evidence_id")
    mentions = index("Mention", "mention_id")
    runs = index("Run", "run_id")
    receipt = audit["structured_input"]
    metadata, entries = receipt["plan_metadata"], receipt["chunks"]
    selection_policy = metadata.get("structured_selection_policy")
    if metadata.get("protocol") == DIAGNOSTIC_TRIAL:
        scope, = [r for r in records if r["record_type"] == "Scope"]
        fields = {k:v for k,v in scope.items() if k not in {"record_type", "schema_version", "course_id", "scope_id"}}
        declared = {kind: "partial" if kind == source else "unknown" for kind in ("ppt", "sub")}
        if (scope["purpose"] != "trial" or scope["coverage"] != declared or set(receipt["sources"]) != {source}
                or scope["scope_id"] != stable_id("scope", course, [DIAGNOSTIC_TRIAL, fields])
                or metadata["manifest_hash"] != scope["manifest_hash"]
                or metadata["source_inputs"] != {source: digest([chunks[cid] for cid in sorted(chunks)])}):
            raise ValueError("diagnostic trial scope differs")
    if selection_policy not in (None, INDEPENDENT_SELECTION_POLICY, COMPLETION_SELECTION_POLICY,
                                QUALITY_SELECTION_POLICY, CONTEXT_SELECTION_POLICY, CONTINUATION_SELECTION_POLICY, FORMAL_SELECTION_POLICY, HINT_SELECTION_POLICY, ROLE_SELECTION_POLICY, PAIR_SELECTION_POLICY):
        raise ValueError("unknown structured selection policy")
    paired = selection_policy == PAIR_SELECTION_POLICY
    roles = selection_policy in {ROLE_SELECTION_POLICY, PAIR_SELECTION_POLICY}
    hints = selection_policy in {HINT_SELECTION_POLICY, ROLE_SELECTION_POLICY, PAIR_SELECTION_POLICY}
    formal = hints or selection_policy == FORMAL_SELECTION_POLICY
    if formal and audit.get("course_mapping", {}).get("resolution_policy") != "verified-subgroups-2":
        raise ValueError("formal course mapping policy differs")
    extended = selection_policy == CONTINUATION_SELECTION_POLICY or formal
    contextual = selection_policy == CONTEXT_SELECTION_POLICY or extended
    quality = selection_policy == QUALITY_SELECTION_POLICY or contextual
    completion = selection_policy == COMPLETION_SELECTION_POLICY or quality
    independent = selection_policy == INDEPENDENT_SELECTION_POLICY or completion
    if (snap["policy_version"] != "source-2" or receipt["policy"] != POLICY
            or set(entries) != set(chunks) or digest(entries) != receipt["sources"][source]
            or digest([POLICY, receipt["sources"]]) != receipt["manifest_hash"]
            or receipt["manifest_hash"] != metadata["structured_hash"]
            or receipt["sources"] != metadata["structured_sources"]
            or any(snap[k] != metadata[k] for k in ("scope_id", "dataset_version", "prompt_hash", "config_hash", "model"))):
        raise ValueError("structured snapshot input manifest mismatch")
    for cid, chunk in chunks.items():
        validate_entry(entries[cid], chunk, assets[chunk["asset_id"]])
    if ({r["replicate_no"] for r in runs.values()} != {1, 2, 3} or len(runs) != 3
            or any(r["run_id"] != stable_id("run", course, metadata | {
                "source_kind": source, "replicate_no": r["replicate_no"]}) or r["status"] != "complete"
                   for r in runs.values())):
        raise ValueError("structured extraction run identity mismatch")
    requests = [r for r in records if r["record_type"] == "Request" and r["stage"] == "extraction"]
    if (any(r["status"] != "complete" or r["vote_no"] != runs[r["run_id"]]["replicate_no"]
                   or r["request_id"] != stable_id("request", course,
                         [r["run_id"], r["object_key"], "extraction", r["input_hash"]]) for r in requests)):
        raise ValueError("structured extraction receipts incomplete")
    request_map = {r["request_id"]: r for r in requests}
    lanes = {}
    if completion:
        inputs = metadata["extraction_inputs"]
        teaching_prompt = (PAIR_TEACHING_PROMPT if paired else ROLE_TEACHING_PROMPT if roles else HINT_TEACHING_PROMPT if hints else FORMAL_TEACHING_PROMPT if formal else CONTINUATION_TEACHING_PROMPT if extended else CONTEXT_TEACHING_PROMPT if contextual
                           else QUALITY_TEACHING_PROMPT if quality else TEACHING_PROMPT)
        relation_prompt = PAIR_RELATION_PROMPT if paired else ROLE_RELATION_PROMPT if roles else HINT_RELATION_PROMPT if hints else FORMAL_RELATION_PROMPT if formal else CONTEXT_RELATION_PROMPT if contextual else QUALITY_RELATION_PROMPT if quality else RELATION_EXTRACTION_PROMPT
        if (metadata["prompt_hash"] != sha256((GUARD + "\n" + teaching_prompt).encode()).hexdigest()
                or metadata["relation_extraction_prompt_hash"] != sha256((GUARD + "\n" + relation_prompt).encode()).hexdigest()
                or any(set(inputs[c]) != {"teaching", "relations"} or len(set(inputs[c].values())) != 2 for c in chunks)):
            raise ValueError("independent extraction input lanes differ")
        expected = {(run, cid, body_hash) for run in runs for cid in chunks for body_hash in inputs[cid].values()}
        if (len(requests) != len(expected) or {(r["run_id"], r["object_key"], r["input_hash"]) for r in requests} != expected
                or set(audit["extraction_receipts"]) != set(request_map)):
            raise ValueError("independent extraction receipts incomplete")
        lanes = {rid: next(lane for lane, value in inputs[r["object_key"]].items() if value == r["input_hash"])
                 for rid, r in request_map.items()}
    elif (len(requests) != 3 * len(chunks)
            or {(r["run_id"], r["object_key"]) for r in requests} != {(u, c) for u in runs for c in chunks}):
        raise ValueError("structured extraction receipts incomplete")

    def prove(row, literal=True):
        entry = entries[row["chunk_id"]]
        text, objects = _selection(chunks[row["chunk_id"]], entry["offsets"], entry,
                                   row["selected_units"], literal=literal)
        if row["object_refs"] != objects:
            raise ValueError("structured object selection mismatch")
        if text is None:
            if row["evidence_id"] is not None:
                raise ValueError("object-only candidate has a literal proof")
            return None, None
        proof = locate(chunks[row["chunk_id"]], entry["offsets"], Citation.model_validate(text))
        stored = evidence[row["evidence_id"]]
        if any(proof[k] != stored[k] for k in ("quote", "asset_id", "original_spans")):
            raise ValueError("structured literal evidence mismatch")
        return text, proof

    explained, grouped, names_by_cid = defaultdict(list), defaultdict(list), defaultdict(set)
    local_ids, item_rows = set(), {}
    request_items, request_edges = defaultdict(list), defaultdict(list)
    if len(audit["items"]) != len(mentions) or {o["mention_id"] for o in audit["items"]} != set(mentions):
        raise ValueError("structured mention receipts incomplete")
    for row in audit["items"]:
        mention = mentions[row["mention_id"]]
        item_rows[row["mention_id"]] = row
        text, proof = prove(row)
        if (row["run_id"] != mention["run_id"] or row["chunk_id"] != mention["chunk_id"]
                or row["clean_name"] not in text["quote"] or proof["quote"] != mention["context"]):
            raise ValueError("structured mention differs")
        chunk, entry = chunks[row["chunk_id"]], entries[row["chunk_id"]]
        if completion:
            rid = row["request_id"]
            req = request_map[rid]
            if (req["run_id"] != row["run_id"] or req["object_key"] != row["chunk_id"]
                    or row["mention_id"] != stable_id("mention", course,
                        [rid, len(request_items[rid]), row["clean_name"]])):
                raise ValueError("independent mention request identity differs")
            if lanes[rid] == "relations" and (row["original_role"] not in {"reference", "mention"}
                    or row["primary_selected_units"] != [] or row["typed_details"] or row["missing"] or row["implicit"]):
                raise ValueError("relationship request contributed teaching evidence")
            request_items[rid].append(row)
        if independent:
            key = (row["request_id"], row["local_id"]) if completion else (row["chunk_id"], row["run_id"], row["local_id"])
            if key in local_ids or not re.fullmatch(r"M[1-9][0-9]*", row["local_id"]):
                raise ValueError("independent local endpoint identity differs")
            local_ids.add(key)
            if quality and len(row["name_selected_units"]) != 1:
                raise ValueError("compact name selection must use one anchor")
            name_text, _ = prove(dict(chunk_id=row["chunk_id"], selected_units=row["name_selected_units"],
                                      object_refs=[], evidence_id=row["name_evidence_id"]))
            if name_text != select_name(chunk, entry["offsets"], entry, row["clean_name"], row["name_selected_units"]):
                raise ValueError("independent name selection differs")
            expected, objects, units, role, diagnostic, error = select_primary(
                chunk, entry["offsets"], entry, row["clean_name"], name_text, row["name_selected_units"],
                row["primary_selected_units"], row["original_role"])
            primary_id = row["evidence_id"] if row["primary_selected_units"] and not error else None
            if (text != expected or objects != row["object_refs"] or units != row["selected_units"]
                    or error != row["primary_error"] or primary_id != row["primary_evidence_id"]):
                raise ValueError("independent primary selection differs")
        else:
            if "name_evidence_id" in row:
                raise ValueError("independent receipt lacks selection policy")
            name_text = text
            role, diagnostic = inspect_role(chunk, proof, entry, row["original_role"], row["object_refs"])
        start = name_text["start"] + name_text["quote"].index(row["clean_name"])
        own = trace(chunks[row["chunk_id"]], entries[row["chunk_id"]]["offsets"],
                    start, start + len(row["clean_name"]))
        if own["quote"] != mention["raw_name"] or own["original_spans"] != mention["spans"]:
            raise ValueError("structured mention name position differs")
        if role != row["role"] or diagnostic != row["diagnostics"]:
            raise ValueError("structured explanation diagnostic differs")
        for detail in row["typed_details"]:
            selected, _ = prove(dict(detail, chunk_id=row["chunk_id"]), literal=False)
            if independent:
                NamedStructuredDetail.model_validate(dict(kind=detail["kind"], evidence=detail["selected_units"]))
                if detail["status"] != "pending_review":
                    raise ValueError("independent supplementary evidence is not pending")
            elif (detail["status"] != "pending_review" or not set(detail["object_refs"]) <= set(row["object_refs"])
                    or selected and (selected["start"] < text["start"] or
                    selected["start"] + len(selected["quote"]) > text["start"]+len(text["quote"]))):
                raise ValueError("structured detail exceeds parent selection")
        cid = mention["concept_id"]
        if cid:
            names_by_cid[cid].add(audit["naming"].get(row["mention_id"], {}).get("term", row["clean_name"]))
        if cid and role == "explained":
            explained[cid].append(row)

    for row in audit["edges"]:
        text, _ = prove(row)
        head, tail = mentions[row["head"]], mentions[row["tail"]]
        if (any(m["run_id"] != row["run_id"] or m["chunk_id"] != row["chunk_id"] for m in (head, tail))
                or row["condition"] and row["condition"] not in text["quote"]):
            raise ValueError("structured relation selection differs")
        if formal and (not isinstance(row.get("raw_condition"), str)
                       or row["raw_condition"] and row["raw_condition"] not in text["quote"]
                       or trim_condition(row["raw_condition"]) != row["condition"]
                       or bool(row["raw_condition"].strip()) != bool(row["condition"])):
            raise ValueError("formal condition differs from original")
        if independent and (row["head_ref"] != item_rows[row["head"]]["local_id"]
                or row["tail_ref"] != item_rows[row["tail"]]["local_id"] or row["head_ref"] == row["tail_ref"]):
            raise ValueError("independent relation endpoint differs")
        if completion:
            rid = row["request_id"]
            req = request_map[rid]
            if (lanes[rid] != "relations" or req["run_id"] != row["run_id"] or req["object_key"] != row["chunk_id"]
                    or any(item_rows[row[end]]["request_id"] != rid for end in ("head", "tail"))
                    or row["polarity"] != "positive" or row["condition_status"] not in {"explicit", "unspecified"}
                    or bool(row["condition"]) != (row["condition_status"] == "explicit")):
                raise ValueError("independent relationship request or condition differs")
            request_edges[rid].append(row)
        if quality:
            entry = entries[row["chunk_id"]]
            if contextual:
                anchors = [(item_rows[row[end]]["clean_name"], item_rows[row[end]]["name_selected_units"][0])
                           for end in ("head", "tail")]
                selected = contextual_units(chunks[row["chunk_id"]], entry, row["span_ref"], anchors, closed_range=formal)
            else:
                selected = span_units(entry, row["span_ref"])
            if (row["selected_units"] != selected + row["object_refs"]
                    or row["basis"] != text["quote"]
                    or any(item_rows[row[end]]["clean_name"] not in text["quote"] for end in ("head", "tail"))):
                raise ValueError("compact relation span differs from selected original")
        if hints:
            from .source import direction_correction
            raw = row.get("raw_endpoints")
            basis = row.get("direction_basis")
            if basis in {"explicit_class_definition", "explicit_application_basis"}:
                if raw != [row["tail"], row["head"]] or direction_correction(
                        item_rows[raw[0]]["clean_name"], item_rows[raw[1]]["clean_name"], row["type"], text["quote"], explicit_equation=roles) != basis:
                    raise ValueError("formal direction correction differs from original")
            elif not raw and direction_correction(item_rows[row["head"]]["clean_name"],
                                                   item_rows[row["tail"]]["clean_name"], row["type"], text["quote"], explicit_equation=roles):
                raise ValueError("formal explicit direction was not corrected")
        h, t = head["concept_id"], tail["concept_id"]
        if h and t and h != t:
            grouped[relation_key(h, row["type"], t)].append(row)

    if completion:
        from .completion_reply import coverage, object_review
        for rid, req in request_map.items():
            receipt = audit["extraction_receipts"][rid]
            cid, lane = req["object_key"], lanes[rid]
            rows, edges = request_items[rid], request_edges[rid]
            entry, chunk = entries[cid], chunks[cid]
            names = {row["local_id"]: row["clean_name"] for row in rows}
            reviews = receipt["object_reviews"]
            refs = {row["object"] for row in reviews}
            if (receipt["lane"] != lane or len(refs) != len(reviews) or lane != "teaching" and reviews):
                raise ValueError("independent object review receipt differs")
            for stored in reviews:
                review = object_review(chunk, entry["offsets"], entry, stored["raw"], names)
                if review != {k: v for k, v in stored.items() if k not in {"evidence_id", "filter_evidence_id"}}:
                    raise ValueError("independent object review differs from source")
                text = review["literal"]
                if text:
                    _, proof = prove(dict(chunk_id=cid, object_refs=[], selected_units=review["raw"]["evidence"],
                                          evidence_id=stored["evidence_id"]))
                    if proof["quote"] != text["quote"]:
                        raise ValueError("independent object review literal differs")
                elif stored["evidence_id"] is not None:
                    raise ValueError("unanchored object assessment has evidence")
                if review["filter"]:
                    selected, _ = prove(dict(chunk_id=cid, object_refs=[], selected_units=review["raw"]["filter"]["evidence"],
                                             evidence_id=stored["filter_evidence_id"]))
                    if selected != review["filter"]["literal"]:
                        raise ValueError("independent table filter evidence differs")
                elif stored["filter_evidence_id"] is not None:
                    raise ValueError("unanchored table filter evidence")
            if receipt["coverage"] != coverage(entry, rows, edges, reviews):
                raise ValueError("independent object coverage differs")
            if paired and lane == "relations":
                from .pair_reply import check_pair_relations
                review = receipt["pair_review"]
                decoded = check_pair_relations(chunk, entry["offsets"], entry, review["raw"])
                expected_items = [(item.local_id, item.name, item.name_selected_units) for item in decoded.items]
                actual_items = [(row["local_id"], row["clean_name"], row["name_selected_units"]) for row in rows]
                expected_edges = [(edge.head_ref, edge.tail_ref, edge.type, edge.span_ref, edge.raw_condition,
                                   edge.selected_units) for edge in decoded.relations]
                actual_edges = []
                for row in edges:
                    endpoints = row.get("raw_endpoints", [row["head"], row["tail"]])
                    actual_edges.append((item_rows[endpoints[0]]["local_id"], item_rows[endpoints[1]]["local_id"],
                                         row["type"], row["span_ref"], row["raw_condition"], row["selected_units"]))
                if decoded.pair_review != review or expected_items != actual_items or expected_edges != actual_edges:
                    raise ValueError("indexed relationship review differs from original")

    expected_explanations = {cid: rows for cid, rows in explained.items() if len(_rounds(rows)) >= 2}
    condition_receipts, stable_groups = {}, {}
    for key, edges in sorted(grouped.items()):
        if len(_rounds(edges)) < 2:
            continue
        for condition in sorted({e["condition"] for e in edges}):
            target = stable_id("group", course, [source, key, condition])
            rows = [e for e in edges if e["condition"] == condition]
            stable = len(_rounds(rows)) >= 2
            condition_receipts[target] = dict(key=list(key), condition=condition, runs=_rounds(rows),
                                              state="stable" if stable else "unstable")
            if stable:
                stable_groups[target] = rows
    revision = audit.get("relation_revisions")
    if revision is not None:
        from .relation_revision import prepare, qualify

        if revision["version"] != "relation-revision-1":
            raise ValueError("unknown formal relation revision policy")
        candidates, normalization_objects = prepare(course, source, grouped, revision["specs"],
                                                     names_by_cid, evidence, entries)
        if revision["normalization_inputs"] != normalization_objects:
            raise ValueError("revised condition input differs from original candidates")
        normalized = {r["target_id"]: r for r in records if r["record_type"] == "Decision"
                      and r["stage"] == "fact" and r["target_id"] in normalization_objects}
        for target, (key, condition, rows) in qualify(candidates, normalization_objects, normalized).items():
            if target in stable_groups:
                raise ValueError("formal relation revision collides with original target")
            condition_receipts[target] = dict(key=list(key), condition=condition, runs=_rounds(rows), state="stable")
            stable_groups[target] = rows
    decisions = {(d["stage"], d["target_id"]): d for d in records if
                 d["record_type"] == "Decision" and d["stage"] in {"explanation", "relation"}}
    expected = {"explanation": expected_explanations, "relation": stable_groups}
    if set(decisions) != {(stage, target) for stage, groups in expected.items() for target in groups}:
        raise ValueError("structured stable targets differ from judgments")
    accepted_explanations, accepted_relations = {}, defaultdict(list)
    for (stage, target), d in decisions.items():
        rows = expected[stage][target]
        obj = audit["judgments"][stage]["inputs"][target]
        refs = {row["evidence_id"] for row in rows}
        labels = [v["verdict"] for v in d["votes"]]
        verdict = "conflict" if "contradict" in labels else "support" if labels.count("support") >= 2 else "insufficient"
        if (d["policy_version"] != "source-2" or len(labels) != 3
                or set(labels) - {"support", "contradict", "insufficient"} or verdict != d["verdict"]
                or digest(obj) != d["evidence_hash"] or set(d["input_refs"]) != refs
                or obj["evidence"] != {eid: evidence[eid]["quote"] for eid in refs}
                or obj.get("structured_evidence", {}) != stable_object_context(rows, entries)
                or any(not set(v["evidence_ids"]) <= refs or len(set(v["evidence_ids"])) != len(v["evidence_ids"])
                       or v["verdict"] in ("support", "contradict") and not v["evidence_ids"] for v in d["votes"])):
            raise ValueError("structured semantic judgment differs")
        common = supported(d)
        matched = _rounds([row for row in rows if row["evidence_id"] in common])
        if stage == "explanation":
            if set(obj["target"]["names"]) != names_by_cid[target]:
                raise ValueError("structured explanation identity differs")
            if common and len(matched) >= 2:
                accepted_explanations[target] = (common, matched, d["decision_id"])
        else:
            condition_row = condition_receipts[target]
            head, kind, tail = condition_row["key"]
            if (obj["target"]["condition"] != condition_row["condition"] or obj["target"]["type"] != kind
                    or set(obj["target"]["head"]) != names_by_cid[head] or set(obj["target"]["tail"]) != names_by_cid[tail]):
                raise ValueError("structured condition judgment target differs")
            if not common:
                condition_row["state"] = d["verdict"] if d["verdict"] != "support" else "no_consensus_quote"
            else:
                condition_row["consensus_runs"] = matched
                condition_row["state"] = "confirmed" if len(matched) >= 2 else "insufficient_condition_runs"
                if len(matched) >= 2:
                    accepted_relations[tuple(condition_row["key"])].append((condition_row["condition"], common,
                                                                            matched, d["decision_id"]))
    if condition_receipts != audit["condition_stability"]:
        raise ValueError("structured condition round receipts differ")

    final = {relation_key(r["head_id"], r["type"], r["tail_id"]): r for r in records if r["record_type"] == "Relation"}
    if set(final) != set(accepted_relations):
        raise ValueError("structured final relation condition set differs")
    endpoints = defaultdict(list)
    for key, groups in accepted_relations.items():
        relation = final[key]
        if (set(relation["conditions"]) != {g[0] for g in groups if g[0]}
                or set(relation["evidence_ids"]) != {eid for g in groups for eid in g[1]}
                or set(relation["decision_ids"]) != {g[3] for g in groups}
                or set(relation["present_in_runs"]) != {run for g in groups for run in g[2]}):
            raise ValueError("structured final condition supporting rounds differ")
        for cid in key[::2]:
            endpoints[cid].append(relation)
    nodes = index("SourceConcept", "concept_id")
    if set(nodes) != set(endpoints) | set(accepted_explanations):
        raise ValueError("structured final concept set differs")
    for cid, node in nodes.items():
        expected_endpoint = {run for rel in endpoints[cid] for run in rel["present_in_runs"]}
        if set(node["endpoint_runs"]) != expected_endpoint:
            raise ValueError("structured endpoint supporting rounds differ")
        if cid in accepted_explanations:
            refs, matched, decision = accepted_explanations[cid]
            role = "explained"
            expected_decisions = {decision}
        else:
            refs = {eid for rel in endpoints[cid] for eid in rel["evidence_ids"]}
            matched, role = [], "reference"
            expected_decisions = {did for rel in endpoints[cid] for did in rel["decision_ids"]}
        if (node["role"] != role or set(node["explained_runs"]) != set(matched)
                or set(node["evidence_ids"]) != refs or set(node["decision_ids"]) != expected_decisions):
            raise ValueError("structured explanation supporting rounds differ")


def verify_structured_graph(graph):
    try:
        _verify(graph)
    except (ProviderError, KeyError, IndexError, TypeError) as exc:
        raise ValueError("invalid structured source receipt") from exc
