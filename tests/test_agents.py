"""Starting an agent: what each harness is given, and which settings are refused. Nothing is run."""
import json
import subprocess

import pytest

from datasyn import agents

CODEX = {"agent": "codex", "model": "gpt-x", "effort": "high", "timeout_sec": 600, "base_url": "http://proxy.example/v1",
         "api_key_name": "OPENAI_API_KEY", "context_window": 1_000_000}
CLAUDE = {"agent": "claude-code", "model": "deepseek-x", "effort": "high", "timeout_sec": 600,
          "base_url": "https://api.example.com/anthropic", "api_key_name": "DEEPSEEK_API_KEY", "context_window": 1_000_000,
          "auto_compact_window": 786432}
GEMINI = {"agent": "gemini-cli", "model": "gemini-x", "effort": "high", "timeout_sec": 600}


@pytest.fixture
def launched(monkeypatch, tmp_path):
    """Stop agents.run at the `harbor run` command; return what it would have launched."""
    seen = {}

    def fake_run(command, **kw):
        task = tmp_path / "job" / "harbor_task"
        seen.update(command=command, env=kw.get("env"), toml=(task / "task.toml").read_text(),
                    dockerfile=(task / "environment" / "Dockerfile").read_text(),
                    workspace=sorted(p.name for p in (task / "environment" / "workspace").glob("*")),
                    build_files=sorted(p.name for p in (task / "environment").glob("*") if p.is_file()))
        trial = tmp_path / "job" / "harbor_job" / "trial"
        trial.mkdir(parents=True)
        (trial / "result.json").write_text("{}")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(agents.subprocess, "run", fake_run)
    monkeypatch.setattr(agents, "_harbor", lambda: "harbor")
    for key in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.setenv(key, "test")
    return seen


def files(tmp_path):
    folder = tmp_path / "files"
    folder.mkdir()
    (folder / "10k.htm").write_text("x")
    return folder


def test_codex_gets_a_catalog_entry_with_the_model_s_context_window(launched, tmp_path):
    trial = agents.run(CODEX, tmp_path / "job", "task-1", "Do the work.", files=files(tmp_path))
    assert trial.name == "trial" and launched["workspace"] == ["10k.htm"]
    assert not (tmp_path / "job" / "harbor_task" / "environment" / "workspace").exists()       # the copy is removed
    c = launched["command"]
    assert c[:6] == ["harbor", "run", "-p", str(tmp_path / "job" / "harbor_task"), "-a", "codex"]
    assert c[c.index("--base-url") + 1] == CODEX["base_url"] and "reasoning_effort=high" in c
    catalog = json.loads((tmp_path / "job" / "harbor_task" / "environment" / "model_catalog.json").read_text())
    assert catalog["models"][0]["slug"] == "gpt-x" and catalog["models"][0]["context_window"] == 1_000_000
    assert "COPY model_catalog.json" in launched["dockerfile"] and "COPY workspace/ /workspace/" in launched["dockerfile"]
    assert 'allowed_hosts = ["proxy.example"]' in launched["toml"] and 'name = "graphforge/task-1"' in launched["toml"]


def test_claude_code_on_another_provider_s_endpoint(launched, tmp_path):
    agents.run(CLAUDE, tmp_path / "job", "judge-1", "Judge.", files=files(tmp_path))
    c = launched["command"]
    assert c[c.index("-m") + 1] == "deepseek-x[1m]"                       # how Claude Code is told of a 1M context
    assert "CLAUDE_CODE_AUTO_COMPACT_WINDOW=786432" in c and "disable_web_search=true" in c
    assert "npm install -g @anthropic-ai/claude-code" in launched["dockerfile"]
    assert 'allowed_hosts = ["api.example.com"]' in launched["toml"]


def test_claude_code_on_anthropic_s_own_api(launched, tmp_path):
    a = {"agent": "claude-code", "model": "claude-opus-5-5", "effort": "high", "timeout_sec": 600, "max_budget_usd": 10}
    agents.run(a, tmp_path / "job", "judge-1", "Judge.", files=files(tmp_path))
    c = launched["command"]
    assert c[c.index("-m") + 1] == "claude-opus-5-5" and "--base-url" not in c and "max_budget_usd=10" in c
    assert 'allowed_hosts = ["api.anthropic.com"]' in launched["toml"]


def test_gemini_cli_runs_through_the_preinstalled_agent(launched, tmp_path):
    agents.run(GEMINI, tmp_path / "job", "reference-1", "Do the work.", files=files(tmp_path))
    c = launched["command"]
    assert c[c.index("-a") + 1] == "gemini_cli_preinstalled:GeminiCliPreinstalled" and c[c.index("-m") + 1] == "gemini/gemini-x"
    assert "disable_web_search=true" in c and str(agents.HARBOR_AGENTS) in launched["env"]["PYTHONPATH"]
    assert f"@google/gemini-cli@{agents.GEMINI_CLI_VERSION}" in launched["dockerfile"]
    assert f'allowed_hosts = ["{agents.GEMINI_HOST}"]' in launched["toml"] and "mcp_servers = []" in launched["toml"]


