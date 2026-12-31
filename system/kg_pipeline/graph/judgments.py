"""Independent, source-local adjudications. Nothing here reuses an extraction vote."""

from functools import partial
import hashlib
import json

from ..contracts import judgment_ids
from ..contracts.base import Model, Text
from ..llm import replay
from ..llm.engine import ProviderError
from ..llm.plan import GUARD, Plan, Task, digest
from .extraction import (COMPACT_VERSIONS, COMPLETION_VERSIONS, COURSE_MAPPING_VERSIONS, NUMBERED_VERSIONS,
                         STRUCTURED_VERSIONS, RULES)

POLICY = "source-1"
STRUCTURED_POLICY = "source-2"
TASKS = {
    "synonym": "核对两个名称在各自原句中是否同义且粒度相同。上下位不同义。输出 same、different 或 uncertain。同义必须引用双方。",
    "explanation": "判断原句是否独立讲清指定概念是什么、怎么做或为何成立。仅提名、属性、孤立步骤或对象不明均不足。核对必要条件和归名依据。",
    "relation": "核对两端身份、类型、方向及所给适用条件。只认原文，不能用候选说明作证。" + RULES,
    "fact": "独立核对当前单条教学陈述。只根据本次给出的原句判断对象身份、实际含义、步骤、条件、数量及方向；若涉及关系，还须直接支持该边及具体限定条件。缺少必要前提、仅提名、夸大意义、错误推断、原文转写歧义均不能支持。允许原句有口语或措辞差异，但语义和限定必须一致。只引用完整支持本条陈述的原句，不从其他学习卡、常识或另一来源补证。",
}

RELATION_ROLES = {
    "contains": ("上位类别或整体", "下位类别或实际组成"),
    "applied_in": ("被使用的方法、概念或结构", "实际使用它的场景、对象或算法"),
    "prerequisite": ("必须先学习的概念", "依赖该学习前提的概念"),
    "contrasts": ("同一比较维度的一端", "同一比较维度的另一端"),
}


def relation_roles(target):
    left, right = RELATION_ROLES[target["type"]]
    return [{"role": left, "names": target["head"]}, {"role": right, "names": target["tail"]}]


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
    return vote.model_dump()


def short_vote(stage, aliases, data):
    checked = check_vote(stage, set(aliases), data)
    checked["evidence_ids"] = [aliases[k] for k in checked["evidence_ids"]]
    return checked


def short_input(data, refs):
    aliases = {f"E{i}": ref for i, ref in enumerate(refs, 1)}
    keys = {ref: code for code, ref in aliases.items()}
    target = data["target"]
    if "pair" in target:
        target = dict(target, pair=[dict(x, evidence_id=keys[x["evidence_id"]]) for x in target["pair"]])
    body = dict(target=target, evidence={k:data["evidence"][v] for k,v in aliases.items()})
    if "structured_evidence" in data:
        body["structured_evidence"] = {keys[eid]: [
            {k: proof[k] for k in ("kind", "object_id", "representation")} for proof in proofs]
            for eid, proofs in data["structured_evidence"].items()}
    return body, aliases


def judgments(base, source, stage, objects, version, *, relation_prompt="original"):
    return judgment_plan(base.config, base.metadata, source, stage, objects, version,
                         relation_prompt=relation_prompt)


