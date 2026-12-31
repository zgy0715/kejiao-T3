"""Resolve opposite-direction course bridge candidates using separate source-local judgments."""

from collections import Counter, defaultdict
from functools import partial
from hashlib import sha256
import json
from typing import Literal

from ..contracts import judgment_ids, stable_id, validate_bundle
from ..contracts.base import Model, Text
from ..graph.judgments import decide
from ..graph.snapshot import supported
from ..llm import Config, records
from ..llm.engine import ProviderError
from ..llm.plan import GUARD, Plan, Task, digest
from ..llm.storage import load, save
from ..teaching.edition import _build_selected_edition, _completed


PROMPT = GUARD + "\n" + (
    "这是双向关系裁决。输入只给两个按固定顺序列出的概念、关系类型、待核对条件及同一来源原文，"
    "没有优先候选。先独立判断原文赋予哪个概念起点角色，哪个是终点角色。"
    "contains：起点是上位类别或整体，终点是下位类别或真实组成。若甲是乙的一种、甲是具备额外性质或约束的乙，"
    "则乙是上位类别、甲是下位类别；即使口语说‘甲就是乙，只不过甲具有额外要求’，仍须区分两者范围。"
    "applied_in：起点是被使用的方法或结构，终点是实际使用场景或算法。"
    "prerequisite：起点是必须先掌握的知识，终点是依赖该前提的知识。"
    "若原文只说明同义、共现、属性、无法确定方向或不支持给定条件，选 insufficient。"
    "输出 first_to_second 表示第一个概念是起点、第二个是终点，second_to_first 表示相反方向。"
    "只根据 evidence 原文，不能依赖术语出现次序、外部知识或对两个概念的偏好。"
    "输出 JSON {\"direction\":\"first_to_second|second_to_first|insufficient\",\"evidence_ids\":[\"E1\"],\"reason\":\"原文依据\"}。"
)


class DirectionAnswer(Model):
    direction: Literal["first_to_second", "second_to_first", "insufficient"]
    evidence_ids: list[Text]
    reason: Text


def _direction_vote(aliases, expected, raw):
    answer = DirectionAnswer.model_validate(raw)
    refs = set(answer.evidence_ids)
    if (len(refs) != len(answer.evidence_ids) or not refs <= aliases.keys()
            or answer.direction != "insufficient" and not refs):
        raise ProviderError("invalid_citation")
    verdict = "insufficient" if answer.direction == "insufficient" else "support" if answer.direction == expected else "contradict"
    return dict(verdict=verdict, evidence_ids=[aliases[ref] for ref in answer.evidence_ids], reason=answer.reason)


def _comparison_plan(config, context, source, objects, version):
    metadata = dict(context, source_kind=source, stage="relation", version=version,
                    prompt_hash=sha256(PROMPT.encode()).hexdigest(), policy_version="source-2",
                    context_binding="digest-1", objects=objects)
    common = {k: metadata[k] for k in ("course_id", "scope_id", "experiment_id", "group_no",
                                      "prompt_hash", "config_hash", "model", "policy_version")}
    tasks = []
    for key, row in sorted(objects.items()):
        refs = sorted(row["evidence"])
        aliases = {f"E{i}": eid for i, eid in enumerate(refs, 1)}
        target = row["target"]
        first, second = sorted((target["head"], target["tail"]))
        expected = "first_to_second" if first == target["head"] else "second_to_first"
        neutral = dict(first=first, second=second, type=target["type"], condition=target["condition"])
        payload = dict(target=neutral, evidence={ref: row["evidence"][eid] for ref, eid in aliases.items()})
        body = dict(model=config.model, temperature=config.temperature, max_tokens=config.max_tokens,
                    response_format={"type": "json_object"}, messages=[{"role": "system", "content": PROMPT},
                    {"role": "user", "content": json.dumps(payload, ensure_ascii=False, sort_keys=True)}])
        body.update(config.thinking_fields())
        decision, requests = judgment_ids(**common, stage="relation", object_key=key,
            input_hash=digest([body, source, version, digest(context)]), evidence_ids=refs,
            provider=config.provider, model_revision=config.model_revision)
        for number, request in enumerate(requests, 1):
            tasks.append(Task(request, None, source, number, key, body, digest(body),
                              partial(_direction_vote, aliases, expected), "relation", decision))
    return Plan(config, config.account + "." + digest(metadata)[:32], metadata, tuple(tasks))


