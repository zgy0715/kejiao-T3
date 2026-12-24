"""Cross-record checks. References are resolved by typed ID, never by file order."""

from .base import Record
from .graph import Mention, Relation, SourceConcept
from .identity import check_rounds
from .learning import Answer, FactBlock, LearningCard
from .materials import Asset, Chunk, Evidence
from .publication import Comparison, Release, Review, Snapshot
from .runs import Attempt, Decision, Request

PRIMARY = {
    "Asset": "asset_id", "Scope": "scope_id", "LectureMap": "lecture_id",
    "Chunk": "chunk_id", "Evidence": "evidence_id", "Run": "run_id",
    "Request": "request_id", "Attempt": "attempt_id", "Decision": "decision_id",
    "Mention": "mention_id", "Concept": "concept_id", "Mapping": "mapping_version",
    "SourceConcept": "source_concept_id", "Relation": "relation_id",
    "Snapshot": "snapshot_id", "Comparison": "comparison_id", "Review": "review_id",
    "Release": "release_id", "FactBlock": "block_id", "Demonstration": "demo_id",
    "Answer": "question_id",
}


class Index(dict):
    def __missing__(self, key):
        raise ValueError(f"missing referenced record: {key}")

    def final(self, key: str) -> Snapshot:
        item = self[key]
        if item.status != "complete" or item.stage != "final":
            raise ValueError(f"not a complete final snapshot: {key}")
        return item


def check_links(records: list[Record]) -> None:
    index = Index()
    for item in records:
        key = ((item.snapshot_id, item.concept_id) if isinstance(item, LearningCard)
               else getattr(item, PRIMARY[item.record_type]))
        if key in index:
            raise ValueError(f"duplicate record: {key}")
        index[key] = item

    for record in records:
        if isinstance(record, Asset) and record.parent_asset_id:
            if index[record.parent_asset_id].asset_kind != "ppt":
                raise ValueError("only slide decks have page previews")
        elif isinstance(record, Chunk):
            asset = index[record.asset_id]
            if asset.asset_kind != record.source_kind or not asset.available:
                raise ValueError("chunk requires an available asset of the same source")
        elif isinstance(record, Evidence):
            chunk = index[record.chunk_id]
            if chunk.asset_id != record.asset_id:
                raise ValueError("evidence must reference its own chunk and asset")
            if record.valid:
                original = "".join(chunk.original(span) for span in record.original_spans)
                if original != record.quote:
                    raise ValueError("quote differs from original text")
        elif isinstance(record, (Relation, SourceConcept)):
            if isinstance(record, Relation):
                index[record.head_id]
                index[record.tail_id]
                run_ids = record.present_in_runs
            else:
                index[record.concept_id]
                run_ids = set(record.explained_runs + record.endpoint_runs)
            runs = [index[key] for key in run_ids]
            if any(r.source_kind != record.source_kind or r.status != "complete" for r in runs):
                raise ValueError("invalid source run")
            if len({r.replicate_no for r in runs}) != len(runs):
                raise ValueError("repeated source round")
            if len({(r.experiment_id, r.group_no, r.scope_id, r.dataset_version,
                     r.config_hash, r.prompt_hash, r.model) for r in runs}) > 1:
                raise ValueError("mixed source runs")
            for key in record.evidence_ids:
                evidence = index[key]
                chunk = index[evidence.chunk_id]
                if not evidence.valid or chunk.source_kind != record.source_kind:
                    raise ValueError("a source assertion needs valid evidence of its own")
                if any(r.dataset_version != chunk.dataset_version for r in runs):
                    raise ValueError("evidence data version mismatch")
        elif isinstance(record, Mention):
            chunk, run = index[record.chunk_id], index[record.run_id]
            if run.source_kind != chunk.source_kind or run.dataset_version != chunk.dataset_version:
                raise ValueError("mention source or version mismatch")
            for span in record.spans:
                chunk.original(span)
        elif isinstance(record, Snapshot):
            check_snapshot(record, index)
        elif isinstance(record, Comparison):
            check_comparison(record, index)
        elif isinstance(record, Release):
            check_release(record, index)
        elif isinstance(record, Review):
            comparison = index[record.comparison_id]
            if record.candidate_id not in comparison.raw_diff:
                raise ValueError("review candidate missing from original difference")
            if record.decision_id and index[record.decision_id].stage != "x01":
                raise ValueError("review must reference X01")
            for key in record.quotes:
                proof = index[key]
                if not proof.valid or not proof.page_refs or proof.asset_id not in record.page_ids:
                    raise ValueError("review cites evidence outside the selected slides")
        elif isinstance(record, (LearningCard, FactBlock, Answer)):
            check_learning(record, index)
        elif isinstance(record, Attempt):
            index[record.request_id]
        elif isinstance(record, Request):
            check_request(record, index)
        elif isinstance(record, Decision):
            requests = [index[key] for key in record.request_ids]
            if any(r.decision_id != record.decision_id for r in requests):
                raise ValueError("decision references another object's request")
            if len({r.vote_no for r in requests}) != len(requests):
                raise ValueError("repeated vote number")
            if len({(r.input_hash, r.config_hash) for r in requests}) > 1:
                raise ValueError("incompatible decision inputs")
            if any(index[v.request_id].status != "complete" for v in record.votes):
                raise ValueError("vote requires an accepted request")


