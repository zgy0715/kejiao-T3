import json

from kg_pipeline.__main__ import main


def test_cli_estimation_is_read_only_then_demo_can_resume_offline(
        tmp_path, monkeypatch, capsys, trial_bundle, llm_config):
    data = tmp_path / "data"
    monkeypatch.setenv("KG_DATA_DIR", str(data))
    monkeypatch.setenv("KG_LLM_API_KEY", "fake-private")
    source = tmp_path / "input.json"
    source.write_text(json.dumps(trial_bundle), "utf8")
    assert main(["llm", "estimate", "--bundle", str(source)]) == 0
    estimate = json.loads(capsys.readouterr().out)
    assert estimate["requests"] == 6 and estimate["max_cost_cny"] is None
    assert not data.exists()
    conf = tmp_path / "local.json"
    conf.write_text(llm_config.model_dump_json(), "utf8")
    assert main(["llm", "run", "--bundle", str(source), "--config", str(conf)]) == 2
    assert not data.exists()
    assert main(["llm", "demo", "--limit", "2"]) == 1
    summary = json.loads(capsys.readouterr().out)
    assert summary["accepted"] == 2
    job = summary["job_id"]
    assert main(["llm", "demo"]) == 0
    assert json.loads(capsys.readouterr().out)["attempts"] == 6
    assert main(["llm", "status", job]) == 0
    assert json.loads(capsys.readouterr().out)["accepted"] == 6
    assert main(["llm", "replay", job]) == 0
    assert json.loads(capsys.readouterr().out)["replayed"] == 6
    assert main(["llm", "status", "../x"]) == 2
    assert all("fake-private" not in p.read_text("utf8") for p in data.rglob("*.json"))


def test_no_explicit_endpoint_or_no_budget_never_reaches_transport(
        tmp_path, monkeypatch, trial_bundle, llm_config, capsys):
    monkeypatch.setenv("KG_DATA_DIR", str(tmp_path / "data"))
    path = tmp_path / "input.json"
    path.write_text(json.dumps(trial_bundle), "utf8")
    config = tmp_path / "config.json"
    args = ["llm", "run", "--bundle", str(path), "--config", str(config), "--online"]
    config.write_text('{"api_key":"private-test-key"}', "utf8")
    assert main(args) == 2
    assert "private-test-key" not in capsys.readouterr().err
    config.write_text(llm_config.model_copy(update={"budget_cny": "0"}).model_dump_json(), "utf8")
    assert main(args) == 1
    assert json.loads(capsys.readouterr().out)["attempts"] == 0


def test_online_sender_uses_provider_named_keys_only_for_their_endpoint(monkeypatch, llm_config):
    from kg_pipeline.llm.cli import online_sender

    keys = {"KG_HISTORICAL_LLM_API_KEY": "qianwen-fixture", "KG_GLM_API_KEY": "glm-fixture",
            "KG_LLM_API_KEY": "default-fixture", "KG_REVIEW_API_KEY": "review-fixture"}
    for name in keys:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("kg_pipeline.llm.cli.dotenv_values", lambda *args, **kwargs: keys)
    aliyun = llm_config.model_copy(update={"provider": "aliyun",
        "endpoint": "https://cn-beijing.maas.qianwenaiapi.com/compatible-mode/v1/chat/completions"})
    glm = llm_config.model_copy(update={"provider": "zhipu",
        "endpoint": "https://open.bigmodel.cn/api/paas/v4/chat/completions"})
    assert online_sender(aliyun).headers["Authorization"] == "Bearer qianwen-fixture"
    assert online_sender(glm).headers["Authorization"] == "Bearer glm-fixture"
    assert online_sender(aliyun.model_copy(update={"endpoint": "https://example.invalid/chat"})).headers[
        "Authorization"] == "Bearer default-fixture"
    assert online_sender(aliyun, key_name="KG_REVIEW_API_KEY").headers["Authorization"] == "Bearer review-fixture"
