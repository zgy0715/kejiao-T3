"""Offline only. The only sender available to this command serves the built-in fixture."""

import json
from pathlib import Path

from pydantic import ValidationError

from ..llm import Config
from ..llm.cli import read
from . import analyze, recount, review
from .demo import graphs
from .export import export, export_review, verify


def register(commands):
    actions = commands.add_parser("research", help="Offline fusion and analysis").add_subparsers(
        dest="action", required=True)
    actions.add_parser("demo")
    p = actions.add_parser("analyze")
    p.add_argument("--ppt", type=Path)
    p.add_argument("--sub", type=Path)
    actions.add_parser("verify").add_argument("directory", type=Path)
    p = actions.add_parser("review")
    p.add_argument("directory", type=Path)
    p.add_argument("--config", type=Path, required=True)
    p = actions.add_parser("recount", help="Plan or replay a diagnostic comparison")
    p.add_argument("directory", type=Path)
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--chapter")
    factors = p.add_mutually_exclusive_group()
    factors.add_argument("--round", type=int, choices=(1, 2, 3))
    factors.add_argument("--surface", action="store_true")


def synthetic(body, timeout):
    return dict(usage=dict(prompt_tokens=200, completion_tokens=40),
                choices=[dict(finish_reason="stop", message=dict(content=json.dumps(dict(
                    verdict="ppt_support_not_found", reason="合成测试的预设判断", quotes=[]))))])


def dispatch(args, data):
    try:
        if args.action in ("review", "verify", "recount"):
            directory = args.directory
            report = verify(directory)
        else:
            if args.action == "demo":
                sources = graphs(data)
            else:
                sources = []
                for kind in ("ppt", "sub"):
                    path = getattr(args, kind)
                    if path:
                        graph = read(path)
                        if graph["records"][-1]["source_kind"] != kind:
                            raise ValueError("wrong source argument")
                        sources.append(graph)
            report = analyze(*sources)
            directory = export(data, sources, report)
        output = dict(directory=str(directory.resolve()), snapshot_id=report["snapshot"]["snapshot_id"],
                      unavailable=report["unavailable"], comparison=report["comparison"])
        if args.action == "recount":
            if not report["comparison"]:
                raise ValueError("recount requires comparable snapshots")
            result = recount(read(directory / "ppt.json"), read(directory / "sub.json"), data=data,
                             config=Config.model_validate(read(args.config)), chapter=args.chapter,
                             round_no=args.round, surface=args.surface)
            print(json.dumps(dict(status=result["status"], path=str(export_review(data, result)))))
            return 0 if result["status"] == "complete" else 1
        if args.action in ("review", "demo"):
            if args.action == "demo":
                cfg = Config(account="x01-demo", provider="review-fixture", model="offline",
                             budget_cny="1", input_token_cap=20000, input_cny_per_million="1",
                             output_cny_per_million="1")
            else:
                cfg = Config.model_validate(read(args.config))
            if not report["comparison"]:
                raise ValueError("review requires comparable snapshots")
            result = review(read(directory / "ppt.json"), read(directory / "sub.json"), data=data,
                            config=cfg, send=synthetic if args.action == "demo" else None)
            output.update(review=str(export_review(data, result)), summary=result["summary"])
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except (ValidationError, KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid research inputs or records") from exc
