"""Validate a single response against exactly one prepared chunk before adoption."""

from dataclasses import replace
from functools import partial
from hashlib import sha256
import re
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


LITERAL_PROMPT = """只抽取当前正文直接支持的课程知识。只输出一个 JSON 对象，顶层必须有 items 和 relations 两个数组。
先复制连续原句作为 quote，再从该 quote 里原样截取连续子串作为 name。机器将逐字符检查 name in quote 和 quote in 正文。
保留口语重复、助词、错字、空格、标点和大小写。禁止改写、纠错、拼接、省略、翻译或推断术语。
例如原文“去看这个位置”不能写成“查看位置”。不能逐字摘出的候选直接舍弃。不要输出变量、数值、操作结果、口头语等零散词。
只将独立解释是什么、如何做或为何成立的概念标 explained。仅作为关系端点标 reference，其他明确术语标 mention。
目录或单步操作不算讲解。未点名但有完整讲解，可摘录原文中的辨识性连续短语为 name 并加 "implicit":true。
每个 item 都必须有 name、role、quote、details 四个字段，包括 reference 和 mention，缺少 details 整份返回无效。
details 只列属性 property 或步骤 step 的连续原文片段，没有就写 []。重复的引文需补 start（从零起的 Unicode 字符下标）。
格式示例仅说明结构，严禁把示例内容带入结果：
{"items":[{"name":"甲","role":"explained","quote":"甲包含乙。","details":[{"kind":"property","quote":"甲包含乙。"}]},
{"name":"乙","role":"reference","quote":"甲包含乙。","details":[]},
{"name":"丙","role":"mention","quote":"再看丙。","details":[]}],
"relations":[{"head":0,"tail":1,"type":"contains","condition":"","basis":"甲的组成","quote":"甲包含乙。"}]}
head、tail 是 items 中从零开始的不同下标。只有连续原文明确支持两端、类型和方向才建立关系。
condition 为适用条件，没有则空字符串；basis 简述直接依据或比较维度，不输出推理过程。没有明确关系就用空数组。
""" + RULES + """
输出前逐项复查：所有 item 包括 mention 和 reference 都写了 details；每个 name 都是自己 quote 里的原样连续文字；
所有 quote 包括细节和关系都能在正文中逐字找到。宁可省略不确定项，也不要自造概念和联系。"""


NUMBERED_PROMPT = """从带编号的课程正文中抽取知识。只输出 JSON 对象。句号编号从 1 开始，方括号和编号不是正文。
仅选明确出现的短学科术语。name 必须是所选句内可逐字查找的连续原文，不纠错、不改写、不增删助词。
拒绝把数字、代码变量、口头语、长句、操作结果、步骤、单个形容词当作知识点。没有可靠术语则返回空数组。
每项都要给 first 和 last（证据起止句编号，闭区间，单句时相等），不输出引文文本。优先使用含名称的单句。
若定义与名称分开，证据必须从包含名称和解释的最短连续范围取，范围必须包含 name 原字。无法做到就不要抽取此项。
role 为 explained（独立解释是什么、如何做、为何成立）、reference（仅关系端点）、mention（普通提及）。
所有角色都必须有 details，属性 property 或步骤 step 也用句号编号，缺省写 []。
关系 head 和 tail 是 items 的不同数组下标，从 0 开始。只输出被原文直接支持的关系，若仅提及知识点则 relations 为空。
condition 填适用条件或空字符串，basis 给出简短依据。以下只作格式示例：
{"items":[{"name":"甲","role":"explained","first":1,"last":2,"details":[{"kind":"property","first":2,"last":2}]},
{"name":"乙","role":"reference","first":1,"last":1,"details":[]}],
"relations":[{"head":0,"tail":1,"type":"contains","first":1,"last":1,"condition":"","basis":"组成部分"}]}
""" + RULES + "最后检查每个 name 在自己标注的句号范围内逐字出现，所有 first 和 last 都在原编号内。"


def boundaries(text):
    return [0, *(m.end() for m in re.finditer(r"[。！？；\n]+", text) if m.end() < len(text)), len(text)]


def numbered(text):
    points = boundaries(text)
    return "\n".join(f"[{i}]{text[a:b]}" for i, (a, b) in enumerate(zip(points, points[1:]), 1))


def resolve_sentences(text, payload):
    from copy import deepcopy

    points = boundaries(text)
    data = deepcopy(payload)
    if not isinstance(data, dict) or any(type(data.get(k)) is not list for k in ("items", "relations")):
        raise ValueError("expected extraction arrays")

    def resolve(row):
        if not isinstance(row, dict) or "quote" in row or "start" in row:
            raise ValueError("expected sentence range")
        first, last = row.pop("first", None), row.pop("last", None)
        if type(first) is not int or type(last) is not int or not 1 <= first <= last < len(points):
            raise ProviderError("invalid_sentence_range")
        start = points[first - 1]
        row.update(start=start, quote=text[start:points[last]])

    for item in data["items"]:
        resolve(item)
        if not isinstance(item.get("details"), list):
            raise ValueError("expected details array")
        for detail in item["details"]:
            resolve(detail)
    for edge in data["relations"]:
        resolve(edge)
    return data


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


def check(chunk, offsets, data, *, indexed=False):
    if indexed:
        data = resolve_sentences(chunk["text"], data)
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
    return result


def extraction_config(config):
    prompts = {"graph-1": PROMPT, "graph-2": LITERAL_PROMPT, "graph-3": NUMBERED_PROMPT}
    version = config.prompt_version if config.prompt_version in prompts else "graph-1"
    return config.model_copy(update=dict(prompt=prompts[version], prompt_version=version))


def extraction_plan(bundle, config, offsets=None):
    config = extraction_config(config)
    indexed = config.prompt_version == "graph-3"
    plan = plan_extraction(bundle, config, render=numbered if indexed else None)
    checks = {}
    for chunk in bundle:
        if chunk["record_type"] == "Chunk":
            key = chunk["chunk_id"]
            mapping = offsets[key] if offsets is not None else identity_offsets(chunk)
            trace(chunk, mapping, 0, len(chunk["text"]))
            checks[key] = partial(check, chunk, mapping, indexed=indexed)
    return replace(plan, tasks=tuple(replace(t, validate=checks[t.chunk_id]) for t in plan.tasks))
