"""Complete fictional material, isolated from the partial Phase 4 example."""

import json

from ..graph import Lexicon, build
from ..graph.demo import example


def graphs(data):
    bundle, cfg, _ = example()
    cfg = cfg.model_copy(update=dict(account="research-demo", model="research-fixture-1"))
    scope = next(r for r in bundle if r["record_type"] == "Scope")
    scope["coverage"]["sub"] = "complete"
    scope["scope_id"] = "scope:ds:research-demo"
    texts = ["课件：甲是工具集，乙是量具。入门时甲包含乙。乙按长度、丙按重量分类。学丙先学甲。丙与丁。",
             "讲授：乙是量具，丙是衡器。进阶时甲包含乙。丙按重量、乙按长度分类。学甲先学丙。丙用于丁。"]
    for chunk, text in zip(bundle[-2:], texts, strict=True):
        chunk["text"] = text
        chunk["source_spans"][0].update(original_text=text, end=len(text))
    lexicon = Lexicon(model="fixture", revision="1", tokenizer="whole",
        vectors={n: [float(i == j) for i in range(4)] for j, n in enumerate("甲乙丙丁")})

    def send(body, timeout):
        text = body["messages"][1]["content"]
        if text in texts:
            ppt = text == texts[0]
            items = [dict(name=n, quote=text, details=[],
                          role="explained" if n in ("甲乙" if ppt else "乙丙") else "reference")
                     for n in "甲乙丙丁"]
            rows = [(0, 1, "contains"), (1, 2, "contrasts"), (0, 2, "prerequisite"), (2, 3, "applied_in")]
            edges = [dict(head=a if ppt or i in (0, 3) else b, tail=b if ppt or i in (0, 3) else a,
                          type=kind, condition=("入门" if ppt else "进阶") if not i else "",
                          basis="合成断言", quote=text) for i, (a, b, kind) in enumerate(rows)]
            result = dict(items=items, relations=edges)
        else:
            obj = json.loads(text)
            reject = "课件" in text and obj["target"].get("type") == "applied_in"
            result = dict(verdict="insufficient" if reject else "support",
                          evidence_ids=list(obj["evidence"]), reason="合成核验")
        return dict(usage=dict(prompt_tokens=100, completion_tokens=50),
                    choices=[dict(finish_reason="stop", message=dict(content=json.dumps(result)))])

    output = build(bundle, cfg, lexicon, data, send)
    return output["graphs"]["ppt"], output["graphs"]["sub"]
