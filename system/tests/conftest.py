import json
from pathlib import Path

import pytest


@pytest.fixture
def samples():
    path = Path(__file__).parents[1] / "schemas/examples/valid.json"
    return json.loads(path.read_text(encoding="utf-8"))
