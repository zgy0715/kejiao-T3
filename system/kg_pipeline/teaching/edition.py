"""Generate and independently verify source-local learning facts for one immutable release."""

from collections import defaultdict
from functools import lru_cache, partial
from hashlib import sha256
import json
import re
from typing import Annotated, Literal

from pydantic import Field

from ..contracts import judgment_ids, stable_id, validate_bundle
from ..contracts.base import Model, Text
from ..contracts.learning import FactBlock
from ..graph.judgments import decide, judgment_plan
from ..graph.snapshot import supported
from ..llm import Config, execute, replay
from ..llm.plan import GUARD, Plan, Task, digest
from ..llm.storage import folder, load, records, save
from ..portal.release import read as read_release


POLICY = "teaching-edition-1"
VERSION = "teaching-1"
GENERATE = """你是课程学习讲解的编辑。只用输入 target 指定对象、来源、条件和 evidence 原句，写最多五条简洁且可独立判断的教学事实。每条一个具体结论，学生应能知道含义、方法、条件或实际联系；给出原文编号及其中逐字连续的命中文字。避免照抄口头语、冗余统计、常识补全和无依据的因果解释。公式、数值、变量、条件和方向不得改错。缺少依据可以返回空数组。\n知识点可用 summary、definition、method、step、condition、property、example；关系可用 relation、condition、summary、label，其中 label 是不超过28字的具体连线短语，不能仅写关系类型。关系 target.condition 是已经核验的适用条件，必须保留。句子只要新增或改写事实就将独立校验，勿推断不存在的知识或关系。conditions 只填原文可定位的适用限制，无则空。\n严格 JSON 格式：{"facts":[{"section":"summary","text":"一句可核验的讲解","evidence":[{"id":"E1","highlight":"原文中连续字句"}],"conditions":[]}]}。不要输出 Markdown 或其他字段。"""

Section = Literal["summary", "definition", "method", "step", "condition", "property", "example", "relation", "label"]


class Reference(Model):
    id: Text
    highlight: Text


class DraftFact(Model):
    section: Section
    text: Annotated[Text, Field(max_length=220)]
    evidence: Annotated[list[Reference], Field(min_length=1, max_length=3)]
    conditions: list[Text]


class Draft(Model):
    facts: Annotated[list[DraftFact], Field(max_length=5)]


def eligible_targets(bundle, blocked=()):
    """Only independently explained concepts and own verified relation condition groups qualify."""
    release = bundle["release"]
    course = release["course_id"]
    sources = {r["snapshot_id"]: r["source_kind"] for r in bundle["records"] if r["record_type"] == "Snapshot"}
    chunks = {r["chunk_id"]: r for r in bundle["records"] if r["record_type"] == "Chunk"}
    evidence = {r["evidence_id"]: r for r in bundle["records"] if r["record_type"] == "Evidence" and r["valid"]}
    nodes = {r["id"]: r for r in bundle["nodes"]}
    result = {}

    def add(owner, kind, snapshot, refs, **fields):
        source = sources[snapshot]
        if not refs or any(ref not in evidence or chunks[evidence[ref]["chunk_id"]]["source_kind"] != source for ref in refs):
            raise ValueError("teaching target has incompatible original evidence")
        row = dict(owner_id=owner, kind=kind, source=source, source_snapshot_id=snapshot, **fields,
                   evidence={ref: evidence[ref]["quote"] for ref in sorted(set(refs))})
        key = stable_id("teaching-target", course, [release["release_id"], row])
        result[key] = row

    for cid, card in sorted(bundle["cards"].items()):
        refs = defaultdict(list)
        for block_id in card["blocks"]:
            block = bundle["blocks"][block_id]
            snapshot = block["source_snapshot_id"]
            if (block["kind"] == "quote" and block["status"] == "verified" and block["concept_id"] == cid
                    and nodes[cid]["roles"].get(sources[snapshot]) == "explained"):
                refs[snapshot].extend(block["evidence_ids"])
        for snapshot, ids in sorted(refs.items()):
            add(cid, "concept", snapshot, ids, name=nodes[cid]["names"][sources[snapshot]][0], condition="")
    for edge in bundle["report"]["edges"]:
        if edge["conflicts"] or edge["id"] in blocked:
            continue
        head, kind, tail = edge["key"]
        for source in edge["sources"]:
            for group in source["groups"]:
                name = source["source"]
                add(edge["id"], "relation", source["source_snapshot_id"], group["evidence_ids"],
                    head=nodes[head]["names"][name][0], relation_type=kind, tail=nodes[tail]["names"][name][0],
                    condition=group["condition"])
    return result


def _aliases(target):
    return {f"E{i}": key for i, key in enumerate(target["evidence"], 1)}