def review_plans(bundle, relation_id, config):
    release = bundle["release"]
    if release["purpose"] != "learning":
        raise ValueError("course direction review requires a learning release")
    course = release["course_id"]
    edges = bundle["report"]["edges"]
    edge = next((e for e in edges if e["id"] == relation_id), None)
    if edge is None or edge["conflicts"] != ["opposite_direction"]:
        raise ValueError("only an explicit opposite-direction conflict can be adjudicated here")
    head, kind, tail = edge["key"]
    reversed_edges = [e for e in edges if e["key"] == [tail, kind, head]]
    if len(reversed_edges) != 1 or reversed_edges[0]["conflicts"] != ["opposite_direction"]:
        raise ValueError("missing opposite-direction candidate")
    nodes = {row["id"]: row for row in bundle["nodes"]}
    snapshots = {r["snapshot_id"]: r["source_kind"] for r in bundle["records"] if r["record_type"] == "Snapshot"}
    chunks = {r["chunk_id"]: r["source_kind"] for r in bundle["records"] if r["record_type"] == "Chunk"}
    evidence = {r["evidence_id"]: r for r in bundle["records"] if r["record_type"] == "Evidence" and r["valid"]}
    groups = {}
    objects = defaultdict(dict)
    for candidate in [edge, *reversed_edges]:
        h, kind, t = candidate["key"]
        for source in candidate["sources"]:
            name, snapshot = source["source"], source["source_snapshot_id"]
            if snapshots[snapshot] != name or len(set(source["present_in_runs"])) < 2:
                raise ValueError("invalid original relation extraction provenance")
            for group in source["groups"]:
                refs = sorted(set(group["evidence_ids"]))
                if not refs or any(chunks[evidence[eid]["chunk_id"]] != name for eid in refs):
                    raise ValueError("cross-source or missing original direction evidence")
                key = digest([release["release_id"], candidate["id"], snapshot, group["condition"], refs])
                if key in groups:
                    raise ValueError("duplicate direction evidence group")
                quote = {eid: evidence[eid]["quote"] for eid in refs}
                target = dict(head=nodes[h]["names"][name], type=kind, tail=nodes[t]["names"][name],
                              condition=group["condition"])
                groups[key] = dict(owner_id=candidate["id"], kind="relation", source=name,
                                   source_snapshot_id=snapshot, head=target["head"][0], tail=target["tail"][0],
                                   relation_type=kind, condition=group["condition"], evidence=quote)
                objects[name][key] = dict(target=target, evidence=quote)
    version = digest([release["release_id"], relation_id, groups])
    context = dict(course_id=course, scope_id=stable_id("scope", course, ["course-direction-review-2", version]),
                   dataset_version=version[:24], experiment_id=f"experiment:{course}:{config.experiment}",
                   group_no=config.group, model=config.model,
                   config_hash=digest(config.model_dump(exclude={"account", "budget_cny"})))
    plans = [_comparison_plan(config, context, source, rows, version)
             for source, rows in sorted(objects.items())]
    return plans, groups


def resolve_review(bundle, relation_id, config, root):
    plans, groups = review_plans(bundle, relation_id, config)
    approved = set()
    selected = {}
    for plan in plans:
        try:
            _completed(plan, root, None)
        except FileNotFoundError as exc:
            raise ValueError("direction review requires all three independent results") from exc
        decisions = decide(plan, root)
        validate_bundle(records(root, plan.job_id) + decisions)
        for decision in decisions:
            target = groups[decision["target_id"]]
            if target["owner_id"] != relation_id:
                votes = decision["votes"]
                labels = [v["verdict"] for v in votes]
                citations = Counter(eid for v in votes if v["verdict"] == "contradict" for eid in v["evidence_ids"])
                if len(votes) != 3 or labels.count("contradict") < 2 or "support" in labels or not any(n >= 2 for n in citations.values()):
                    raise ValueError("opposite direction remains unresolved after independent review")
                continue
            refs = supported(decision)
            if not refs:
                continue
            row = dict(target, evidence={eid: target["evidence"][eid] for eid in sorted(refs)})
            approved.update((row["source"], row["condition"], eid) for eid in refs)
            key = stable_id("teaching-target", bundle["release"]["course_id"], [bundle["release"]["release_id"], row])
            selected[key] = row
    if not approved:
        raise ValueError("proposed direction lacks verified source-local evidence")
    return approved, selected


def _path(data, bundle, relation_id):
    return data / "indexes" / ("course-direction-" + digest([bundle["release"]["release_id"], relation_id]) + ".json")


def review_and_teach(data, bundle, relation_id, config, teaching_config, send, *, progress=None, workers=1):
    path = _path(data, bundle, relation_id)
    if path.is_file():
        return reviewed_direction(data, bundle, relation_id)
    plans, _ = review_plans(bundle, relation_id, config)
    root = data / "runs"
    for plan in plans:
        _completed(plan, root, send, progress, workers)
    approved, targets = resolve_review(bundle, relation_id, config, root)
    teaching = _build_selected_edition(data, bundle, targets, teaching_config, send, progress=progress, workers=workers)
    if not any(f["section"] != "label" for f in teaching["facts"]):
        raise ValueError("adjudicated relation has no independently verified teaching explanation")
    path.parent.mkdir(parents=True, exist_ok=True)
    save(path, dict(version="course-direction-review-2", config=config.model_dump(),
                    teaching_config=teaching_config.model_dump(), jobs=[p.job_id for p in plans], teaching=teaching))
    return approved, teaching["facts"]


def reviewed_direction(data, bundle, relation_id):
    path = _path(data, bundle, relation_id)
    if not path.is_file():
        return None
    receipt = load(path)
    if receipt["version"] != "course-direction-review-2":
        raise ValueError("unknown course direction review version")
    config = Config.model_validate(receipt["config"])
    plans, _ = review_plans(bundle, relation_id, config)
    if [p.job_id for p in plans] != receipt["jobs"]:
        raise ValueError("changed course direction review plan")
    approved, targets = resolve_review(bundle, relation_id, config, data / "runs")
    teaching = _build_selected_edition(data, bundle, targets, Config.model_validate(receipt["teaching_config"]))
    if teaching != receipt["teaching"] or not any(f["section"] != "label" for f in teaching["facts"]):
        raise ValueError("changed direction teaching edition")
    return approved, teaching["facts"]
