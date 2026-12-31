"""The CLI defaults to local estimates. Real execution requires an explicit online switch."""

from decimal import Decimal
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

from dotenv import dotenv_values
from pydantic import ValidationError

from ..config import ROOT
from ..contracts.cli import reject_constant, unique_object
from ..preparation.inventory import digest as file_hash
from . import Config, cancel, estimate, execute, plan_trial, records, replay, status
from .transport import ChatClient


def register(commands):
    llm = commands.add_parser("llm", help="Plan, run or replay bounded model requests")
    actions = llm.add_subparsers(dest="action", required=True)
    for name in ("estimate", "run", "demo"):
        parser = actions.add_parser(name)
        if name != "demo":
            parser.add_argument("--config", type=Path, required=name == "run")
            parser.add_argument("--bundle", type=Path, help="Override the current trial JSON file")
        if name == "run":
            parser.add_argument("--online", action="store_true", help="Send selected inputs to configured provider")
        if name == "estimate":
            parser.add_argument("--workload", type=Path, help="Optional downstream stage counts (JSON)")
        if name != "estimate":
            parser.add_argument("--limit", type=int, help="Pause after this many logical requests")
            parser.add_argument("--request-id", help="Only retry this unfinished request once")
    for name in ("status", "replay", "cancel", "records"):
        parser = actions.add_parser(name)
        parser.add_argument("job")
        if name == "replay":
            parser.add_argument("--show", action="store_true", help="Include local response bodies")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object,
                      parse_constant=reject_constant)


def current_trial(data):
    pointer = read(data / "manifests/prepared.json")
    version = pointer["dataset_version"]
    if not re.fullmatch(r"[a-f0-9]{24}", version):
        raise ValueError("invalid prepared dataset version")
    folder = data / "processed" / version
    checks = folder / "checksums.json"
    if file_hash(checks) != pointer["checksums_hash"]:
        raise ValueError("prepared checksums changed")
    path = folder / "trial.json"
    if file_hash(path) != read(checks)["trial.json"]:
        raise ValueError("trial bundle changed")
    return read(path)


def _synthetic(body, timeout):
    sample = body["messages"][1]["content"]
    content = json.dumps({"items": [{"name": "示例", "quote": sample}]})
    return {"usage": {"prompt_tokens": 80, "completion_tokens": 16},
            "choices": [{"finish_reason": "stop", "message": {"content": content}}]}


def _output(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _progress(value):
    print(f"{value['job_id']} accepted={value['accepted']}/{value['planned']} "
          f"attempts={value['attempts']} remaining_cny={value['remaining_cny']}",
          file=sys.stderr, flush=True)


def online_sender(config, *, key_name="KG_LLM_API_KEY"):
    if (config.account in {"demo", "graph-demo"} or config.provider in {"unconfigured", "synthetic"}
            or config.model == "unconfigured" or not config.endpoint):
        raise ValueError("configure a provider, model, HTTPS endpoint and separate account")
    priced = (config.reserve is not None and config.budget_cny is not None
              and Decimal(config.budget_cny) > 0)
    if not (config.free or priced):
        def blocked(*_):
            raise ValueError("unpriced request blocked")
        return blocked
    provider_keys = {
        ("aliyun", "cn-beijing.maas.qianwenaiapi.com"): "KG_HISTORICAL_LLM_API_KEY",
        ("zhipu", "open.bigmodel.cn"): "KG_GLM_API_KEY",
        ("deepseek", "api.deepseek.com"): "KG_DEEPSEEK_API_KEY",
    }
    preferred = (provider_keys.get((config.provider, urlsplit(config.endpoint).hostname))
                 if key_name == "KG_LLM_API_KEY" else None)
    names = (preferred, key_name) if preferred else (key_name,)
    local = None
    for name in names:
        key = os.environ.get(name)
        if key is None:
            if local is None:
                local = dotenv_values(ROOT / ".env.local", interpolate=False)
            key = local.get(name)
        if key:
            return ChatClient(config.endpoint, key)
    return ChatClient(config.endpoint, None)


def _dispatch(args, data):
    root = data / "runs"
    if args.action in {"status", "replay", "cancel", "records"}:
        if args.action == "cancel":
            cancel(root, args.job)
            _output({"job_id": args.job, "stop_requested": True})
        elif args.action == "replay":
            content = replay(root, args.job)
            result = {"job_id": args.job, "replayed": len(content)}
            if args.show:
                result["responses"] = content
            _output(result)
        elif args.action == "records":
            _output(records(root, args.job))
        else:
            _output(status(root, args.job))
        return 0

    if args.action == "demo":
        config = Config(account="demo", provider="synthetic", model="local-test",
                        input_token_cap=1000, max_tokens=100, budget_cny="1",
                        input_cny_per_million="2", output_cny_per_million="4")
        bundle = read(ROOT / "configs/llm.demo.json")
        sender = _synthetic
    else:
        if args.action == "run" and not args.online:
            raise ValueError("no network access without --online")
        config = Config.model_validate(read(args.config)) if args.config else Config()
        bundle = read(args.bundle) if args.bundle else current_trial(data)
        if args.action == "estimate":
            _output(estimate(plan_trial(bundle, config), read(args.workload) if args.workload else None))
            return 0
        sender = online_sender(config)
    if args.limit is not None and args.limit < 1:
        raise ValueError("limit must be positive")
    plan = plan_trial(bundle, config)
    result = execute(plan, root, sender, limit=args.limit, request_id=args.request_id, progress=_progress)
    _output(result)
    return 0 if result["status"] == "complete" else 1


def dispatch(args, data):
    try:
        return _dispatch(args, data)
    except (ValidationError, KeyError, TypeError, json.JSONDecodeError):
        print("Invalid configuration, trial bundle or checkpoint. Check field types and IDs.", file=sys.stderr)
        return 2
