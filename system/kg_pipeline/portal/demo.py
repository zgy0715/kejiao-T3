"""A fictional search lesson. No local teaching materials or network required."""

import json
from hashlib import sha256
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from pptx import Presentation
from pptx.util import Inches, Pt

from ..graph import Lexicon, build
from ..graph.demo import example
from ..research import analyze
from ..research.export import export
from .release import publish

NAMES = ["二分查找", "有序表", "顺序查找", "查找", "二分插入排序", "有序前缀"]
LESSONS = {
    "ppt": [
        "二分查找在有序表中比较目标和中间元素，每次排除一半的查找范围。",
        "有序表的元素按关键字顺序排列。",
        "顺序查找从一端开始，逐个比较元素与目标。",
        "查找是从数据集合中定位目标元素的过程。",
    ],
    "sub": [
        "二分查找时，在升序表 [2, 5, 8] 中找 8，先比较中间的 5，再到右侧找到 8。",
        "有序表按关键字排列，可以利用顺序排除不可能的区间。",
        "顺序查找逐项比较，不要求表有序。",
        "查找的目标是确定给定元素在集合中的位置。",
        "二分插入排序先在已排好序的部分定位，再移动元素并插入。",
        "有序前缀是从第一个元素开始已经排好序的连续部分。",
    ],
}
COMMON = [
    (1, 0, "prerequisite", "学习二分查找前需先理解有序表。"),
    (3, 0, "contains", "查找方法包含二分查找。"),
    (0, 2, "contrasts", "二分查找要求表有序，顺序查找不要求表有序。"),
]
EXTRA = {
    "ppt": [(3, 2, "contains", "查找方法还包含顺序查找。")],
    "sub": [
        (0, 4, "applied_in", "二分查找用于二分插入排序中定位插入位置。"),
        (5, 4, "prerequisite", "学习二分插入排序前需理解有序前缀。"),
    ],
}


def deck(lines):
    slides = Presentation()
    slides.slide_width = Inches(13.33)
    slide = slides.slides.add_slide(slides.slide_layouts[6])
    for i, line in enumerate(lines):
        box = slide.shapes.add_textbox(Inches(0.55), Inches(0.5 + i * 0.79), Inches(12.3), Inches(0.65))
        box.text_frame.text = line
        box.text_frame.paragraphs[0].font.size = Pt(17)
    raw, out = BytesIO(), BytesIO()
    slides.save(raw)
    # Eliminate ZIP wall-clock timestamps from the asset version.
    with ZipFile(raw) as source, ZipFile(out, "w") as target:
        for entry in source.infolist():
            entry.date_time = (2026, 1, 1, 0, 0, 0)
            target.writestr(entry, source.read(entry), compress_type=ZIP_DEFLATED)
    return out.getvalue()


def demo(data, media=None):
    bundle, cfg, _ = example()
    cfg = cfg.model_copy(update=dict(account="web-demo", model="offline-search", budget_cny="10"))
    scope, lecture = bundle[2:4]
    scope.update(scope_id="scope:ds:search-demo", coverage=dict(ppt="complete", sub="complete"))
    scope["page_ranges"][0]["last"] = 1
    lecture["segments"][0].update(start_ms=0, end_ms=65000, chapter_ids=["chapter:ds:5"])
    responses = {}
    for asset, chunk in zip(bundle[:2], bundle[-2:], strict=True):
        source = chunk["source_kind"]
        statements = LESSONS[source]
        edges = COMMON + EXTRA[source]
        lines = statements + [e[3] for e in edges]
        text = "".join(lines)
        chunk.update(text=text, chapter_ids=["chapter:ds:5"], dataset_version="search-demo-1")
        if source == "ppt":
            payload, suffix = deck(lines), ".pptx"
            chunk["source_spans"][0].update(original_text=text, end=len(text))
        else:
            chunk["source_spans"] = [
                dict(
                    entry_id=str(i + 1),
                    start_ms=i * 5000,
                    end_ms=i * 5000 + 4500,
                    start=0,
                    end=len(line),
                    original_text=line,
                )
                for i, line in enumerate(lines)
            ]
            payload = "".join(
                f"{i + 1}\n00:00:{i * 5:02},000 --> 00:00:{i * 5 + 4:02},500\n{line}\n\n"
                for i, line in enumerate(lines)
            ).encode()
            suffix = ".srt"
        checksum = sha256(payload).hexdigest()
        asset.update(content_hash=checksum, local_path=f"search-demo/{checksum[:16]}{suffix}")
        path = data / "raw" / asset["local_path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes(payload)
        if path.read_bytes() != payload:
            raise ValueError("changed example asset")
        responses[text] = dict(
            items=[
                dict(name=NAMES[i], role="explained", quote=t, details=[]) for i, t in enumerate(statements)
            ],
            relations=[
                dict(head=h, tail=t, type=k, condition="", basis=q, quote=q) for h, t, k, q in edges
            ],
        )

    def send(body, timeout):
        text = body["messages"][1]["content"]
        result = responses.get(text)
        if not result:
            result = dict(
                verdict="support", evidence_ids=list(json.loads(text)["evidence"]), reason="合成核验"
            )
        return dict(
            usage=dict(prompt_tokens=150, completion_tokens=80),
            choices=[dict(finish_reason="stop", message=dict(content=json.dumps(result)))],
        )

    lex = Lexicon(
        model="fixture",
        revision="1",
        tokenizer="whole",
        character_threshold=1.0,
        vectors={n: [float(i == j) for j in range(len(NAMES))] for i, n in enumerate(NAMES)},
    )
    graphs = list(build(bundle, cfg, lex, data, send)["graphs"].values())
    directory = export(data, graphs, analyze(*graphs))
    return publish(data / "releases", directory, None, media)
