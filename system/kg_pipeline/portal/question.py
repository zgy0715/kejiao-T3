"""Scoped retrieval is always available. Generation and verification are opt-in."""

from copy import deepcopy
from math import isfinite

from flask import abort

from .query import evidence


COMPARE = ("对比", "区别", "比较", "不同", "联系", "相比")
INTENTS = {
    "definition": ("是什么", "什么是", "定义", "含义"),
    "condition": ("条件", "前提", "限制", "适用"),
    "method": ("如何", "怎样", "怎么", "步骤", "过程", "方法"),
    "property": ("性质", "特点", "特征"),
    "example": ("例子", "举例", "原例"),
}


def named_nodes(nodes, question):
    text = question.casefold()
    aliases = {}
    for node in nodes:
        for name in node["names"]:
            if len(name) >= 2:
                aliases.setdefault(name.casefold(), {})[node["id"]] = node
    spans, found = [], {}
    for alias in sorted(aliases, key=lambda name: (-len(name), name)):
        start = text.find(alias)
        if start < 0 or len(aliases[alias]) != 1 or any(start < b and a < start + len(alias) for a,b in spans):
            continue
        spans.append((start, start + len(alias)))
        found.update(aliases[alias])
    return list(found.values())


def comparison_nodes(nodes, node, question):
    if not any(word in question for word in COMPARE):
        return []
    return [other for other in named_nodes(nodes, question) if other["id"] != node["id"]]


def local_fact_answer(node, question, view, facts, valid):
    """Return only published fact text for an unambiguous, simple question intent."""
    if any(word in question for word in (*COMPARE, "为什么", "证明", "推导", "是否", "能否", "如果", "假如")):
        return []
    matches = [kind for kind, words in INTENTS.items() if any(word in question for word in words)]
    if len(matches) != 1:
        return []
    sections = {matches[0], "step"} if matches[0] == "method" else {matches[0]}
    supported = []
    for fact in facts:
        refs = [r["evidence_id"] for r in fact["citations"]]
        if (fact["owner_id"] != node["id"] or view not in ("merged", fact["source"]) or
                not refs or not set(refs) <= valid):
            continue
        supported.append(dict(text=fact["text"], evidence_ids=refs, conditions=fact["conditions"],
                              fact_id=fact["fact_id"], source=fact["source"], section=fact["section"],
                              citation_highlights={r["evidence_id"]:r["highlight"] for r in fact["citations"] if r.get("highlight")}))
    selected, seen = [], set()
    for fact in supported:
        if fact["section"] in sections and fact["text"] not in seen:
            seen.add(fact["text"])
            selected.append(fact)
            if len(selected) == 3:
                break
    if not selected and matches[0] == "definition":
        names = tuple(n.casefold() for n in node["names"] if len(n) >= 2)
        return [fact for fact in supported if fact["section"] == "method"
                and fact["text"].lstrip().casefold().startswith(names)][:1]
    return selected


def rank(pool, direct, node, question, similarity):
    query = " ".join([*node["names"], question]).casefold()
    terms = set(query.split())
    terms.update(question[i : i + 2].casefold() for i in range(len(question) - 1))

    def lexical(i):
        text = pool[i]["quote"].casefold()
        return (
            -sum(len(t) for t in terms if t in text),
            -len(set(question) & set(text)),
            pool[i]["evidence_id"],
        )

    rankings = [sorted(range(len(pool)), key=lexical)[:10]]
    if similarity and pool:
        try:
            scores = similarity(query, [e["quote"] for e in pool])
            if len(scores) == len(pool) and all(map(isfinite, scores)):
                rankings.append(sorted(range(len(pool)), key=lambda i: -scores[i])[:10])
        except (OSError, ValueError, TypeError, RuntimeError):
            pass  # Preserve local text retrieval when a configured encoder is unavailable.
    fused = {}
    for order in rankings:
        for position, i in enumerate(order, 1):
            fused[i] = fused.get(i, 0) + 1 / (60 + position)
    indices = sorted(fused, key=lambda i: (pool[i]["evidence_id"] not in direct, -fused[i], lexical(i)))
    return [pool[i] for i in indices], "hybrid" if len(rankings) == 2 else "text"


