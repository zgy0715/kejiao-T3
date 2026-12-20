"""Trial only. Never update a learning or experiment pointer."""

import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import ValidationError

from ..contracts import stable_id, validate_bundle
from ..llm import Config, estimate
from ..llm.cli import current_trial, online_sender, read
from ..llm.plan import digest
from ..llm.storage import save
from ..preparation.inventory import digest as file_hash
from . import Lexicon, build, extraction_plan
from .demo import example, synthetic
from .snapshot import content_digest


def register(commands):
    graph = commands.add_parser("graph", help="Build and verify separate trial graphs")
    actions = graph.add_subparsers(dest="action", required=True)
    actions.add_parser("verify").add_argument("path", type=Path)
    for action in ("demo", "estimate", "run", "replay"):
        p = actions.add_parser(action)
        if action != "demo":
            p.add_argument("--bundle", type=Path)
            p.add_argument("--config", type=Path, required=action != "estimate")
        if action in {"run", "replay"}:
            p.add_argument("--lexicon", type=Path, help="Frozen vectors and rules. Omit to stop after extraction")
        if action == "estimate":
            p.add_argument("--workload", type=Path)
        if action == "run":
            p.add_argument("--online", action="store_true")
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
    validate_bundle(records)
    snap = records[-1]
    source = snap["source_kind"]
    content = content_digest(graph)
    if (graph["purpose"] != "trial" or snap["record_type"] != "Snapshot"
            or snap["stage"] != "final" or snap["status"] != "complete"
            or snap["content_hash"] != content or source not in {"ppt", "sub"}
            or snap["snapshot_id"] != stable_id("snapshot", snap["course_id"], [source, content])):
        raise ValueError("invalid graph snapshot or checksum")
    return snap


def export(data, graphs):
    parent = data / "snapshots" / "trial"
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
            bundle, offsets = (read(args.bundle), None) if args.bundle else prepared(data)
            if args.action == "estimate":
                plan = extraction_plan(bundle, cfg, offsets)
                print(json.dumps(estimate(plan, read(args.workload) if args.workload else None), indent=2))
                return 0
            lexicon = Lexicon.model_validate(read(args.lexicon)) if args.lexicon else None
            send = online_sender(cfg) if args.action == "run" else None
        limit = getattr(args, "limit", None)
        if limit is not None and limit < 1:
            raise ValueError("limit must be positive")

        def progress(summary):
            print(summary["job_id"], summary["accepted"], "/", summary["planned"], file=sys.stderr)

        result = build(bundle, cfg, lexicon, data, send, offsets=offsets, limit=limit,
                       request_id=getattr(args, "request_id", None), progress=progress)
        if result["graphs"]:
            result["graphs"] = export(data, result["graphs"])
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["status"] == "complete" else 1
    except (ValidationError, KeyError, IndexError, StopIteration, TypeError, json.JSONDecodeError):
        print("Invalid trial data, graph configuration or checkpoint.", file=sys.stderr)
        return 2