def judgment_plan(cfg, context, source, stage, objects, version, *, relation_prompt="original"):
    if relation_prompt not in {"original", "direction-2", "direction-3", "direction-4", "direction-5", "direction-6", "direction-7"}:
        raise ValueError("unknown relation prompt")
    prompt = GUARD + "\n" + TASKS[stage]
    short = cfg.prompt_version in NUMBERED_VERSIONS or stage == "fact"
    if short:
        prompt += "原句编号限本次 evidence 中的键（如 E1）。依据不足时用空数组。"
        if stage == "relation" and relation_prompt not in {"direction-3", "direction-4", "direction-5", "direction-6", "direction-7"}:
            prompt += "同义或翻译不是包含；操作对象、输入、输出、结果或属性不是使用场景。不要基于常识补全。"
    if stage == "relation" and relation_prompt == "direction-2":
        prompt += (
            "先独立复述原句断言，再逐项核对候选 head、type、tail、condition。"
            "contains 仅接受 head 是大类而 tail 是其子类，或 head 是整体而 tail 是其结构组成。"
            "如原句说甲是乙的一种、特例或特殊情况，仅能证明乙 contains 甲。若给出相反方向，判 contradict。"
            "某对象的属性、指标、数值范围、约束、术语释义和别名均不能证明结构组成，缺少其他依据判 insufficient。"
            "不得自行调换候选两端、替换类型或省略条件后判 support。"
        )
    if stage == "relation" and relation_prompt in {"direction-3", "direction-4", "direction-5"}:
        prompt += (
            "contains 方向从大类到子类、整体到组成、教学主题到明确子主题。"
            "若原句说甲是乙的子类，只能证明乙 contains 甲，相反方向判 contradict。"
            "属性、数值范围、步骤和别名不能证明包含。"
            "applied_in 从方法或概念指向明确应用对象或场景。可复用的数据结构可以是方法操作的对象；"
            "原文说明在该结构实现方法、或使用方法解决明确问题时可以支持。"
            "仅输入变量、单个数值、结果、属性、必要条件或一般相关不足以成立。"
            "逐个核对给出的两端、类型和条件，不可补充原文没有的条件。"
            "若相邻原句共同确定被指代的概念，可以用这些连续原句证明关系。"
        )
    if stage == "relation" and relation_prompt in {"direction-4", "direction-5"}:
        prompt += ("对于结构定义，若原文以整体为定义对象，明确列举该结构的实际子部分及其存在条件，"
                   "或说明该子部分递归具有同一结构，contains 可由这种完整定义支持，无需出现字面'包含'。"
                   "若子部分只在非空等条件下存在，必须核对候选原样保留相应条件。"
                   "同一种结构定义中对不同组成部分采用同一判断标准。仅描述属性、比较指标、变量或两个独立对象仍不足。")
    if stage == "relation" and relation_prompt == "direction-5":
        prompt += ("判断分类中的方向时，‘甲是乙’的明确下位类别、‘满足某性质的乙称为甲’只支持乙 contains 甲；"
                   "关系候选反向时判 contradict，不得把类别与整体颠倒。"
                   "若原文明示算法使用某可复用数据结构来处理记录，或通过比较、定位等操作实际在该结构执行，"
                   "则该方法 applied_in 数据结构有充分用途依据，适用的有序等限制应保留。"
                   "原文只列出数据结构作为前提而没有使用过程时才判 insufficient。"
                   "‘甲算法基于乙结构’或‘甲算法用乙方法’支持乙 applied_in 甲。"
                   "只接受原句直接支持的真实类型和方向，不推知教学先修或跨源知识。")
    if stage == "relation" and relation_prompt in {"direction-6", "direction-7"}:
        prompt = GUARD + "\n" + (
            "核对给出的有向知识关系。candidate_roles 按起点、终点顺序固定写明两端的实际角色和名称。"
            "它只是待判断的候选，不是证据。逐一核对 evidence 原句中两端的语义角色；不要根据名称出现顺序推断方向。"
            "例如类别定义‘某性质的甲称为乙’支持甲为上位类、乙为下位类；若原文支持候选角色，判 support；"
            "只有原文明确支持相反角色、否定关系或否定条件才判 contradict。"
            "结构定义中真实组成及其存在条件可以支持 contains；字段、属性、别名、数值和步骤不足。"
            "应用关系须有原文明确的使用方法、实际处理对象或实现依据；‘方法只可对某类数据结构进行’直接说明限定的操作对象，"
            "‘某算法基于另一结构实现’说明该结构被算法使用。一般先修条件或单纯共现不足。"
            "对口语完整肯定断言后的‘对吧、对不对’结合原句判断；真正未回答的提问或假设不支持。"
            "限定条件必须有原文依据并且语义一致，明确的额外适用限制不得遗漏。定义性质和用途陈述本身不等于额外限制。"
            "只使用本次连续原文；不要依赖常识、其他来源、候选角色或其他关系补证。"
            "最终核对 reason 与 verdict 一致：若 reason 说明两个角色与候选一致，不得输出 contradict；"
            "若 reason 说明候选角色颠倒，不得输出 support。原句编号限本次 evidence 的键。"
        )
        if relation_prompt == "direction-7":
            prompt += ("若原文以某数据结构为明确对象，描述其内部结点的编号规则，并明确某种子结点在给定边界下存在、"
                       "属于结构内部且给出其位置，则这是带限定条件的真实组成关系。"
                       "仍须逐字检查原文的存在条件，不把只描述数值、孤立公式或外部对象的句子当作组成。"
                       "对分类定义，定义子类的固有性质不必另列为上位类包含该子类的额外适用条件。"
                       "若原文另有真实额外限制而候选遗漏，仍不能支持。")
    if cfg.prompt_version in COURSE_MAPPING_VERSIONS and stage == "explanation":
        prompt += (
            "可由连续的标题、正文和例子共同独立解释可复用概念。"
            "如果原句说明完整定义、关键特征的意义或可复用方法，可支持；"
            "一次运算结果、临时变量、孤立属性或仅列出名字不足。"
            "选择每一条自身足以说明的引文编号，多个等价或重叠的合格证据均应列出。"
        )
    if stage == "synonym" and source == "course":
        prompt += "同一门课程的名称可能来自课件或字幕。只依据两段原句判断名称身份，不能把两个不同粒度的概念合并。"
    if stage != "synonym":
        prompt += "判定为 support、contradict 或 insufficient。只列真正支持该判定的原句编号，排除无关引文。"
    if cfg.prompt_version in STRUCTURED_VERSIONS and stage != "synonym":
        prompt += ("structured_evidence 是原句编号关联的同源对象表示。"
                   "核对原句与对象的共同依据，不能将对象中的代码变量或物理连线自行当成概念关系。"
                   "保留原句所限定的条件，不能省略或自行增加。")
    if cfg.prompt_version in COMPLETION_VERSIONS and stage == "relation":
        prompt += ("condition 为空只表示原文未说明条件，不可解读为无条件成立。"
                   "判定该条件是否确实适用于当前两端关系；例题筛选值、结果、关系用途本身不是通用适用条件。"
                   "显式否定、不适用或相反方向判 contradict；仅有对象共现、箭头及假设而无明确肯定关系判 insufficient。"
                   "不能以同片段其他关系或同义概念补足本条原文的缺失。")
    if cfg.prompt_version in COMPACT_VERSIONS and stage == "relation":
        prompt += ("原文中的分类引导语与具体类别、结构定义与实际组成部分可共同提供依据。"
                   "若相邻句包含明确的方法名称、被指代对象及其使用场景，须按照完整连续区间判断。"
                   "仅列出术语、同义名称、语法形式、单方属性或操作结果仍不足。")
    prompt += '只输出 JSON {"verdict":"标签","reason":"简短依据","evidence_ids":["所给原句ID"]}。'
    metadata = dict(context, source_kind=source, stage=stage, version=version,
                    prompt_hash=hashlib.sha256(prompt.encode()).hexdigest(),
                    policy_version="teaching-fact-1" if stage == "fact" else
                    STRUCTURED_POLICY if cfg.prompt_version in STRUCTURED_VERSIONS else POLICY, objects=objects)
    common = {k: metadata[k] for k in ("course_id", "scope_id", "experiment_id", "group_no",
                                       "prompt_hash", "config_hash", "model", "policy_version")}
    tasks = []
    request_context = digest(context) if cfg.prompt_version in COMPLETION_VERSIONS or stage == "fact" else context
    if cfg.prompt_version in COMPLETION_VERSIONS or stage == "fact":
        metadata["context_binding"] = "digest-1"
    for key, data in sorted(objects.items()):
        refs = sorted(data["evidence"])
        validate = partial(check_vote, stage, set(refs))
        if short:
            data, aliases = short_input(data, refs)
            validate = partial(short_vote, stage, aliases)
        if stage == "relation" and relation_prompt in {"direction-6", "direction-7"}:
            data = dict(data, candidate_roles=relation_roles(data["target"]))
        body = dict(model=cfg.model, temperature=cfg.temperature, max_tokens=cfg.max_tokens,
                    response_format={"type": "json_object"}, messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": json.dumps(data, ensure_ascii=False, sort_keys=True)}])
        body.update(cfg.thinking_fields())
        decision, requests = judgment_ids(**common, stage=stage, object_key=key,
            input_hash=digest([body, source, version, request_context]), evidence_ids=refs,
            provider=cfg.provider, model_revision=cfg.model_revision)
        for number, request in enumerate(requests, 1):
            tasks.append(Task(request, None, source, number, key, body, digest(body),
                              validate, stage, decision))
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
                answer = task.validate(results[task.request_id])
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
            policy_version=meta["policy_version"], request_ids=[t.request_id for t in group], votes=votes,
            verdict=verdict, reason=", ".join(labels) if verdict else "missing votes"))
    return decisions