def _draft(target, raw):
    aliases = _aliases(target)
    result, seen = [], set()
    for fact in Draft.model_validate(raw).facts:
        if (target["kind"] == "concept" and fact.section in ("relation", "label")
                or target["kind"] == "relation" and fact.section not in ("relation", "label", "condition", "summary")
                or fact.section == "label" and len(fact.text) > 28):
            continue
        refs = []
        for citation in fact.evidence:
            eid = aliases.get(citation.id)
            if not eid or citation.highlight not in target["evidence"][eid] or eid in {r["evidence_id"] for r in refs}:
                break
            refs.append(dict(evidence_id=eid, highlight=citation.highlight))
        if len(refs) != len(fact.evidence) or any(not any(c in target["evidence"][r["evidence_id"]] for r in refs)
                                               for c in fact.conditions):
            continue
        conditions = list(dict.fromkeys([*([target["condition"]] if target["condition"] else []), *fact.conditions]))
        value = dict(section=fact.section, text=fact.text, conditions=conditions, citations=refs)
        key = digest(value)
        if key not in seen:
            result.append(value)
            seen.add(key)
    return result


def _condition_covered(target, candidate):
    """Where an edge has a literal condition, its cited passage must cover that condition."""
    condition = target["condition"]
    if target["kind"] != "relation" or not condition:
        return True
    if not any(condition in quote for quote in target["evidence"].values()):
        return True  # Older normalized conditions still require the independent semantic votes.
    return any(condition in citation["highlight"] for citation in candidate["citations"])


def _context(bundle, cfg):
    release = bundle["release"]
    course = release["course_id"]
    return dict(course_id=course, scope_id=release["scope_id"], release_id=release["release_id"],
                experiment_id=f"experiment:{course}:{cfg.experiment}", group_no=cfg.group, model=cfg.model,
                config_hash=digest(cfg.model_dump(exclude={"account", "budget_cny"})))


def generation_plan(bundle, selected, cfg):
    context = _context(bundle, cfg)
    prompt = GUARD + "\n" + GENERATE
    metadata = dict(context, stage="card_generation", policy_version=POLICY,
                    prompt_hash=sha256(prompt.encode()).hexdigest(), objects=selected)
    common = {k:metadata[k] for k in ("course_id", "scope_id", "experiment_id", "group_no", "model", "config_hash", "policy_version", "prompt_hash")}
    tasks = []
    for key, target in sorted(selected.items()):
        aliases = _aliases(target)
        user = dict(target={k:v for k,v in target.items() if k != "evidence"},
                    evidence={name:target["evidence"][eid] for name,eid in aliases.items()})
        body = dict(model=cfg.model, temperature=cfg.temperature, max_tokens=cfg.max_tokens,
                    response_format={"type":"json_object"}, messages=[{"role":"system","content":prompt},
                         {"role":"user","content":json.dumps(user,ensure_ascii=False,sort_keys=True)}])
        body.update(cfg.thinking_fields())
        decision, requests = judgment_ids(**common, stage="card_generation", object_key=key,
            input_hash=digest([body,context]), evidence_ids=sorted(target["evidence"]), provider=cfg.provider, model_revision=cfg.model_revision)
        tasks.append(Task(requests[0],None,target["source"],1,key,body,digest(body),partial(_draft,target),"card_generation",decision))
    return Plan(cfg,cfg.account+"."+digest(metadata)[:32],metadata,tuple(tasks))


def _completed(plan, root, send, progress=None, workers=1):
    if send is not None:
        summary = execute(plan, root, send, progress=progress, workers=workers)
        if summary["status"] != "complete":
            raise ValueError(f"teaching job incomplete: {plan.job_id}")
    state = load(folder(root,plan.job_id)/"state.json")
    if state["metadata"] != plan.metadata or set(state["requests"]) != {t.request_id for t in plan.tasks}:
        raise ValueError("teaching job does not match the frozen plan")
    replies = replay(root,plan.job_id)
    if replies.keys() != state["requests"].keys():
        raise ValueError("teaching job lacks completed independent responses")
    for task in plan.tasks:
        req = state["requests"][task.request_id]
        if (req["input_hash"] != task.input_hash or req["decision_id"] != task.decision_id
                or req["vote_no"] != task.number or req["stage"] != task.stage
                or req["object_key"] != task.chunk_id or req["config_hash"] != plan.metadata["config_hash"]):
            raise ValueError("teaching request identity differs")
    return replies


def build_edition(data, bundle, selected_ids, config, send=None, *, progress=None, workers=1):
    """Complete paid or offline replay, without moving a publication pointer."""
    if send is not None:
        from ..portal.http import metadata
        targets = eligible_targets(bundle,metadata(bundle,data)["trial_notes"])
    else:
        targets = eligible_targets(bundle)
    ids = sorted(set(selected_ids))
    if not ids or not set(ids) <= targets.keys():
        raise ValueError("select eligible teaching targets")
    selected = {key: targets[key] for key in ids}
    return _build_selected_edition(data, bundle, selected, config, send, progress=progress, workers=workers)


