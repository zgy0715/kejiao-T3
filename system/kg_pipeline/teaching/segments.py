"""Conservative excerpt checks. Only raw text in the referenced chunk can be proposed."""

import re


_LIST = re.compile(
    r"(?:如下|以下|下列)(?:(?:(?P<count>[一二三四五六七八九十两\d]+)|几|若干)[项个条种]?)?"
    r"(?:条件|性质|步骤|情况|要求|约束)|(?:条件|性质|步骤|情况|要求|约束)如下"
    r"|\bfollowing (?:conditions|properties|steps|requirements)\b", re.I)


_BULLET = re.compile(r"^(?:[①-⑳•●◆▪*-]|[（(]?[一二三四五六七八九十\d]+[）).、])")
_STOP = re.compile(r"^(?:下面|接下来|另一[个种]|下一[节章]|思考题|例题|示例|练习|小结|作业|参考|复习|example\b|exercise\b)", re.I)
_STATEMENT = re.compile(
    r"[。；！？.!?;]|若|如果|则|否则|必须|应当|至少|至多|不能|可以|需要|"
    r"任一|每个|均|属于|都是|是指|由.+组成|用于|能够|^能|^将|^把|^先|^再|^直到|"
    r"\b(?:must|shall|if|then|each|every|return|is|are)\b", re.I)


def _count(text):
    if text is None:
        return None
    if text.isdecimal():
        return int(text)
    return {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
            "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}.get(text)


def _list_end(text, start, expected=None):
    numbered = None
    end = start
    count = 0
    for row in re.finditer(r"[^\r\n]+", text[start:]):
        line = row[0].strip()
        bullet = bool(_BULLET.match(line))
        if _STOP.match(line) or (numbered is not None and numbered != bullet):
            break
        if not bullet and (not _STATEMENT.search(line) or re.search(r"[：:]", line)):
            break
        numbered, end = bullet, start + row.end()
        count += 1
        if expected is not None and count == expected:
            break
    return end, count


_TITLE = re.compile(r"[\w \-+()（）、，/]{1,60}")
_METHOD = re.compile(r"^(?:基本思想|基本原理|算法思想|执行步骤|操作步骤|方法|思路|method|procedure|algorithm)\s*[:：]\s*", re.I)
_PREMISE = re.compile(r"^(?:前提(?:条件)?|适用条件|条件|输入|输出|preconditions?|input|output)\s*[:：]", re.I)


def _method_end(text, start):
    for row in re.finditer(r"[^\r\n]+", text[start:]):
        line = row[0].lstrip()
        indent = len(row[0]) - len(line)
        method = _METHOD.match(line)
        if method:
            end, count = _list_end(text, start + row.start() + indent + method.end())
            return end if count else None
        if not _PREMISE.match(line):
            break
    return None


def _region(chunk, evidence):
    """Resolve one exact range within one original slide span or subtitle cue."""
    if (not evidence.get("valid", True)
            or any(chunk.get(k) != evidence.get(k) for k in ("asset_id", "chunk_id", "course_id"))
            or len(evidence.get("original_spans", [])) != 1):
        return None
    span = evidence["original_spans"][0]
    if chunk["source_kind"] == "ppt":
        keys = ("page_no",)
        if len(chunk["source_spans"]) != 1:
            return None
    else:
        keys = ("entry_id", "start_ms", "end_ms")
    matches = [s for s in chunk.get("source_spans", []) if
               all(s.get(k) == span.get(k) and k in span for k in keys)
               and s["start"] <= span["start"] < span["end"] <= s["end"]]
    if len(matches) != 1:
        return None
    source = matches[0]
    if len(source["original_text"]) != source["end"] - source["start"]:
        return None
    text = source["original_text"][span["start"] - source["start"]:]
    if not text.startswith(evidence["quote"]) or span["end"] - span["start"] != len(evidence["quote"]):
        return None
    return text, span


def inspect_excerpt(chunk, evidence):
    """Return diagnostic codes and an optional, unverified original-text range."""
    quote = evidence["quote"]
    intro = _LIST.search(quote)
    spoken = chunk["source_kind"] == "sub"
    if spoken and not intro:
        return dict(issues=[], candidate=None)
    region = _region(chunk, evidence)
    if region is None:
        if spoken:
            # Spoken cues can have gaps or different speakers. Only diagnose a trailing introduction.
            if intro.end() == len(quote.rstrip("：:。！？? \r\n")):
                return dict(issues=["list_truncated", "scope_uncertain"], candidate=None)
            return dict(issues=[], candidate=None)
        return dict(issues=["scope_uncertain"], candidate=None)
    text, span = region
    if re.search(r"(?:计算|公式|长度|代价|概率|复杂度|次数)(?:为|等于|如下)?\s*[：:=]\s*$"
                 r"|\d{2}\s*[+×]\s*\d{2}\s*[+×]\s*(?:…|\.{3})", quote):
        return dict(issues=["formula_risk"], candidate=None)
    if intro:
        body = re.match(r"[：:\s]*", text[intro.end():]).end() + intro.end()
        expected = _count(intro.group("count"))
        end, count = _list_end(text, body, expected)
        issues = ["list_truncated"]
        if (end == body and body >= len(quote.rstrip())) or (expected is not None and count < expected):
            return dict(issues=[*issues, "scope_uncertain"], candidate=None)
    elif not spoken and not _STATEMENT.search(quote) and all(
            _TITLE.fullmatch(row.strip()) for row in quote.strip().splitlines()):
        end = _method_end(text, len(quote))
        if end is None:
            return dict(issues=["title_only"], candidate=None)
        issues = ["title_only", "method_gap"]
    else:
        end = None
    if not end or end <= len(quote.rstrip()):
        return dict(issues=[], candidate=None)
    candidate = dict(quote=text[:end], original_spans=[dict(span, end=end + span["start"])])
    return dict(issues=issues, candidate=candidate)
