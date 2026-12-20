"""A fictional, deterministic lesson. No credential, network or real materials."""

import json

from ..config import ROOT
from ..llm import Config
from ..llm.cli import read
from .names import Lexicon

PPT = "标记法又叫贴签法，是为每个格子分配标签的方法。"
SUB = "分箱法按标签把格子分到各箱，标记法用于分箱法。"


def example():
    bundle = read(ROOT / "configs/llm.demo.json")
    for chunk, text in zip(bundle[-2:], [PPT, SUB], strict=True):
        chunk["text"] = text
        chunk["source_spans"][0].update(original_text=text, end=len(text))
    cfg = Config(account="graph-demo", provider="synthetic", model="graph-fixture",
                 input_token_cap=20000, input_cny_per_million="1", output_cny_per_million="1",
                 budget_cny="3")
    lexicon = Lexicon(model="fixture", revision="1", tokenizer="whole",
        aliases={"标记法": ["贴签法"]}, vectors={"标记法": [1, 0], "贴签法": [1, 0], "分箱法": [0, 1]})
    return bundle, cfg, lexicon


def synthetic(body, timeout):
    text = body["messages"][1]["content"]
    if text == PPT:
        result = dict(items=[dict(name=n, role="explained", quote=text, details=[])
                             for n in ("标记法", "贴签法")], relations=[])
    elif text == SUB:
        result = dict(items=[dict(name="标记法", role="reference", quote=text, details=[]),
                             dict(name="分箱法", role="explained", quote=text, details=[])],
                      relations=[dict(head=0, tail=1, type="applied_in", condition="",
                                      basis="用于分箱", quote="标记法用于分箱法。")])
    else:
        obj = json.loads(text)
        result = dict(verdict="same" if "pair" in obj["target"] else "support",
                      reason="合成样例的预设判断", evidence_ids=list(obj["evidence"]))
    return dict(usage=dict(prompt_tokens=300, completion_tokens=100),
                choices=[dict(finish_reason="stop", message=dict(content=json.dumps(result)))])
