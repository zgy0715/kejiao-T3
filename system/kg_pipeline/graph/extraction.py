"""Validate a single response against exactly one prepared chunk before adoption."""

from dataclasses import replace
from functools import partial
from hashlib import sha256
from typing import Literal

from pydantic import NonNegativeInt

from ..contracts.base import Model, Text
from ..contracts.graph import RelationType
from ..llm.plan import plan_extraction
from ..llm.engine import ProviderError
from ..preparation.segments import trace

RULES = """contains 从主题到分类或组成，prerequisite 从必须先学的概念到依赖它的概念，
contrasts 在同一维度明确比较两者，applied_in 从方法到使用它的场景。
共现、顺序、运行条件、单方属性、一般相关、未回答的问题、假设和否定均不能证明肯定关系。"""
PROMPT = """仅从当前正文抽取课程知识。只输出 JSON 对象，严格按以下格式，无结果则数组为空。
{"items":[{"name":"原文术语","role":"explained","quote":"包含该名称的原句",
"details":[{"kind":"step","quote":"原文操作"}]}],
"relations":[{"head":0,"tail":1,"type":"contains","condition":"","basis":"具体依据","quote":"支持两端和方向的原句"}]}
name 须逐字出现在自己的 quote 中。role 用 explained（独立回答是什么、如何做或为何成立）、
reference（仅为关系端点）或 mention（普通提及）。目录、变量和单步操作不算独立讲解。
完整讲解但未点名时，name 摘录原文特征短语，另加 "implicit":true，由本地术语表判定。
details 为属性 property 或步骤 step 的逐字摘录，无则 []。不要靠常识补名。
head、tail 是 items 中从零开始的不同下标。condition 填适用条件，未说明则空字符串。
basis 简述分类、依赖、用途或比较维度及两端取值，不要输出推理过程。
所有 quote 必须是输入中连续原句，重复时另给 start（从零起的 Unicode 字符下标），勿编造页码或时间。
""" + RULES


class Citation(Model):
    quote: Text
    start: NonNegativeInt | None = None


class Detail(Citation):
    kind: Literal["step", "property"]


class Item(Citation):
    name: Text
    implicit: bool = False
    role: Literal["explained", "reference", "mention"]
    details: list[Detail]


class Edge(Citation):
    head: NonNegativeInt
    tail: NonNegativeInt
    type: RelationType
    condition: str
    basis: Text


class Extraction(Model):
    items: list[Item]
    relations: list[Edge]


def locate(chunk, offsets, citation):
    text, quote = chunk["text"], citation.quote
    start = citation.start
    if start is None:
        start = text.find(quote)
        if start >= 0 and text.find(quote, start + 1) >= 0:
            raise ProviderError("ambiguous_quote")
    if start < 0 or not text.startswith(quote, start):
        raise ProviderError("unlocated_quote")
    return trace(chunk, offsets, start, start + len(quote))


def identity_offsets(chunk):
    text = chunk["text"]
    if "".join(s["original_text"] for s in chunk["source_spans"]) != text:
        raise ValueError("cleaned chunks require prepared offsets")
    offsets, cursor = [], 0
    for span in chunk["source_spans"]:
        end = cursor + len(span["original_text"])
        offsets.append([cursor, end])
        cursor = end
    return dict(chunk_id=chunk["chunk_id"], text_hash=sha256(text.encode()).hexdigest(), offsets=offsets)


def check(chunk, offsets, data):
    result = Extraction.model_validate(data)
    for item in result.items:
        locate(chunk, offsets, item)
        if item.name not in item.quote:
            raise ProviderError("unsupported_name")
        for detail in item.details:
            locate(chunk, offsets, detail)
    for edge in result.relations:
        if max(edge.head, edge.tail) >= len(result.items) or edge.head == edge.tail:
            raise ProviderError("invalid_endpoint")
        locate(chunk, offsets, edge)


def extraction_plan(bundle, config, offsets=None):
    config = config.model_copy(update=dict(prompt=PROMPT, prompt_version="graph-1"))
    plan = plan_extraction(bundle, config)
    checks = {}
    for chunk in bundle:
        if chunk["record_type"] == "Chunk":
            key = chunk["chunk_id"]
            mapping = offsets[key] if offsets is not None else identity_offsets(chunk)
            trace(chunk, mapping, 0, len(chunk["text"]))
            checks[key] = partial(check, chunk, mapping)
    return replace(plan, tasks=tuple(replace(t, validate=checks[t.chunk_id]) for t in plan.tasks))
