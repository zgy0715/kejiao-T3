"""Organize contiguous subtitle cues without losing original text or offsets."""

from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

from ...contracts import stable_id
from ..inventory import digest
from ..mapping import chapters, split_lecture
from ..pipeline import verify_positions
from ..readers import read_srt
from ..segments import make_chunks

_CONTINUATION = re.compile(r"^(?:然后|接着|如果|若|否则|那么|所以|因此|也就是说|其中|并且|最后|其次|而且|也可以)")
_NEW_TOPIC = re.compile(r"^(?:下面|接下来|现在讨论|再看一个|另一个|另一种|下一个|下一节|下一章|"
                       r"(?:那么|现在|下面)?(?:我们)?(?:它|该方法|这个算法|这个操作)?(?:的)?(?:具体)?实现(?:的|方式|过程|上))")
_QUESTION = re.compile(r"(?:什么是|为什么|怎么做|如何|怎么理解|是不是|是什么)[^。！？?]*[？?]$")


def _groups(rows, mapped):
    block = []
    for row in rows:
        text = row["text"].strip()
        if block:
            last = block[-1]
            previous = last["text"].strip()
            gap = row["start_ms"] - last["end_ms"]
            terminal = previous.endswith(("。", "！", "？", "!", "?"))
            continuation = bool(_CONTINUATION.match(text) or _QUESTION.search(previous))
            if (not mapped or not text or not previous or gap < 0 or gap > 5000
                    or int(row["entry_id"]) != int(last["entry_id"]) + 1
                    or _NEW_TOPIC.match(text) or (terminal and not continuation)
                    or len(block) >= 12 or row["end_ms"] - block[0]["start_ms"] > 45000
                    or sum(len(c["text"]) for c in block) + len(row["text"]) > 450):
                yield block
                block = []
        block.append(row)
    if block:
        yield block


def _reading_group(rows, course, aid, version, chapter_ids, rules, section):
    pairs, edits = make_chunks(rows, course, aid, "sub", version, chapter_ids, rules)
    verify_positions(rows, pairs)
    by_cue = defaultdict(list)
    for chunk, offsets in pairs:
        for span, (left, right) in zip(chunk["source_spans"], offsets["offsets"], strict=True):
            by_cue[span["entry_id"]].append(chunk["text"][left:right])
    lines = ["".join(by_cue[row["entry_id"]]) for row in rows]
    return dict(entry_ids=[row["entry_id"] for row in rows], chapter_ids=chapter_ids,
                section=section, start_ms=rows[0]["start_ms"], end_ms=rows[-1]["end_ms"],
                reading_text="\n".join(line for line in lines if line),
                mapped_chunks=[dict(chunk=chunk, offsets=offsets) for chunk, offsets in pairs]), edits


def read_structured_subtitles(path, course, *, parts=(), rules=(), asset_id=None):
    """Read one lecture. Never concatenate across source or candidate teaching range."""
    path = Path(path)
    source_hash = digest(path)
    rows, issues = read_srt(path)
    if not rows:
        raise ValueError("no usable subtitle timestamps")
    aid = asset_id or stable_id("asset", course, [path.name, source_hash])
    parts, rules = list(parts), list(rules)
    version = sha256(json.dumps([source_hash, [p.model_dump() for p in parts], rules, "structured-1"],
                                ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    try:
        mapped = list(split_lecture(rows, parts))
        mapping_issue = None
    except ValueError as exc:
        # Keep original cues reviewable even if an obsolete teaching boundary no longer fits.
        mapped, mapping_issue = [(None, rows)], str(exc)
    output, edits = [], []
    for part, section_rows in mapped:
        chapter_ids = chapters(course, part.chapter if part else None)
        section = dict(first=section_rows[0]["entry_id"], last=section_rows[-1]["entry_id"],
                       mapping="candidate" if chapter_ids else "unknown")
        for group in _groups(section_rows, bool(chapter_ids)):
            record, changes = _reading_group(group, course, aid, version, chapter_ids, rules, section)
            output.append(record)
            edits.extend(changes)
    if digest(path) != source_hash:
        raise ValueError("subtitle changed during reading")
    return dict(source_sha256=source_hash, asset_id=aid, entries=rows, issues=issues, groups=output,
                edits=edits, mapping_issue=mapping_issue, dataset_version=version)
