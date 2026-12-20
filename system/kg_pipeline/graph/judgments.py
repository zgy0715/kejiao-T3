"""Independent, source-local adjudications. Nothing here reuses an extraction vote."""

from functools import partial
import hashlib
import json

from ..contracts import judgment_ids
from ..contracts.base import Model, Text
from ..llm import replay
from ..llm.engine import ProviderError
from ..llm.plan import GUARD, Plan, Task, digest
from .extraction import RULES

POLICY = "source-1"
TASKS = {
    "synonym": "核对两个名称在各自原句中是否同义且粒度相同。上下位不同义。输出 same、different 或 uncertain。同义必须引用双方。",
    "explanation": "判断原句是否独立讲清指定概念是什么、怎么做或为何成立。仅提名、属性、孤立步骤或对象不明均不足。核对必要条件和归名依据。",
    "relation": "核对两端身份、类型、方向及所给适用条件。只认原文，不能用候选说明作证。" + RULES,
}


class Answer(Model):
    verdict: Text
    evidence_ids: list[Text]
    reason: Text


def check_vote(stage, refs, data):
    vote = Answer.model_validate(data)
    labels = ({"same", "different", "uncertain"} if stage == "synonym"
              else {"support", "contradict", "insufficient"})
    ids = set(vote.evidence_ids)
    if vote.verdict not in labels:
        raise ProviderError("invalid_verdict")
    if (len(ids) != len(vote.evidence_ids) or not ids <= refs
            or (vote.verdict in {"support", "contradict", "different", "same"} and not ids)
            or (vote.verdict == "same" and ids != refs)):
        raise ProviderError("invalid_citation")


def judgments(base, source, stage, objects, version):
    return judgment_plan(base.config, base.metadata, source, stage, objects, version)


def judgment_plan(cfg, context, source, stage, objects, version):
    prompt = GUARD + "\n" + TASKS[stage]
    if stage != "synonym":
        prompt += "判定为 support、contradict 或 insufficient。只列真正支持该判定的原句编号，排除无关引文。"
    prompt += '只输出 JSON {"verdict":"标签","reason":"简短依据","evidence_ids":["所给原句ID"]}。'
    metadata = dict(context, source_kind=source, stage=stage, version=version,
                    prompt_hash=hashlib.sha256(prompt.encode()).hexdigest(),
                    policy_version=POLICY, objects=objects)
    common = {k: metadata[k] for k in ("course_id", "scope_id", "experiment_id", "group_no",
                                       "prompt_hash", "config_hash", "model", "policy_version")}
    tasks = []
    for key, data in sorted(objects.items()):
        body = dict(model=cfg.model, temperature=cfg.temperature, max_tokens=cfg.max_tokens,
                    response_format={"type": "json_object"}, messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False, sort_keys=True)}])
        if cfg.thinking == "disabled":
            body["thinking"] = {"type": "disabled"}
        refs = sorted(data["evidence"])
        decision, requests = judgment_ids(**common, stage=stage, object_key=key,
            input_hash=digest([body, source, version, context]), evidence_ids=refs,
            provider=cfg.provider, model_revision=cfg.model_revision)
        for number, request in enumerate(requests, 1):
            tasks.append(Task(request, None, source, number, key, body, digest(body),
                              partial(check_vote, stage, set(refs)), stage, decision))
    return Plan(cfg, cfg.account + "." + digest(metadata)[:32], metadata, tuple(tasks))


def decide(plan, root):
    meta = plan.metadata
    results = replay(root, plan.job_id)
    decisions = []
    for i in range(0, len(plan.tasks), 3):
        group = plan.tasks[i:i+3]
        first = group[0]
        data = meta["objects"][first.chunk_id]
        votes = []
        for task in group:
            if task.request_id in results:
                answer = results[task.request_id]
                task.validate(answer)
                votes.append(dict(answer, request_id=task.request_id))
        labels = [v["verdict"] for v in votes]
        verdict = None
        if len(labels) == 3:
            if first.stage == "synonym":
                verdict = ("different" if "different" in labels else
                           "same" if labels.count("same") >= 2 else "uncertain")
            else:
                verdict = ("conflict" if "contradict" in labels else
                           "support" if labels.count("support") >= 2 else "insufficient")
        decisions.append(dict(record_type="Decision", schema_version="1.0", course_id=meta["course_id"],
            decision_id=first.decision_id, stage=first.stage, scope_id=meta["scope_id"],
            target_id=first.chunk_id, input_refs=sorted(data["evidence"]), evidence_hash=digest(data),
            policy_version=POLICY, request_ids=[t.request_id for t in group], votes=votes,
            verdict=verdict, reason=", ".join(labels) if verdict else "missing votes"))
    return decisions