def _build_selected_edition(data, bundle, selected, config, send=None, *, progress=None, workers=1):
    """Generate facts for targets whose eligibility has already been independently established."""
    cfg = config.model_copy(update={"prompt_version":VERSION,"prompt":GENERATE})
    ids = sorted(selected)
    root = data / "runs"
    plan = generation_plan(bundle,selected,cfg)
    raw = _completed(plan,root,send,progress,workers)
    candidates, objects = {}, defaultdict(dict)
    course = bundle["release"]["course_id"]
    for task in plan.tasks:
        target = selected[task.chunk_id]
        for fact in task.validate(raw[task.request_id]):
            fid = stable_id("block",course,[task.chunk_id,fact])
            candidates[fid] = dict(fact, target_id=task.chunk_id)
            claims = {k:v for k,v in target.items() if k not in ("evidence",)}
            claims.update(claim=fact["text"],section=fact["section"],conditions=fact["conditions"],
                          highlights=[r["highlight"] for r in fact["citations"]])
            objects[target["source"]][fid] = dict(target=claims,
                evidence={r["evidence_id"]:target["evidence"][r["evidence_id"]] for r in fact["citations"]})
    decisions, jobs = {}, []
    context = _context(bundle,cfg) | {"generation_job":plan.job_id}
    for source, claims in sorted(objects.items()):
        judge = judgment_plan(cfg,context,source,"fact",claims,POLICY)
        _completed(judge,root,send,progress,workers)
        result = decide(judge,root)
        validate_bundle(records(root,judge.job_id) + result)
        jobs.append(judge.job_id)
        decisions.update({row["target_id"]:row for row in result})
    facts, scope_rejections = [], []
    for fid, candidate in candidates.items():
        target = selected[candidate["target_id"]]
        decision = decisions[fid]
        refs = [r["evidence_id"] for r in candidate["citations"]]
        if len(decision["votes"]) != 3 or not set(refs) <= supported(decision):
            continue
        if not _condition_covered(target, candidate):
            scope_rejections.append(dict(fact_id=fid, target_id=candidate["target_id"],
                                         reason="relation_condition_outside_highlight"))
            continue
        block = dict(block_id=fid, source_snapshot_id=target["source_snapshot_id"],kind="fact",
                     text=candidate["text"],conditions=candidate["conditions"],evidence_ids=refs,
                     decision_ids=[decision["decision_id"]],status="verified")
        if target["kind"] == "concept":
            block = FactBlock.model_validate(dict(block,record_type="FactBlock",schema_version="1.0",
                         course_id=course,concept_id=target["owner_id"],demo_id=None)).model_dump()
        else:
            block = dict(block,record_type="RelationTeachingFact",relation_id=target["owner_id"],condition=target["condition"])
        facts.append(dict(candidate,fact_id=fid,owner_id=target["owner_id"],source=target["source"],
                          condition=target["condition"],block=block))
    edition = dict(version=POLICY,release_id=bundle["release"]["release_id"],
                   config=cfg.model_dump(exclude={"budget_cny"}),selected_targets=ids,generation_job=plan.job_id,
                   verification_jobs=jobs,candidate_count=len(candidates),decisions=decisions,
                   scope_rejections=scope_rejections,facts=facts)
    return edition | {"teaching_id": stable_id("teaching",course,edition)}


def publish_edition(data, bundle, edition):
    from ..portal.http import metadata
    if not set(edition["selected_targets"]) <= eligible_targets(bundle,metadata(bundle,data)["trial_notes"]).keys():
        raise ValueError("published teaching target is pending review")
    checked = build_edition(data,bundle,edition["selected_targets"],Config.model_validate(edition["config"]))
    if checked != edition:
        raise ValueError("teaching edition does not match the verified receipts")
    folder_path = data / "teaching"
    folder_path.mkdir(parents=True,exist_ok=True)
    path = folder_path / (edition["teaching_id"].split(":")[-1][:32]+".json")
    if path.exists() and load(path) != edition:
        raise ValueError("teaching edition collision")
    if not path.exists():
        save(path,edition)
    save(folder_path/("current-"+edition["release_id"].split(":")[-1][:32]+".json"),edition["teaching_id"])


@lru_cache(maxsize=16)
def _read_checked(data, rid, tid, stamp):
    bundle = read_release(data/"releases",rid)
    edition = load(data/"teaching"/(tid.split(":")[-1][:32]+".json"))
    if edition["teaching_id"] != tid or edition["release_id"] != rid:
        raise ValueError("teaching release identity differs")
    checked = build_edition(data,bundle,edition["selected_targets"],Config.model_validate(edition["config"]))
    if checked != edition:
        raise ValueError("changed teaching edition")
    return checked


def read_edition(data, rid):
    pointer = data/"teaching"/("current-"+rid.split(":")[-1][:32]+".json")
    if not pointer.exists():
        return None
    tid = load(pointer)
    if not isinstance(tid,str) or not re.fullmatch(r"teaching:[a-z0-9_-]+:[0-9a-f]{64}",tid):
        raise ValueError("invalid teaching edition pointer")
    path = data/"teaching"/(tid.split(":")[-1][:32]+".json")
    stat = path.stat()
    return _read_checked(data,rid,tid,(stat.st_mtime_ns,stat.st_size))
