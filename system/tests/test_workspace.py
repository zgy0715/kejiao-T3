import pytest

from kg_pipeline import __main__ as cli
from kg_pipeline.config import load_settings
from kg_pipeline.workspace import missing_folders


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key in ("KG_DATA_DIR", "KG_PORT", "KG_LOG_LEVEL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "load_settings", lambda: load_settings(tmp_path))


def test_local_settings_do_not_follow_working_directory(tmp_path, monkeypatch):
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)
    (other / ".env.local").write_text("KG_PORT=9099", encoding="utf-8")
    assert load_settings(tmp_path).port == 5050
    (tmp_path / ".env.local").write_text("KG_PORT=5051\nKG_DATA_DIR=本地资料", encoding="utf-8")
    assert load_settings(tmp_path).data_dir == tmp_path / "本地资料"
    assert load_settings(tmp_path).port == 5051
    monkeypatch.setenv("KG_PORT", "5052")
    assert load_settings(tmp_path).port == 5052


@pytest.mark.parametrize(("key", "value"), [
    ("KG_PORT", "zero"), ("KG_PORT", "0"), ("KG_PORT", "65536"),
    ("KG_LOG_LEVEL", "unknown"), ("KG_DATA_DIR", ""),
])
def test_bad_config_stops_before_writing(tmp_path, monkeypatch, key, value):
    monkeypatch.setenv(key, value)
    assert cli.main(["init"]) == 2
    assert not (tmp_path / "data").exists()


def test_init_is_repeatable_and_doctor_is_read_only(tmp_path):
    data = tmp_path / "data"
    assert cli.main(["doctor"]) == 1
    assert not data.exists()
    assert cli.main(["init"]) == 0
    assert not missing_folders(data)
    sample = data / "raw" / "existing.txt"
    sample.write_text("keep", encoding="utf-8")
    assert cli.main(["init"]) == 0
    assert sample.read_text(encoding="utf-8") == "keep"
    assert cli.main(["doctor"]) == 1
    web = tmp_path / "webapp/dist"
    web.mkdir(parents=True)
    (web / "index.html").write_text("ok", encoding="utf-8")
    assert cli.main(["doctor"]) == 0
