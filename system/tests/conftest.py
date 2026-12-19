import json
from pathlib import Path

import pytest


@pytest.fixture
def samples():
    path = Path(__file__).parents[1] / "schemas/examples/valid.json"
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def trial_bundle(samples):
    ppt = samples["Chunk"] | {"text": "课件甲"}
    asset = samples["Asset"] | {"asset_id": "asset:ds:sub", "asset_kind": "sub"}
    segment = dict(segment_id="segment:ds:1", asset_id=asset["asset_id"],
                   start_ms=500, end_ms=2000, chapter_ids=["chapter:ds:1"])
    lecture = samples["LectureMap"] | {"asset_ids": [asset["asset_id"], ppt["asset_id"]],
                                       "segments": [segment]}
    scope = samples["Scope"] | {"segment_ids": [segment["segment_id"]]}
    sub = ppt | {"asset_id": asset["asset_id"], "chunk_id": "chunk:ds:2", "source_kind": "sub",
                 "text": "字幕乙", "source_spans": [dict(entry_id="1", start=0, end=3,
                 start_ms=600, end_ms=1100, original_text="字幕乙")]}
    return [samples["Asset"], asset, scope, lecture, ppt, sub]


@pytest.fixture
def llm_config():
    from kg_pipeline.llm import Config

    return Config(provider="fixture", model="test", endpoint="https://example.invalid/chat",
                  input_token_cap=1000, max_tokens=100, budget_cny="1",
                  input_cny_per_million="2", output_cny_per_million="4")
