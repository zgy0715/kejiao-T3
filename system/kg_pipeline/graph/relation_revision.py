"""Formal source-local amendment of independently extracted relation candidates."""

from ..contracts import stable_id
from ..llm.plan import digest
from .snapshot import supported
from .structured import stable_object_context


def rounds(rows):
    return sorted({row["run_id"] for row in rows})


def review_object(target, rows, evidence, entries):
    refs = {row["evidence_id"] for row in rows}
    obj = dict(target=target, evidence={eid: evidence[eid]["quote"] for eid in sorted(refs)})
    context = stable_object_context(rows, entries)
    if context:
        obj["structured_evidence"] = context
    return obj


def prepare(course, source, grouped, specs, names, evidence, entries):
    candidates, objects = {}, {}
    for spec in specs:
        if set(spec) != {"key", "chunks", "condition"} or not isinstance(spec["condition"], str):
            raise ValueError("invalid formal relation revision")
        key, chunks, condition = tuple(spec["key"]), set(spec["chunks"]), spec["condition"]
        if len(key) != 3 or not chunks or len(chunks) != len(spec["chunks"]) or key not in grouped:
            raise ValueError("unknown formal relation candidate")
        rows = [r for r in grouped[key] if r["chunk_id"] in chunks]
        if {r["chunk_id"] for r in rows} != chunks or len(rounds(rows)) < 2:
            raise ValueError("revision requires at least two independently extracted rounds")
        target = stable_id("group", course, ["relation-revision-1", source, key, sorted(chunks), condition])
        if target in candidates:
            raise ValueError("duplicate formal relation revision")
        candidates[target] = (key, condition, [])
        for raw_condition in sorted({r["condition"] for r in rows}):
            selected = [r for r in rows if r["condition"] == raw_condition]
            if condition and any(condition not in evidence[r["evidence_id"]]["quote"] for r in selected):
                raise ValueError("revised condition must occur in every original quotation")
            if condition == raw_condition:
                candidates[target][2].append((None, selected))
                continue
            identifier = stable_id("group", course, [target, "condition-equivalence", raw_condition])
            claim = (
                f"关于原文中{sorted(names[key[0]])}与{sorted(names[key[2]])}的{key[1]}关系，"
                f"原抽取限定为{raw_condition!r}，修订限定为{condition!r}。"
                "两者在当前原文中表达相同的实际适用范围。空限定表示没有独立于概念定义的额外限制。"
                "若原限定只是概念定义、固有性质或关系断言本身，可以不另作限定；"
                "若省掉了真实的适用前提、数学条件、对象限制或不能独立确定范围，则不能支持。"
            )
            obj = review_object(dict(claim=claim, head=sorted(names[key[0]]), relation_type=key[1],
                                     tail=sorted(names[key[2]]), original_condition=raw_condition,
                                     proposed_condition=condition), selected, evidence, entries)
            objects[identifier] = obj
            candidates[target][2].append((identifier, selected))
    return candidates, objects


def qualify(candidates, objects, decisions):
    if set(objects) != set(decisions):
        raise ValueError("missing condition equivalence judgments")
    for target, obj in objects.items():
        d = decisions[target]
        labels = [v["verdict"] for v in d["votes"]]
        refs = set(obj["evidence"])
        verdict = "conflict" if "contradict" in labels else "support" if labels.count("support") >= 2 else "insufficient"
        if (d["stage"] != "fact" or d["target_id"] != target or d["policy_version"] != "teaching-fact-1"
                or len(labels) != 3 or set(labels) - {"support", "contradict", "insufficient"} or d["verdict"] != verdict
                or d["evidence_hash"] != digest(obj) or set(d["input_refs"]) != refs
                or any(not set(v["evidence_ids"]) <= refs or len(set(v["evidence_ids"])) != len(v["evidence_ids"])
                       or v["verdict"] in ("support", "contradict") and not v["evidence_ids"] for v in d["votes"])):
            raise ValueError("invalid condition equivalence decision")
    result = {}
    for target, (key, condition, parts) in candidates.items():
        rows = [r for identifier, selected in parts for r in selected
                if identifier is None or r["evidence_id"] in supported(decisions[identifier])]
        if len(rounds(rows)) >= 2:
            result[target] = key, condition, rows
    return result
