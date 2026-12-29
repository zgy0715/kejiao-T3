"""Verify and export source graphs. Only the publication command may switch pointers."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import ValidationError

from ..contracts import stable_id, validate_bundle
from ..config import ROOT
from ..llm import Config, estimate
from ..llm.cli import current_trial, online_sender, read
from ..llm.plan import digest
from ..llm.storage import save
from ..preparation.inventory import digest as file_hash
from . import Lexicon, build, extraction_plan
from .extraction import HINT_VERSIONS, STRUCTURED_VERSIONS
from .demo import example, synthetic
from .course_mapping import verify_mapping
from .revalidation import revalidate
from .snapshot import content_digest


def register(commands):
    graph = commands.add_parser("graph", help="Build and verify separate source graphs")
    actions = graph.add_subparsers(dest="action", required=True)
    actions.add_parser("verify").add_argument("path", type=Path)
    for action in ("demo", "estimate", "run", "replay", "revalidate"):
        p = actions.add_parser(action)
        if action != "demo":
            inputs = p.add_mutually_exclusive_group()
            inputs.add_argument("--bundle", type=Path)
            inputs.add_argument("--scope", type=Path, help="Reviewed learning or experiment selection")
            inputs.add_argument("--inputs", type=Path, help="Local trial bundle and original offset mappings")
            if action != "revalidate":
                p.add_argument("--structured-report", type=Path, help="Verified audit-structure JSON for graph-6")
                p.add_argument("--name-hints", type=Path, help="Local JSON list of prior course term spellings")
            p.add_argument("--root", type=Path, default=ROOT.parent)
            p.add_argument("--plan", type=Path)
            p.add_argument("--config", type=Path, required=action != "estimate")
        if action in {"run", "replay"}:
            p.add_argument("--relation-prompt", choices=("original", "direction-2", "direction-3", "direction-4", "direction-5", "direction-6"), default="original")
            p.add_argument("--lexicon", type=Path, help="Frozen vectors and rules. Omit to stop after extraction")
        if action == "estimate":
            p.add_argument("--workload", type=Path)
        if action == "run":
            p.add_argument("--online", action="store_true")
        if action == "revalidate":
            p.add_argument("--apply", action="store_true", help="Adopt eligible local replies; otherwise preview")
        if action in {"demo", "run"}:
            p.add_argument("--limit", type=int)
            p.add_argument("--request-id")


def prepared(data):
    bundle = current_trial(data)
    ids = {c["chunk_id"] for c in bundle if c["record_type"] == "Chunk"}
    version = next(c["dataset_version"] for c in bundle if c["record_type"] == "Chunk")
    folder = data / "processed" / version
    path = folder / "offsets.jsonl"
    if file_hash(path) != read(folder / "checksums.json")[path.name]:
        raise ValueError("prepared offsets changed")
    offsets = {}
    with path.open(encoding="utf8") as stream:
        for line in stream:
            row = json.loads(line)
            if row["chunk_id"] in ids:
                offsets[row["chunk_id"]] = row
    return bundle, offsets


def verify(path):
    graph = read(path)
    snap = verify_graph(graph)
    return dict(snapshot_id=snap["snapshot_id"], counts=graph["counts"], path=str(path.resolve()))


def verify_graph(graph):
    records = graph["records"]
    checked = validate_bundle(records)
    snap = records[-1]
    source = snap["source_kind"]
    content = content_digest(graph)
    scope, = [r for r in records if r["record_type"] == "Scope"]
    if graph["purpose"] != "trial":
        plan = graph["audit"].get("frozen_plan", {})
        chunks = sorted((r for r in checked if r.record_type == "Chunk"), key=lambda c: c.chunk_id)
        fields = {k: v for k, v in scope.items()
                  if k not in {"record_type", "schema_version", "course_id", "scope_id"}}
        protocol = plan.get("protocol")
        allowed = {"complete", "partial"} if protocol == "frozen-learning-2" and scope["purpose"] == "learning" else {"complete"}
        if (protocol not in {"frozen-1", "frozen-learning-2"} or protocol == "frozen-learning-2" and scope["purpose"] != "learning"
                or scope["scope_id"] != stable_id("scope", scope["course_id"], [protocol, fields])
                or plan.get("purpose") != graph["purpose"]
                or plan.get("manifest_hash") != scope["manifest_hash"]
                or plan.get("source_inputs", {}).get(source) != digest([c.model_dump() for c in chunks])
                or any(plan.get(k) != snap[k] for k in ("scope_id", "dataset_version", "config_hash",
                                                       "model", "prompt_hash"))
                or scope["coverage"].get(source) not in allowed):
            raise ValueError("snapshot does not match frozen plan")
    if (graph["purpose"] != scope["purpose"] or snap["record_type"] != "Snapshot"
            or snap["stage"] != "final" or snap["status"] != "complete"
            or snap["content_hash"] != content or source not in {"ppt", "sub"}
            or snap["snapshot_id"] != stable_id("snapshot", snap["course_id"], [source, content])):
        raise ValueError("invalid graph snapshot or checksum")
    verify_mapping(graph)
    if snap["policy_version"] == "source-2" or "structured_input" in graph["audit"]:
        from .structured_verify import verify_structured_graph
        verify_structured_graph(graph)
    return snap


def export(data, graphs):
    purpose, = {graph["purpose"] for graph in graphs.values()}
    if purpose not in {"trial", "learning", "experiment"}:
        raise ValueError("unknown graph purpose")
    parent = data / "snapshots" / purpose
    parent.mkdir(parents=True, exist_ok=True)
    key = digest({s: g["records"][-1]["snapshot_id"] for s, g in graphs.items()})
    # Match the job directory length on Windows. Verify the full hash on reuse.
    folder = parent / key[:32]
    if not folder.exists():
        with TemporaryDirectory(dir=parent) as temp:
            stage = Path(temp) / "graphs"
            stage.mkdir()
            for source, graph in graphs.items():
                path = stage / (source + ".json")
                save(path, graph)
                verify(path)
            stage.rename(folder)
    result = {}
    for source, graph in graphs.items():
        path = folder / (source + ".json")
        result[source] = verify(path)
        if digest(read(path)) != digest(graph):
            raise ValueError("existing snapshot differs from rebuild")
    return result


def dispatch(args, data):
    try:
        structured = None
        if args.action == "verify":
            print(json.dumps(verify(args.path), ensure_ascii=False))
            return 0
        if args.action == "demo":
            bundle, cfg, lexicon = example()
            offsets, send = None, synthetic
        else:
            if args.action == "run" and not args.online:
                raise ValueError("no network access without --online")
            cfg = Config.model_validate(read(args.config)) if args.config else Config()
            if getattr(args, "inputs", None):
                inputs = read(args.inputs)
                bundle, offsets = inputs["bundle"], inputs["offsets"]
                if any(r.get("record_type") == "Scope" and r.get("purpose") != "trial" for r in bundle):
                    raise ValueError("use --scope for a reviewed selection")
            elif args.scope:
                from ..preparation.frozen import frozen_input

                bundle, offsets = frozen_input(data, args.root, args.plan or data / "manifests/prepare.local.json",
                                               read(args.scope))
            else:
                bundle, offsets = (read(args.bundle), None) if args.bundle else prepared(data)
                if any(r.get("record_type") == "Scope" and r.get("purpose") != "trial" for r in bundle):
                    raise ValueError("use --scope for a reviewed selection")
            if getattr(args, "structured_report", None):
                from .structured import prepare_structured_input
                if cfg.prompt_version not in STRUCTURED_VERSIONS:
                    raise ValueError("--structured-report requires graph-6")
                structured = prepare_structured_input(bundle, offsets, read(args.structured_report), args.root)
            if getattr(args, "name_hints", None):
                from .structured import add_literal_hints
                names = read(args.name_hints)
                if structured is None or cfg.prompt_version not in HINT_VERSIONS:
                    raise ValueError("--name-hints requires a structured literal-hint version")
                if not isinstance(names, list) or not all(isinstance(name, str) and name.strip() for name in names):
                    raise ValueError("--name-hints must contain a list of course term strings")
                structured = add_literal_hints(bundle, structured, names)
            if args.action == "estimate":
                plan = extraction_plan(bundle, cfg, offsets, structured=structured)
                result = estimate(plan, read(args.workload) if args.workload else None)
                result.update(purpose=plan.metadata.get("purpose", "trial"), scope_id=plan.metadata["scope_id"])
                if structured is not None:
                    result.update(structured_hash=structured["manifest_hash"],
                                  structured_chunks=len(structured["chunks"]),
                                  structured_objects=sum(len(e["objects"]) for e in structured["chunks"].values()),
                                  structured_ranges=sum(u["kind"] == "complete_range" for e in structured["chunks"].values()
                                                        for u in e["units"].values()))
                print(json.dumps(result, indent=2))
                return 0
            if args.action == "revalidate":
                result = revalidate(extraction_plan(bundle, cfg, offsets), data / "runs", apply=args.apply)
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0
            lexicon = Lexicon.model_validate(read(args.lexicon)) if args.lexicon else None
            send = online_sender(cfg) if args.action == "run" else None
        limit = getattr(args, "limit", None)
        if limit is not None and limit < 1:
            raise ValueError("limit must be positive")

        def progress(summary):
            print(summary["job_id"], summary["accepted"], "/", summary["planned"], file=sys.stderr)

        result = build(bundle, cfg, lexicon, data, send, offsets=offsets, limit=limit,
                       request_id=getattr(args, "request_id", None), progress=progress,
                       relation_prompt=getattr(args, "relation_prompt", "original"), structured=structured)
        if result["graphs"]:
            result["graphs"] = export(data, result["graphs"])
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["status"] == "complete" else 1
    except (ValidationError, KeyError, IndexError, StopIteration, TypeError, json.JSONDecodeError):
        print("Invalid scope, graph configuration or checkpoint.", file=sys.stderr)
        return 2
