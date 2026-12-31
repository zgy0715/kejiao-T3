"""Coordinate three stages using the existing account, retry and replay mechanisms."""

from ..contracts import stable_id, validate_bundle
from ..llm import execute, records, replay, status
from ..llm.plan import digest
from ..llm.storage import folder as job_folder, load, save
from .course_mapping import build_mapping
from .extraction import COURSE_MAPPING_VERSIONS, STRUCTURED_VERSIONS, extraction_plan, identity_offsets
from .judgments import decide, judgment_plan, judgments
from .names import normalize
from .snapshot import finalize
from .source import Source


class Paused(Exception):
    pass


def build(bundle, config, lexicon, data, send=None, *, offsets=None, limit=None,
          request_id=None, progress=None, relation_prompt="original", structured=None, workers=1,
          relation_revisions=None):
    """Return complete source graphs or a resumable job report. send=None only reads checkpoints."""
    if relation_prompt not in {"original", "direction-2", "direction-3", "direction-4", "direction-5", "direction-6"}:
        raise ValueError("unknown relation prompt")
    if relation_revisions and (config.prompt_version not in STRUCTURED_VERSIONS or set(relation_revisions) - {"ppt", "sub"}):
        raise ValueError("formal relation revision requires structured source inputs")
    root = data / "runs"
    if offsets is None:
        offsets = {c["chunk_id"]: identity_offsets(c) for c in bundle if c["record_type"] == "Chunk"}
    base = extraction_plan(bundle, config, offsets, structured=structured)
    if base.config.prompt_version in STRUCTURED_VERSIONS and relation_prompt == "original":
        relation_prompt = "direction-3"
    report = dict(status="incomplete", dataset_version=base.metadata["dataset_version"], jobs=[], graphs={})
    charges = {}

    def run(plan):
        nonlocal limit, request_id
        if send is None or limit == 0 or request_id and all(t.request_id != request_id for t in plan.tasks):
            try:
                summary = status(root, plan.job_id)
            except FileNotFoundError:
                summary = dict(job_id=plan.job_id, status="pending", planned=len(plan.tasks))
        else:
            before = 0
            if limit is not None:
                try:
                    before = status(root, plan.job_id)["accepted"]
                except FileNotFoundError:
                    pass
            summary = execute(plan, root, send, limit=limit, request_id=request_id, progress=progress, workers=workers)
            if limit is not None:
                limit -= summary["accepted"] - before
            if request_id:
                request_id, limit = None, 0
        report["jobs"].append(dict(summary, stage=plan.tasks[0].stage))
        if summary["status"] != "complete":
            raise Paused
        responses = replay(root, plan.job_id)
        if set(responses) != {t.request_id for t in plan.tasks}:
            raise ValueError("incomplete request manifest")
        credentials = records(root, plan.job_id)
        charges.update(load(job_folder(root, plan.job_id) / "state.json")["accounting"])
        requests = {r["request_id"]: r for r in credentials if r["record_type"] == "Request"}
        for task in plan.tasks:
            req = requests[task.request_id]
            if (req["run_id"] != task.run_id or req["decision_id"] != task.decision_id
                    or req["input_hash"] != task.input_hash or req["vote_no"] != task.number
                    or req["config_hash"] != plan.metadata["config_hash"]
                    or req["object_key"] != task.chunk_id or req["stage"] != task.stage):
                raise ValueError("checkpoint request differs from plan")
        return credentials, responses

    def review(src, stage, objects, version):
        if not objects:
            return []
        plan = judgments(base, src.source, stage, objects, version, relation_prompt=relation_prompt)
        credentials, _ = run(plan)
        decisions = decide(plan, root)
        validate_bundle(credentials + decisions)
        src.records.extend(credentials + decisions)
        src.audit["judgments"][stage] = dict(job_id=plan.job_id, inputs=objects,
                                              prompt_hash=plan.metadata["prompt_hash"])
        return decisions

    def revise(src, specs, version):
        from .relation_revision import prepare, qualify, review_object, rounds

        candidates, normalizations = prepare(src.course, src.source, src.relations, specs, src.names,
                                             src.evidence, src.structured_entries)
        revision_version = digest([version, "relation-revision-1", specs])
        receipt = dict(version="relation-revision-1", specs=specs, normalization_inputs=normalizations,
                       normalization_job=None, relation_job=None)
        normalized = {}
        if normalizations:
            plan = judgment_plan(base.config, base.metadata, src.source, "fact", normalizations, revision_version)
            credentials, _ = run(plan)
            decisions = decide(plan, root)
            validate_bundle(credentials + decisions)
            src.records.extend(credentials + decisions)
            normalized = {d["target_id"]: d for d in decisions}
            receipt["normalization_job"] = plan.job_id
        groups = qualify(candidates, normalizations, normalized)
        objects = {}
        for target, (key, condition, rows) in groups.items():
            if target in src.groups:
                raise ValueError("formal relation revision collides with an original target")
            src.groups[target] = key, condition, rows
            src.audit["condition_stability"][target] = dict(key=list(key), condition=condition,
                                                            runs=rounds(rows), state="stable")
            h, kind, t = key
            objects[target] = review_object(dict(head=src.names[h], type=kind, tail=src.names[t], condition=condition),
                                            rows, src.evidence, src.structured_entries)
        result = []
        if objects:
            plan = judgment_plan(base.config, base.metadata, src.source, "relation", objects,
                                 revision_version, relation_prompt="direction-7")
            credentials, _ = run(plan)
            result = decide(plan, root)
            validate_bundle(credentials + result)
            src.records.extend(credentials + result)
            original = src.audit["judgments"].setdefault("relation", dict(job_id=None, inputs={}, prompt_hash=None))
            original["inputs"].update(objects)
            receipt["relation_job"] = plan.job_id
        src.audit["relation_revisions"] = receipt
        return result

    try:
        credentials, responses = run(base)
        validate_bundle(credentials)
        sources = [Source(kind, bundle, base, offsets, responses, credentials, structured=structured)
                   for kind in sorted({t.source for t in base.tasks})]
        if lexicon is None:
            names = sorted({normalize(raw) for src in sources for _, raw, _ in src.mentions})
            report.update(status="needs_vectors", terms=str(data / "mappings" / (base.job_id + ".json")))
            if send is not None:
                folder = data / "mappings"
                folder.mkdir(parents=True, exist_ok=True)
                save(folder / (base.job_id + ".json"), dict(job_id=base.job_id, names=names))
            else:
                report["names"] = names
                report.pop("terms")
            return report
        lexicon_hash = digest(lexicon.model_dump())
        # Check local coverage for both sources before spending on any candidate pairs.
        for src in sources:
            src.audit.update(extraction_job=base.job_id, provider=config.provider, lexicon_hash=lexicon_hash,
                             normalization="NFKC-casefold-no-whitespace-v1",
                             character_metric="SequenceMatcher-no-autojunk", vector_metric="cosine",
                             retrieval=lexicon.model_dump(exclude={"vectors", "aliases", "features"}))
        if base.config.prompt_version in COURSE_MAPPING_VERSIONS:
            version = build_mapping(sources, lexicon, base, run, root, charges)
        else:
            candidates = [src.synonyms(lexicon) for src in sources]
            hashes = []
            for src, pairs in zip(sources, candidates, strict=True):
                votes = review(src, "synonym", pairs, src.audit["lexicon_hash"])
                hashes.append(src.resolve(votes, lexicon))
            version = stable_id("mapping", base.metadata["course_id"], [hashes, lexicon_hash])
        graphs = {}
        for src in sources:
            decisions = []
            if relation_prompt != "original":
                src.audit["relation_prompt"] = relation_prompt
            for stage, objects in src.group(version).items():
                decisions.extend(review(src, stage, objects, version))
            if relation_revisions and relation_revisions.get(src.source):
                decisions.extend(revise(src, relation_revisions[src.source], version))
            src.audit["accounting"] = {r["attempt_id"]: charges[r["attempt_id"]] for r in src.records
                                       if r["record_type"] == "Attempt"}
            graphs[src.source] = finalize(src, decisions, base)
        report.update(status="complete", graphs=graphs)
    except Paused:
        pass
    return report