def check_learning(item: LearningCard | FactBlock | Answer, index: Index) -> None:
    if isinstance(item, Answer):
        release = index[item.release_id]
        if item.snapshot_id not in release.snapshot_ids:
            raise ValueError("answer snapshot outside release")
        snap = index.final(item.snapshot_id)
        sources = [index.final(k) for k in snap.input_snapshot_ids] or [snap]
        for key in item.evidence_ids:
            proof = index[key]
            chunk = index[proof.chunk_id]
            if not proof.valid or proof.asset_id not in release.asset_ids or not any(
                s.source_kind == chunk.source_kind and s.dataset_version == chunk.dataset_version
                for s in sources
            ):
                raise ValueError("answer evidence outside release")
        return

    index[item.concept_id]
    if isinstance(item, LearningCard):
        snap = index.final(item.snapshot_id)
        allowed = set(snap.input_snapshot_ids or [snap.snapshot_id])
        for key in item.blocks:
            block = index[key]
            if (block.status != "verified" or block.concept_id != item.concept_id
                    or block.source_snapshot_id not in allowed):
                raise ValueError("card block not verified for this concept and view")
        return

    src = index.final(item.source_snapshot_id)
    if src.snapshot_type != "source":
        raise ValueError("facts must be bound to a single source")
    if item.status == "verified":
        if item.demo_id and index[item.demo_id].status != "verified":
            raise ValueError("unverified demonstration")
        for key in item.evidence_ids:
            proof = index[key]
            chunk = index[proof.chunk_id]
            if (not proof.valid or chunk.source_kind != src.source_kind
                    or chunk.dataset_version != src.dataset_version):
                raise ValueError("fact evidence does not match source")
        if item.kind == "quote" and item.text != "".join(index[k].quote for k in item.evidence_ids):
            raise ValueError("quotation does not match original evidence")


def check_request(request: Request, index: Index) -> None:
    if request.accepted_attempt_id:
        accepted = index[request.accepted_attempt_id]
        if (accepted.request_id != request.request_id or not accepted.finished_at
                or accepted.cache_hit):
            raise ValueError("accepted attempt must be a successful independent response")
        if request.revalidation:
            if (accepted.error != "invalid_output" or accepted.response_ref
                    or not accepted.provider_request_id or not accepted.usage.input_tokens):
                raise ValueError("revalidation must refer to an original rejected provider response")
        elif accepted.error or not accepted.response_ref:
            raise ValueError("accepted attempt must be a successful independent response")
    if request.run_id:
        run = index[request.run_id]
        if run.replicate_no != request.vote_no or run.config_hash != request.config_hash:
            raise ValueError("request does not match extraction run")
    else:
        decision = index[request.decision_id]
        if (request.request_id not in decision.request_ids or request.stage != decision.stage
                or request.object_key != decision.target_id):
            raise ValueError("request does not match decision target")


