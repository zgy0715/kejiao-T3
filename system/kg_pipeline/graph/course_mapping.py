"""One verified terminology mapping for the course; evidence remains source-local."""

from collections import Counter
from itertools import combinations
from decimal import Decimal

from ..contracts import stable_id, validate_bundle
from ..llm.plan import digest, money
from .judgments import decide, judgments
from .names import candidates, freeze, normalize, positive_components


def members_for(sources, lexicon):
    members = {}
    evidence = {}
    for src in sources:
        src.prepare_names(lexicon)
        for mid, name, eid in src.mentions:
            members[mid] = dict(name=name, evidence_id=eid, source=src.source)
            evidence[eid] = src.evidence[eid]["quote"]
    return members, evidence


def triples(members):
    return [(mid, row["name"], row["evidence_id"]) for mid, row in members.items()]


def version_for(course, receipt):
    return stable_id("mapping", course, ["course-2" if receipt.get("resolution_policy") else "course-1", digest(receipt)])


def build_mapping(sources, lexicon, base, run, root, charges):
    members, evidence = members_for(sources, lexicon)
    from .extraction import FORMAL_VERSIONS, ROLE_VERSIONS
    refined = base.config.prompt_version in FORMAL_VERSIONS
    representatives = None
    if refined:
        representatives = {}
        for mid, row in sorted(members.items(), key=lambda item: (
                -min(320, len(evidence[item[1]["evidence_id"]])), item[1]["source"] != "ppt", item[0])):
            representatives.setdefault(normalize(row["name"]), mid)
    pairs, scores = candidates(triples(members), lexicon, representatives=representatives,
                               composite_names=base.config.prompt_version in ROLE_VERSIONS)
    inputs, records, decisions = {}, [], []

    def evaluate(selected, version):
        if not selected:
            return None
        objects = {}
        for key in selected:
            rows = [members[mid] for mid in key.split("|")]
            pair = [{k: row[k] for k in ("name", "evidence_id")} for row in rows]
            objects[key] = dict(target=dict(pair=pair),
                                evidence={row["evidence_id"]: evidence[row["evidence_id"]] for row in rows})
        inputs.update(objects)
        plan = judgments(base, "course", "synonym", objects, version)
        credentials, _ = run(plan)
        votes = decide(plan, root)
        decisions.extend(votes)
        records.extend(credentials + votes)
        validate_bundle(records)
        return plan.job_id

    lexicon_hash = digest(lexicon.model_dump())
    job = evaluate(pairs, lexicon_hash)
    closure = {}
    closure_job = None
    if refined:
        verdicts = {decision["target_id"]: decision["verdict"] for decision in decisions}
        existing = {tuple(pair) for pair in pairs.values()}
        for component in positive_components(pairs, verdicts):
            # Bound supplementary verification. Large components remain conservative, direct groups.
            if len(component) <= 12:
                for left, right in combinations(sorted(component), 2):
                    if (left, right) not in existing:
                        key = "|".join(sorted((representatives[left], representatives[right])))
                        closure[key] = (left, right)
        closure_job = evaluate(closure, digest([lexicon_hash, "closure-1"]))
        pairs.update(closure)
    receipt = dict(job_id=job, members=members, pairs=pairs, scores=scores, inputs=inputs,
                   alias_heads=sorted(lexicon.aliases), encoder_revision=lexicon.revision,
                   lexicon_hash=lexicon_hash, records=records,
                   accounting={r["attempt_id"]: charges[r["attempt_id"]]
                               for r in records if r["record_type"] == "Attempt"})
    if refined:
        receipt.update(resolution_policy="verified-subgroups-2", closure_pairs=sorted(closure), closure_job_id=closure_job)
    ids, conflicts = resolve_receipt(base.metadata["course_id"], receipt)
    for src in sources:
        src.apply_identities(ids, conflicts, scores, decisions, lexicon)
        src.audit["course_mapping"] = receipt
    return version_for(base.metadata["course_id"], receipt)


