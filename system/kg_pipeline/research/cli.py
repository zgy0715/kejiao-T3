"""Analysis and replay are local. X01 dispatch requires an explicit matching job."""

import json
from pathlib import Path

from pydantic import ValidationError

from ..llm import Config
from ..llm.cli import online_sender, read
from . import analyze, recount, review
from .demo import graphs
from .export import export, export_review, verify
from .review import review_estimate


def register(commands):
    actions = commands.add_parser("research", help="Fusion, analysis and independent review").add_subparsers(
        dest="action", required=True)
    actions.add_parser("demo")
    p = actions.add_parser("analyze")
    p.add_argument("--ppt", type=Path)
    p.add_argument("--sub", type=Path)
    actions.add_parser("verify").add_argument("directory", type=Path)
    actions.add_parser("register-retrospective", help="Register an approved local retrospective study for the research page").add_argument("index", type=Path)
    p = actions.add_parser("review")
    p.add_argument("directory", type=Path)
    p.add_argument("--config", type=Path, required=True)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--estimate", action="store_true")
    modes.add_argument("--online", action="store_true")
    p.add_argument("--job", help="Job ID from the approved X01 estimate")
    p.add_argument("--limit", type=int)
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
        if args.action == "register-retrospective":
            from ..portal.retrospective import register as register_study

            print(json.dumps(register_study(data, args.index), ensure_ascii=False))
            return 0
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
            graphs_in = [read(directory / f"{kind}.json") for kind in ("ppt", "sub")]
            send, expected, limit = synthetic, None, None
            if args.action == "review":
                if args.online != bool(args.job) or (args.limit is not None and (not args.online or args.limit < 1)):
                    raise ValueError("online review requires --online --job and an optional positive limit")
                if args.estimate:
                    print(json.dumps(review_estimate(*graphs_in, data=data, config=cfg), indent=2))
                    return 0
                send, expected, limit = None, args.job, args.limit
                if args.online:
                    send = online_sender(cfg, key_name="KG_REVIEW_API_KEY")
            result = review(*graphs_in, data=data, config=cfg, send=send, expected_job=expected, limit=limit)
            output.update(review=str(export_review(data, result)), summary=result["summary"])
            if expected and (result["summary"]["failed"] or result["summary"]["pending"]):
                print(json.dumps(output, ensure_ascii=False, indent=2))
                return 1
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except (ValidationError, KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid research inputs or records") from exc