def test_a_downloading_agent_gets_the_allowed_hosts_and_on_gemini_cli_a_download_tool(launched, tmp_path):
    a = {**GEMINI, "allowed_hosts": ["*.gov"], "web_search": True}
    agents.run(a, tmp_path / "job", "search-1", "Find a case.", hosts=a["allowed_hosts"], web_search=True, downloads=True,
               artifacts=["/workspace/files", "/workspace/manifest.json"])
    assert launched["build_files"] == ["Dockerfile", "download_tool.py"] and launched["workspace"] == []
    assert "disable_web_search=false" in launched["command"]
    assert f'allowed_hosts = ["{agents.GEMINI_HOST}", "*.gov"]' in launched["toml"]
    assert 'artifacts = ["/workspace/files", "/workspace/manifest.json"]' in launched["toml"]
    assert "download_tool.py" in launched["toml"] and "mkdir -p /workspace/files" in launched["dockerfile"]
    assert agents.download_note(a).strip().startswith("Download every file with the download_file tool")
    assert agents.download_note(CODEX) == ""


def test_a_public_network_has_no_host_list(launched, tmp_path):
    agents.run(CODEX, tmp_path / "job", "task-1", "Do the work.", files=files(tmp_path), public=True)
    assert 'network_mode = "public"' in launched["toml"] and "allowed_hosts" not in launched["toml"]


def test_settings_a_harness_cannot_serve_are_refused(monkeypatch):
    for key in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(key, "test")
    agents.check(CODEX), agents.check(CLAUDE), agents.check(GEMINI)
    with pytest.raises(ValueError, match="choose one of"):
        agents.check({**CODEX, "agent": "aider"})
    with pytest.raises(ValueError, match="base_url"):
        agents.check({k: v for k, v in CODEX.items() if k != "base_url"})
    with pytest.raises(ValueError, match="only to Google"):
        agents.check({**GEMINI, "base_url": "https://api.example.com"})
    with pytest.raises(ValueError, match="web search"):
        agents.check(CLAUDE, web_search=True)
    monkeypatch.delenv("GEMINI_API_KEY")
    with pytest.raises(ValueError, match="GEMINI_API_KEY is not set"):
        agents.check(GEMINI)


def test_usage_prices_the_tokens_at_the_settings_prices(tmp_path):
    (tmp_path / "result.json").write_text(json.dumps(
        {"agent_result": {"n_input_tokens": 1_500_000, "n_cache_tokens": 500_000, "n_output_tokens": 100_000, "cost_usd": 9.9}}))
    cfg = {"llm": {"model": "default"}, "prices_per_mtok": {
        "default": {"input": 1, "output": 2, "cache_write": 0, "cache_read": 0.1},
        "claude-opus-5-5": {"input": 4, "output": 20, "cache_write": 5, "cache_read": 0.2}}}
    tokens, cost = agents.usage(tmp_path, CLAUDE, cfg)                    # not listed: priced as the default model
    assert tokens == {"input_tokens": 1_000_000, "output_tokens": 100_000, "cache_read_tokens": 500_000}
    assert cost == 1.25
    # only for a Claude model on Anthropic's own API is the harness's own figure taken
    assert agents.usage(tmp_path, {"agent": "claude-code", "model": "claude-opus-5-5"}, cfg)[1] == 9.9


def test_gemini_runs_spread_over_the_keys_and_wait_when_every_key_is_full(monkeypatch):
    import threading
    import time
    for key in ("GEMINI_API_KEY", "GEMINI_API_KEY1"):
        monkeypatch.setenv(key, "test")
    agents.configure({"gemini": {"keys": ["GEMINI_API_KEY", "GEMINI_API_KEY1"], "runs_per_key": 1}})
    held, order = [], []

    def one(i):
        with agents._key(GEMINI) as key:
            held.append(key)
            order.append(("start", i, key, sum(agents._pool["busy"].values())))
            time.sleep(0.2)
        order.append(("end", i))

    threads = [threading.Thread(target=one, args=(i,)) for i in range(3)]
    for t in threads:
        t.start()
        time.sleep(0.02)
    for t in threads:
        t.join()
    assert sorted(held[:2]) == ["GEMINI_API_KEY", "GEMINI_API_KEY1"]          # the first two take one key each
    assert max(busy for kind, *rest in order if kind == "start" for busy in [rest[2]]) <= 2
    third = next(n for n, x in enumerate(order) if x[:2] == ("start", 2))
    assert third > min(order.index(("end", 0)), order.index(("end", 1)))       # it waited for a key to come free
    with agents._key(CODEX) as key:
        assert key is None                                                     # other harnesses take no key
    agents.configure({})


def test_a_gemini_launch_names_its_key(launched, tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY1", "test")
    agents.configure({"gemini": {"keys": ["GEMINI_API_KEY1"], "runs_per_key": 2}})
    agents.run(GEMINI, tmp_path / "job", "judge-1", "Judge.", files=files(tmp_path))
    c = launched["command"]
    assert c[c.index("--api-key-name") + 1] == "GEMINI_API_KEY1"
    agents.configure({})
