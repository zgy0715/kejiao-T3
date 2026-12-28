"""Explicit planning, generation, replay and local teaching publication."""

import json
from pathlib import Path

from ..llm import Config, estimate
from ..llm.cli import online_sender, read
from ..portal.http import metadata
from ..portal.release import read as read_release
from .edition import GENERATE, VERSION, build_edition, eligible_targets, generation_plan, publish_edition, read_edition


def register(commands):
    parser = commands.add_parser("teaching-content",help="Generate and independently verify teaching content")
    actions = parser.add_subparsers(dest="action",required=True)
    for action in ("targets","estimate","run","replay","verify"):
        sub = actions.add_parser(action)
        sub.add_argument("--release-id",required=True)
        if action in ("estimate","run","replay"):
            sub.add_argument("--target",action="append",required=True)
            sub.add_argument("--config",type=Path,required=True)
        if action == "run":
            sub.add_argument("--online",action="store_true")


def dispatch(args,data):
    bundle = read_release(data/"releases",args.release_id)
    targets = eligible_targets(bundle,metadata(bundle,data)["trial_notes"])
    if args.action == "targets":
        result = {key:{k:v for k,v in value.items() if k!="evidence"} | {"reference_count":len(value["evidence"])}
                  for key,value in targets.items()}
    elif args.action == "verify":
        edition = read_edition(data,args.release_id)
        result = dict(teaching_id=edition["teaching_id"],facts=len(edition["facts"])) if edition else {"available":False}
    else:
        if not set(args.target) <= targets.keys():
            raise ValueError("select published, eligible teaching targets")
        cfg = Config.model_validate(read(args.config)).model_copy(update={"prompt_version":VERSION,"prompt":GENERATE})
        if args.action == "estimate":
            plan = generation_plan(bundle,{key:targets[key] for key in args.target},cfg)
            result = estimate(plan,{"fact":5*len(set(args.target))})
        else:
            if args.action == "run" and not args.online:
                raise ValueError("no network access without --online")
            sender = online_sender(cfg) if args.action == "run" else None
            edition = build_edition(data,bundle,args.target,cfg,sender)
            publish_edition(data,bundle,edition)
            result = dict(teaching_id=edition["teaching_id"],facts=len(edition["facts"]),
                          candidates=edition["candidate_count"],generation_job=edition["generation_job"],
                          verification_jobs=edition["verification_jobs"])
    print(json.dumps(result,ensure_ascii=False))
    return 0