def resolve_receipt(course, receipt):
    members, pairs, inputs = (receipt[k] for k in ("members", "pairs", "inputs"))
    records = receipt["records"]
    if records:
        validate_bundle(records)
    decisions = {r["target_id"]:r for r in records if r["record_type"] == "Decision"}
    if pairs.keys() != inputs.keys() or pairs.keys() != decisions.keys():
        raise ValueError("incomplete course mapping decisions")
    if {m["source"] for m in members.values()} - {"ppt", "sub"}:
        raise ValueError("invalid mapping source")
    if set(receipt["accounting"]) != {r["attempt_id"] for r in records if r["record_type"] == "Attempt"}:
        raise ValueError("mapping accounting mismatch")
    verdicts = {}
    for key, pair in pairs.items():
        rows = [members[mid] for mid in key.split("|")]
        obj, decision = inputs[key], decisions[key]
        refs = {row["evidence_id"] for row in rows}
        expected = [dict(name=row["name"], evidence_id=row["evidence_id"]) for row in rows]
        if (sorted(normalize(row["name"]) for row in rows) != list(pair)
                or obj["target"] != {"pair": expected} or refs != set(obj["evidence"])
                or decision["stage"] != "synonym" or decision["evidence_hash"] != digest(obj)
                or set(decision["input_refs"]) != refs or len(decision["votes"]) != 3):
            raise ValueError("mapping proof mismatch")
        labels = []
        for vote in decision["votes"]:
            label = vote["verdict"]
            cited = set(vote["evidence_ids"])
            if (label not in {"same", "different", "uncertain"} or not cited <= refs
                    or (label == "same" and cited != refs) or (label == "different" and not cited)):
                raise ValueError("invalid mapping vote")
            labels.append(label)
        verdict = ("different" if "different" in labels else "same" if labels.count("same") >= 2 else "uncertain")
        if decision["verdict"] != verdict:
            raise ValueError("mapping verdict differs from votes")
        verdicts[key] = verdict
    return freeze(course, triples(members), pairs, verdicts, receipt["alias_heads"],
                  policy=receipt.get("resolution_policy", "connected-1"))


def verify_mapping(graph):
    audit, snap = graph["audit"], graph["records"][-1]
    receipt = audit.get("course_mapping")
    if receipt is None:
        return
    course, source = snap["course_id"], snap["source_kind"]
    ids, conflicts = resolve_receipt(course, receipt)
    if (snap["mapping_version"] != version_for(course, receipt)
            or audit["conflicts"] != conflicts or audit["lexicon_hash"] != receipt["lexicon_hash"]):
        raise ValueError("course mapping version mismatch")
    mapping, = [r for r in graph["records"] if r["record_type"] == "Mapping"]
    local = {mid: row for mid, row in receipt["members"].items() if row["source"] == source}
    names = {mid: row["term"] for mid, row in audit["naming"].items()}
    expected = {
        row["mention_id"]: dict(name=names.get(row["mention_id"], row["clean_name"]),
                                evidence_id=row["evidence_id"], source=source)
        for row in audit["items"] if not row["implicit"] or row["mention_id"] in names
    }
    local_ids = {normalize(row["name"]):ids[normalize(row["name"])] for row in local.values()}
    redirects = {stable_id("concept", course, ["term-v1", name]):cid for name,cid in local_ids.items()
                 if stable_id("concept", course, ["term-v1", name]) != cid}
    decision_ids = [r["decision_id"] for r in receipt["records"] if r["record_type"] == "Decision"]
    if (local != expected or local_ids != audit["normalized_ids"] or mapping["redirects"] != redirects
            or mapping["candidate_scores"] != receipt["scores"] or mapping["decisions"] != decision_ids
            or mapping["encoder_revision"] != receipt["encoder_revision"]):
        raise ValueError("source does not use verified course mapping")
    mentions = {r["mention_id"]:r for r in graph["records"] if r["record_type"] == "Mention"}
    if any(mentions[mid]["concept_id"] != ids[normalize(row["name"])] for mid,row in local.items()):
        raise ValueError("mention identity differs from mapping")
    evidence = {r["evidence_id"]:r["quote"] for r in graph["records"] if r["record_type"] == "Evidence"}
    for obj in receipt["inputs"].values():
        for eid, quote in obj["evidence"].items():
            if eid in evidence and evidence[eid] != quote:
                raise ValueError("mapping quotation differs from source")
    if any(row["evidence_id"] not in evidence for row in local.values()):
        raise ValueError("mapping citation missing from source")


def usage(receipt):
    records = receipt["records"]
    decisions = [r for r in records if r["record_type"] == "Decision"]
    attempts = [r for r in records if r["record_type"] == "Attempt"]
    tokens = Counter()
    for row in attempts:
        tokens.update(row["usage"])
    counts = Counter(row["verdict"] for row in decisions)
    result = dict(pairs=len(decisions), requests=sum(r["record_type"] == "Request" for r in records),
                  attempts=len(attempts), input_tokens=tokens["input_tokens"], output_tokens=tokens["output_tokens"],
                  same=counts["same"], different=counts["different"], uncertain=counts["uncertain"])
    for state in ("actual", "uncertain"):
        result[state+"_cny"] = money(sum((Decimal(r["amount_cny"]) for r in receipt["accounting"].values()
                                         if r["state"] == state), Decimal(0)))
    return result


def canonical_labels(course, receipt):
    labels = {}
    for member in receipt["members"].values():
        name = member["name"]
        key = stable_id("concept", course, ["term-v1", normalize(name)])
        labels[key] = min(labels.get(key, name), name)
    return labels