def ask(bundle, info, nodes, body, answer, validate, similarity, *, teaching=None, blocked=()):
    question = body.get("question")
    history = body.get("history", [])
    if (
        not isinstance(question, str)
        or not question.strip()
        or len(question) > 1000
        or not isinstance(history, list)
        or any(not isinstance(x, str) for x in history)
    ):
        abort(400)
    cid = body.get("concept_id")
    if not cid:
        matches = [n for n in nodes if body.get("node", body.get("name")) in n["names"]]
        if len(matches) != 1:
            abort(400)
        cid = matches[0]["id"]
    node = next((n for n in nodes if n["id"] == cid), None)
    if not node:
        abort(404)
    def direct_refs(owner):
        return {eid for b in bundle["cards"].get(owner, {}).get("blocks", [])
                for eid in bundle["blocks"][b]["evidence_ids"]}

    direct = direct_refs(cid)
    related = [
        e
        for e in bundle["report"]["edges"]
        if cid in e["key"][::2] and e["id"] not in blocked and not e.get("conflicts")
        and any(info["view"] in ("merged", s["source"]) for s in e["sources"])
    ]
    ids = {eid for e in related for src in e["sources"] for eid in src["evidence_ids"]}
    if any(k in question for k in ("对比", "区别", "比较", "用", "依赖", "先修", "前提")):
        for e in related:
            for other in e["key"][::2]:
                ids.update(direct_refs(other))
    comparands = comparison_nodes(nodes, node, question)
    secondary = set().union(*(direct_refs(n["id"]) for n in comparands))
    ids.update(secondary)
    pool = evidence(bundle, direct | ids, info["view"])
    ranked, retrieval = rank(pool, direct, node, question, similarity)
    if secondary:
        other_rank, _ = rank([r for r in pool if r["evidence_id"] in secondary], secondary, node, question, similarity)
        ranked = [*other_rank[:2], *ranked]
    seen, citations, remaining = set(), [], 4500
    for e in ranked:
        key = (e["asset_id"], str(e["original_spans"]))
        if key not in seen and len(e["quote"]) <= remaining:
            citations.append(e)
            seen.add(key)
            remaining -= len(e["quote"])
        if len(citations) == 6:
            break
    result = dict(
        info,
        concept_id=cid,
        retrieval=retrieval,
        answer_text="",
        citations=citations,
        validation_status="fallback",
    )

    def fallback(status, reason):
        return dict(result, status=status, fallback_reason=reason)

    if teaching is not None and not body.get("online") and not answer and not validate:
        own = [f for f in teaching if f["owner_id"] == cid]
        refs = {r["evidence_id"] for f in own for r in f["citations"]}
        available = {r["evidence_id"]:r for r in evidence(bundle, refs, info["view"])}
        local = [] if any(n["id"] != cid for n in named_nodes(nodes, question)) else local_fact_answer(
            node, question, info["view"], own, available.keys())
        if local:
            chosen = list(dict.fromkeys(eid for f in local for eid in f["evidence_ids"]))
            partial = (any(word in question for word in INTENTS["definition"])
                       and local[0]["section"] == "method")
            return dict(result, status="partial" if partial else "answered",
                        validation_status="historical_verified", answer_mode="local_verified",
                        facts=local, answer_text="\n".join(f["text"] for f in local),
                        citations=[available[eid] for eid in chosen],
                        fallback_reason="当前暂无独立定义讲解，以下为已有原文依据的基本方法。" if partial else None)
        return fallback("insufficient", "暂无与该问题直接匹配的已核验讲解，以下为检索到的课程原文。")
    if not citations:
        return fallback("insufficient", "当前范围缺少可引用的原文。")
    if comparands and any(not direct_refs(n["id"]) & {c["evidence_id"] for c in citations} for n in comparands):
        return fallback("insufficient", "比较对象缺少本次可引用的原文。")
    if not answer or not validate:
        return fallback("unavailable", "在线问答未启用，以下是与当前知识点有关的课程原文。")
    prompt = dict(
        question=question,
        concept=node["name"],
        history=[t[:1000] for t in history[-3:]],
        citations=[
            dict(evidence_id=c["evidence_id"], quote=c["quote"], source=c["source"]) for c in citations
        ],
    )
    try:
        output = answer(deepcopy(prompt))
        partial = isinstance(output, dict) and output.get("partial") is True
        facts = output.get("facts") if isinstance(output, dict) else output
        allowed = {c["evidence_id"] for c in citations}
        if (
            not isinstance(facts, list)
            or not facts
            or any(
                not isinstance(f, dict)
                or set(f) != {"text", "evidence_ids"}
                or not isinstance(f["text"], str)
                or not f["text"].strip()
                or not isinstance(f["evidence_ids"], list)
                or not f["evidence_ids"]
                or not all(isinstance(k, str) and k in allowed for k in f["evidence_ids"])
                for f in facts
            )
        ):
            return fallback("insufficient", "引用不属于本次材料，已撤回整条回答。")
        verdicts = validate(prompt, deepcopy(facts))
        if (
            not isinstance(verdicts, list)
            or len(verdicts) != len(facts)
            or any(v is not True for v in verdicts)
        ):
            return fallback("insufficient", "课程材料未能支持全部回答。")
        result.update(
            status="partial" if partial else "answered",
            validation_status="partial" if partial else "verified",
            facts=facts,
            answer_mode="online_verified",
            answer_text="\n".join(f["text"] for f in facts),
            fallback_reason=None,
        )
        return result
    except (OSError, RuntimeError, ValueError, TypeError, KeyError):
        return fallback("unavailable", "回答或核验服务暂时不可用，请稍后重试。")
