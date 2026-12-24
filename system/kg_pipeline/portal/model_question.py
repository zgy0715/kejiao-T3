"""Explicitly enabled question answering using the same durable model fee ledger."""

import hashlib
import json
import os
from decimal import Decimal
from pathlib import Path
import re

from ..contracts import stable_id
from ..llm import Config, execute, replay
from ..llm.cli import online_sender, read
from ..llm.plan import GUARD, Plan, Task, digest, money

GENERATE = """只根据提供的课程引文回答当前问题。逐条提出简短可核对的事实，每条附支持该事实的原句编号。
不使用常识补全缺失内容，不把临时变量或不确定说法解释成确定结论。不足时可以输出空 facts 或设置 partial 为 true。
只输出 JSON {"facts":[{"text":"事实","evidence_ids":["E1"]}],"partial":false}。"""
VERIFY = """独立核对每条回答。只使用附带的课程原句，逐条检查概念身份、结论、适用条件和引文。
若引用只能支持部分结论、含义不确定或有矛盾，该事实判断为 false。按 facts 原顺序输出一个 JSON 对象 {"supported":[true,false]}。
不要修改事实或增加新的引用。"""


def generated(aliases, payload):
    if (not isinstance(payload, dict) or set(payload) != {"facts", "partial"}
            or type(payload["partial"]) is not bool or not isinstance(payload["facts"], list)
            or len(payload["facts"]) > 12):
        raise ValueError("invalid answer shape")
    facts = []
    for fact in payload["facts"]:
        if (not isinstance(fact, dict) or set(fact) != {"text", "evidence_ids"}
                or not isinstance(fact["text"], str) or not fact["text"].strip() or len(fact["text"]) > 1500
                or not isinstance(fact["evidence_ids"], list) or not fact["evidence_ids"]
                or not all(isinstance(e, str) and e in aliases for e in fact["evidence_ids"])
                or len(set(fact["evidence_ids"])) != len(fact["evidence_ids"])):
            raise ValueError("invalid answer citation")
        facts.append(dict(text=fact["text"], evidence_ids=[aliases[e] for e in fact["evidence_ids"]]))
    return dict(facts=facts, partial=payload["partial"])


def verified(length, payload):
    if (not isinstance(payload, dict) or set(payload) != {"supported"}
            or not isinstance(payload["supported"], list) or len(payload["supported"]) != length
            or any(type(v) is not bool for v in payload["supported"])):
        raise ValueError("invalid validation shape")
    return payload["supported"]


class QuestionService:
    def __init__(self, config, data, sender, releases):
        self.config, self.root, self.send = config, data / "runs", sender
        self.allowed = frozenset(releases)

    def policy(self, info):
        cfg = self.config
        available = (info["release_id"] in self.allowed and cfg.reserve is not None
                     and Decimal(cfg.budget_cny or "0") > 0)
        if not available:
            return dict(available=False)
        return dict(available=True, model=cfg.model,
                    max_cny=money(cfg.reserve * 2 * (cfg.retries+1)))

    def callbacks(self, info, scope):
        if not self.policy(info)["available"]:
            raise ValueError("question release is not enabled")
        jobs = []

        def invoke(stage, instruction, user, check):
            cfg = self.config
            messages=[dict(role="system",content=GUARD+"\n"+instruction),
                      dict(role="user",content=json.dumps(user, ensure_ascii=False, sort_keys=True))]
            body=dict(model=cfg.model,temperature=cfg.temperature,max_tokens=cfg.max_tokens,
                      response_format={"type":"json_object"},messages=messages)
            if cfg.thinking == "disabled":
                body["thinking"] = {"type":"disabled"}
            context = dict(course_id=info["course"], scope_id=scope, release_id=info["release_id"],
                snapshot_id=info["snapshot_id"], view=info["view"], stage=stage,
                config_hash=digest(cfg.model_dump(exclude={"budget_cny","account"})),
                prompt_hash=hashlib.sha256(messages[0]["content"].encode()).hexdigest(),
                input_hash=digest(body))
            decision = stable_id("decision", info["course"], context)
            request = stable_id("request", info["course"], [decision,1])
            task=Task(request,None,info["view"],1,info["snapshot_id"],body,digest(body),check,stage,decision)
            plan=Plan(cfg,cfg.account+"."+digest(context)[:32],context,(task,))
            jobs.append(plan.job_id)
            summary=execute(plan,self.root,self.send)
            if summary["status"] != "complete":
                raise ValueError("answer stage incomplete")
            return check(replay(self.root,plan.job_id)[request])

        def shorten(prompt):
            aliases={f"E{i}":row["evidence_id"] for i,row in enumerate(prompt["citations"],1)}
            keys={actual:short for short,actual in aliases.items()}
            payload=dict(prompt,citations=[dict(row,evidence_id=keys[row["evidence_id"]])
                                           for row in prompt["citations"]])
            return payload, aliases, keys

        def answer(prompt):
            user,aliases,_=shorten(prompt)
            return invoke("answer_generation",GENERATE,user,lambda value: generated(aliases,value))

        def validate(prompt, facts):
            user,_,keys=shorten(prompt)
            claims=[dict(text=f["text"],evidence_ids=[keys[e] for e in f["evidence_ids"]]) for f in facts]
            cited={eid for f in claims for eid in f["evidence_ids"]}
            payload=dict(concept=user["concept"],question=user["question"],facts=claims,
                         citations=[r for r in user["citations"] if r["evidence_id"] in cited])
            return invoke("answer_validation",VERIFY,payload,lambda value: verified(len(facts),value))

        return answer, validate, jobs


def configured(data):
    setting = os.environ.get("KG_QA_CONFIG")
    if not setting:
        return None
    data = data.resolve()
    path = (data / setting).resolve()
    if not path.is_relative_to(data):
        raise ValueError("question configuration must be inside the data directory")
    local = read(path)
    releases = local["releases"]
    ledger = (data/local["ledger"]).resolve()
    if (not isinstance(releases,list) or not releases or not all(isinstance(r,str)
            and re.fullmatch(r"release:[a-z0-9_-]+:[0-9a-f]{64}",r) for r in releases)
            or not ledger.is_relative_to(data)):
        raise ValueError("invalid question scope or ledger")
    cfg = Config.model_validate(local["model"])
    return QuestionService(cfg,ledger,online_sender(cfg,key_name="KG_QA_API_KEY"),releases)