def check_snapshot(snap: Snapshot, index: Index) -> None:
    scope = index[snap.scope_id]
    if snap.snapshot_type == "merged":
        for key in snap.input_snapshot_ids:
            src = index.final(key)
            if (src.snapshot_type != "source" or src.mapping_version != snap.mapping_version
                    or src.policy_version != snap.policy_version
                    or index[src.scope_id].purpose != scope.purpose):
                raise ValueError("incompatible merged input")
        for obj in snap.provenance:
            for trace in obj.sources:
                src = index[trace.source_snapshot_id]
                assertion = index[trace.source_record_id]
                runs = (assertion.present_in_runs if isinstance(assertion, Relation)
                        else assertion.explained_runs + assertion.endpoint_runs)
                if (assertion.source_kind != src.source_kind
                        or not set(trace.present_in_runs) <= set(src.run_ids) & set(runs)
                        or not set(trace.evidence_ids) <= set(assertion.evidence_ids)):
                    raise ValueError("merged trace does not match its source record")
        return

    runs = [index[key] for key in snap.run_ids]
    for run in runs:
        for field in ("source_kind", "scope_id", "dataset_version", "config_hash", "prompt_hash", "model"):
            if getattr(run, field) != getattr(snap, field):
                raise ValueError(f"snapshot/run mismatch: {field}")
    if snap.stage == "final" and snap.status == "complete":
        check_rounds(runs)


def check_comparison(item: Comparison, index: Index) -> None:
    scope = index[item.scope_id]
    if scope.coverage.ppt != "complete" or scope.coverage.sub != "complete":
        raise ValueError("comparison needs complete coverage for both sources")
    ppt = index.final(item.ppt_snapshot_id)
    sub = index.final(item.subtitle_snapshot_id)
    if ppt.source_kind != "ppt" or sub.source_kind != "sub":
        raise ValueError("comparison requires PPT and subtitle snapshots in that order")
    if ppt.scope_id != item.scope_id or ppt.mapping_version != item.mapping_version:
        raise ValueError("comparison must match its inputs")
    for field in ("scope_id", "dataset_version", "mapping_version", "policy_version",
                  "config_hash", "prompt_hash", "model"):
        if getattr(ppt, field) != getattr(sub, field):
            raise ValueError(f"comparison mismatch: {field}")
    if set(ppt.chapter_ids) != set(sub.chapter_ids):
        raise ValueError("comparison chapter mismatch")
    a, b = index[ppt.run_ids[0]], index[sub.run_ids[0]]
    if (a.experiment_id, a.group_no) != (b.experiment_id, b.group_no):
        raise ValueError("comparison crosses experiment groups")


def check_release(item: Release, index: Index) -> None:
    scope = index[item.scope_id]
    if item.purpose != scope.purpose or item.coverage != scope.coverage:
        raise ValueError("release must match scope purpose and coverage")
    snapshots = [index.final(key) for key in item.snapshot_ids]
    if not snapshots or any(s.scope_id != item.scope_id for s in snapshots):
        raise ValueError("release snapshot scope mismatch")
    if item.purpose == "experiment" and not item.comparison_ids:
        raise ValueError("experiment release needs a comparison")
    if item.purpose == "learning" and not any(s.snapshot_type == "merged" for s in snapshots):
        raise ValueError("learning release needs a merged view")
    for key in item.comparison_ids:
        comparison = index[key]
        if (comparison.scope_id != item.scope_id or
                not {comparison.ppt_snapshot_id, comparison.subtitle_snapshot_id} <= set(item.snapshot_ids)):
            raise ValueError("release must include its comparison inputs")
    for key in item.review_ids:
        if index[key].comparison_id not in item.comparison_ids:
            raise ValueError("review outside release comparisons")
    for key in item.asset_ids:
        if not index[key].available:
            raise ValueError("unavailable asset in release")
