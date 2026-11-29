"""Running an agent in the sandbox.

Five roles of the pipeline are agents: the search agent (stage 2), the evidence agent and the reference attempt
(stage 3), the teacher (stage 4) and the judges (stage 5). Each has a block of settings of the same shape:

    agent           the harness: codex, claude-code or gemini-cli
    model, effort   the model and its reasoning effort
    timeout_sec     how long one run may take
    base_url, api_key_name      the model endpoint and the name of the key in .env, where the harness needs them
    context_window              the model's context window, where the harness has to be told

so a role changes harness or model in the settings file, not in code. run() is the one way an agent is started.
It writes a Harbor task (Harbor is an open-source framework that runs agent harnesses on tasks in containers) and
calls `harbor run`: the agent works in a container of the sandbox image, with the files it is given in /workspace,
and reaches nothing on the network but its model endpoint and the hosts the role allows. Whatever it leaves in
/workspace/output comes back.

What a harness can talk to is a property of the harness, not a setting:

    codex         an endpoint with OpenAI's Responses API (base_url, api_key_name, context_window)
    claude-code   Anthropic's API, or another provider's Anthropic-format endpoint (base_url, api_key_name)
    gemini-cli    Google's Gemini API only (GEMINI_API_KEY)

check() refuses settings a harness cannot serve before anything is started. Which role has actually run on which
harness is listed in docs/design.md; a combination that is not listed there is allowed but untried.

Google limits input tokens per minute per project, and one Gemini agent can use most of a minute's limit. The
settings may list several Gemini keys of different projects (gemini.keys) and how many Gemini agents may run on one
key at once (gemini.runs_per_key); each Gemini run takes the least busy key and waits while every key is full.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from .config import ROOT, price

SANDBOX_IMAGE = "datasyn-sandbox:0.5"            # docker/sandbox/Dockerfile
HARBOR_AGENTS = Path(__file__).parent / "harbor_agents"     # files Harbor or the sandbox loads; nothing imports them
ROLES = ("search_agent", "evidence_agent", "reference_attempt", "teacher")     # and each entry of `judges`

TASK_TOML = """schema_version = "1.4"
artifacts = {artifacts}

[task]
name = "graphforge/{name}"
version = "1.0.0"
description = ""
authors = []
keywords = []

[metadata]

[verifier]
timeout_sec = 120.0
environment_mode = "shared"
collect = []

[verifier.env]

[agent]
timeout_sec = {timeout}

[environment]
network_mode = "{network_mode}"
{allowed_hosts}build_timeout_sec = 900.0
os = "linux"
mcp_servers = {mcp}

[environment.env]

[solution.env]
"""
# Harbor's verifier script: the run counts as done when it left something in /workspace/output. What the run is
# worth is decided by the stage that started it, not here.
LEFT_OUTPUT = ("#!/bin/bash\nmkdir -p /logs/verifier\n[ -n \"$(ls -A /workspace/output 2>/dev/null)\" ] && echo 1 > "
               "/logs/verifier/reward.txt || echo 0 > /logs/verifier/reward.txt\n")


def run(a: dict, job: Path, name: str, instruction: str, *, files: Path | None = None, hosts: list[str] = (),
        public: bool = False, web_search: bool = False, downloads: bool = False,
        artifacts: list[str] = ("/workspace/output",), test_sh: str = LEFT_OUTPUT) -> Path:
    """Run the agent of the settings `a` once on an instruction. Returns the folder of the Harbor trial: result.json,
    agent/trajectory.json and artifacts/workspace/ with what the agent left. Everything is written under `job`,
    which is emptied first.

    files        a folder whose content becomes /workspace
    hosts        hosts the container may reach besides the model endpoint; public=True lifts the restriction
    web_search   let the agent use its harness's web search tool
    downloads    the agent's job is to download files into /workspace/files (the search agent)
    artifacts    the paths Harbor brings back
    test_sh      Harbor's verifier script
    """
    check(a, web_search)
    if a.get("base_url"):
        check_endpoint(a["base_url"])
    with _key(a) as key:
        return _run(a, key, job, name, instruction, files, hosts, public, web_search, downloads, artifacts, test_sh)


def _run(a, key, job, name, instruction, files, hosts, public, web_search, downloads, artifacts, test_sh) -> Path:
    shutil.rmtree(job, ignore_errors=True)
    task = job / "harbor_task"
    env = task / "environment"
    env.mkdir(parents=True)
    (task / "tests").mkdir()
    h = HARNESSES[a["agent"]]({**a, "api_key_name": key} if key else a, env, web_search, downloads)
    if files is not None:
        shutil.copytree(files, env / "workspace")
    place = ("RUN mkdir -p /workspace/files && chmod 777 /workspace/files\n" if downloads else
             "COPY workspace/ /workspace/\nRUN mkdir -p /workspace/output\n")
    # the harness is installed while the image is built: at run time the container reaches only the model endpoint
    (env / "Dockerfile").write_text(f"FROM {SANDBOX_IMAGE}\nUSER root\n{h['install']}{place}WORKDIR /workspace\n")
    (task / "instruction.md").write_text(instruction)
    allowed = json.dumps([h["host"], *hosts])
    (task / "task.toml").write_text(TASK_TOML.format(
        name=name, timeout=float(a["timeout_sec"]), artifacts=json.dumps(list(artifacts)),
        network_mode="public" if public else "allowlist",
        allowed_hosts="" if public else f"allowed_hosts = {allowed}\n", mcp=h.get("mcp", "[]")))
    (task / "tests" / "test.sh").write_text(test_sh)
    proc = subprocess.run(
        [_harbor(), "run", "-p", str(task), *h["args"], "-o", str(job), "--job-name", "harbor_job",
         "-n", "1", "-y", "--quiet"], capture_output=True, text=True,
        env={**os.environ, **h["env"]} if h.get("env") else None)
    shutil.rmtree(env / "workspace", ignore_errors=True)            # a copy of the files
    trials = [p.parent for p in (job / "harbor_job").glob("*/result.json")]
    if not trials:
        raise RuntimeError(f"harbor produced no trial:\n{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")
    return trials[0]


def usage(trial: Path, a: dict, cfg: dict) -> tuple[dict, float]:
    """The tokens a finished run used and what they cost at the settings' prices. Only for a Claude model on
    Anthropic's own API is the cost Claude Code reports taken instead (it also counts the cache writes); for any
    other model Claude Code prices its report at Anthropic's rates."""
    used = json.loads((trial / "result.json").read_text()).get("agent_result") or {}
    cached = used.get("n_cache_tokens") or 0
    tokens = {"input_tokens": (used.get("n_input_tokens") or 0) - cached,
              "output_tokens": used.get("n_output_tokens") or 0, "cache_read_tokens": cached}
    p = price(cfg, a["model"])
    cost = (tokens["input_tokens"] * p["input"] + tokens["output_tokens"] * p["output"]
            + tokens["cache_read_tokens"] * p["cache_read"]) / 1e6
    if a["agent"] == "claude-code" and not a.get("base_url") and used.get("cost_usd") is not None:
        cost = used["cost_usd"]
    return tokens, round(cost, 4)


# ---------- the harnesses ----------
# Each takes the role's settings and the build folder of the image, and returns what run() needs: the lines that
# install it in the image, the host of its model endpoint, its arguments to `harbor run`, and optionally
# environment variables for Harbor and MCP servers for the task.

MODEL_CATALOG_PATH = "/opt/codex/model_catalog.json"


def _codex(a: dict, env: Path, web_search: bool, downloads: bool) -> dict:
    """Codex, the harness GraphForge rolled out with; it is in the sandbox image. Codex takes each model's context
    window from a catalog of models it knows; for any other model it assumes 272,000 tokens and compacts the history
    through an OpenAI-only endpoint, which fails on other providers. So it is given a catalog entry for the model:
    the settings Codex itself uses for an unknown model (codex_model.json, taken from a run of Codex 0.169.0) with
    the model's name and context window filled in."""
    model = {**json.loads((Path(__file__).parent / "codex_model.json").read_text()), "slug": a["model"],
             "display_name": a["model"], "context_window": a["context_window"],
             "max_context_window": a["context_window"]}
    config = {"model_catalog_json": MODEL_CATALOG_PATH}
    if web_search:
        # A web search tool served by the model provider (Codex 0.164 and later: the standalone_web_search feature
        # and a provider entry that says it supports it; DeepSeek documents this for its endpoint). Searching goes
        # through the model endpoint, so the container needs no further host for it.
        model["supports_search_tool"] = True
        config |= {"suppress_unstable_features_warning": True, "features": {"standalone_web_search": True},
                   "model_provider": "deepseek",
                   "model_providers": {"deepseek": {"name": "deepseek", "base_url": a["base_url"],
                                                    "wire_api": "responses", "env_key": a["api_key_name"],
                                                    "supports_standalone_web_search": True}}}
    (env / "model_catalog.json").write_text(json.dumps({"models": [model]}))
    return {"install": f"COPY model_catalog.json {MODEL_CATALOG_PATH}\n", "host": urlsplit(a["base_url"]).hostname,
            "args": ["-a", "codex", "-m", a["model"], "--base-url", a["base_url"], "--api-key-name", a["api_key_name"],
                     "--env-file", str(ROOT / ".env"), "--ak", f"reasoning_effort={a['effort']}",
                     "--ak", f"config={json.dumps(config)}",
                     # Harbor turns an agent's web search off when the network is restricted
                     *(["--ak", "disable_web_search=false"] if web_search else [])]}


def _claude_code(a: dict, env: Path, web_search: bool, downloads: bool) -> dict:
    """Claude Code. A Claude model uses ANTHROPIC_API_KEY and may give max_budget_usd (the most one run may spend;
    Claude Code counts at Anthropic's rates, so it means nothing for another model). Another provider's model gives
    base_url (its Anthropic-format endpoint) and api_key_name; a context_window of 1M or more puts "[1m]" after the
    model name, which is how Claude Code is told, and auto_compact_window sets CLAUDE_CODE_AUTO_COMPACT_WINDOW."""
    model, extra = a["model"], []
    if a.get("base_url"):
        model += "[1m]" if (a.get("context_window") or 0) >= 1_000_000 else ""
        extra += ["--base-url", a["base_url"], "--api-key-name", a["api_key_name"]]
    if a.get("auto_compact_window"):
        extra += ["--ae", f"CLAUDE_CODE_AUTO_COMPACT_WINDOW={a['auto_compact_window']}"]
    if a.get("max_budget_usd"):
        extra += ["--ak", f"max_budget_usd={a['max_budget_usd']}"]
    return {"install": "RUN npm install -g @anthropic-ai/claude-code\n",
            "host": urlsplit(a["base_url"]).hostname if a.get("base_url") else "api.anthropic.com",
            "args": ["-a", "claude-code", "-m", model, *extra, "--env-file", str(ROOT / ".env"),
                     "--ak", f"reasoning_effort={a['effort']}", "--ak", "disable_web_search=true"]}


GEMINI_HOST = "generativelanguage.googleapis.com"
# Gemini CLI is pinned to one version and three of its constants are raised when the image is built; none of them
# can be set from outside. The build fails if a constant is not where this version has it, so another version is
# never taken on unpatched.
#   - Two thresholds past which it rewrites earlier turns before each request (older tool outputs replaced by a
#     placeholder, older tool results cut to 2 KB). A rewritten turn makes the request differ from the last one
#     before its end, so the API's cache stops matching and most of a long run is billed as fresh input. It still
#     compresses the history when it nears the model's context limit.
#   - The longest wait it accepts before a retry (30 s). When the API asks for a longer wait, as Google's per-minute
#     token limit does, it gives up instead of waiting; raised to 180 s.
GEMINI_CLI_VERSION = "0.70.0"
GEMINI_INSTALL = (
    f"RUN npm install -g @google/gemini-cli@{GEMINI_CLI_VERSION} && B=$(npm root -g)/@google/gemini-cli/bundle && "
    "sed -i -e 's/DEFAULT_TOOL_PROTECTION_THRESHOLD = 5e4;/DEFAULT_TOOL_PROTECTION_THRESHOLD = 1e12;/' "
    "-e 's/DEFAULT_MIN_PRUNABLE_TOKENS_THRESHOLD = 3e4;/DEFAULT_MIN_PRUNABLE_TOKENS_THRESHOLD = 1e12;/' "
    "-e 's/COLLAPSE_HISTORY_BYTE_THRESHOLD = 256 \\* 1024;/COLLAPSE_HISTORY_BYTE_THRESHOLD = 1e15;/' "
    "-e 's/maxDelayMs: 3e4,/maxDelayMs: 18e4,/' $B/*.js && "
    "grep -q 'DEFAULT_TOOL_PROTECTION_THRESHOLD = 1e12;' $B/*.js && grep -q 'COLLAPSE_HISTORY_BYTE_THRESHOLD = 1e15;' $B/*.js && "
    "grep -q 'maxDelayMs: 18e4,' $B/*.js && "
    "! grep -q 'DEFAULT_TOOL_PROTECTION_THRESHOLD = 5e4;\\|COLLAPSE_HISTORY_BYTE_THRESHOLD = 256 \\* 1024;\\|maxDelayMs: 3e4,' $B/*.js\n")
DOWNLOAD_TOOL_PATH = "/opt/datasyn/download_tool.py"
# What a role tells an agent that has to download files (see download_note)
DOWNLOAD_TOOL_NOTE = ("Download every file with the download_file tool, which saves it into /workspace/files/; a shell "
                      "command that uses an address taken from a search result or a page is refused. To read a web "
                      "page, download it the same way and read the saved file; delete what you do not keep.")


def _gemini_cli(a: dict, env: Path, web_search: bool, downloads: bool) -> dict:
    """Google's Gemini CLI, with the key the pool gives (GEMINI_API_KEY if the settings list none). It runs through this project's subclass of Harbor's agent
    (harbor_agents/gemini_cli_preinstalled.py), which uses the Gemini CLI already in the image and goes on after an
    empty reply. Its web search is Google's own and runs through the Gemini API, so what it reads is not held to
    the allowed hosts; what it downloads still leaves through the sandbox. In a run nobody watches it refuses any
    shell command with an address it found on the web, so for downloads it gets a small tool of its own, served
    over MCP (harbor_agents/download_tool.py)."""
    out = {"install": GEMINI_INSTALL, "host": GEMINI_HOST,
           # Harbor reads the provider from LiteLLM's prefix: a bare name is taken as Vertex AI (which needs a Google
           # Cloud project), "google/" is not split off (the API answers 404); "gemini/" is the Gemini API with the key
           "args": ["-a", "gemini_cli_preinstalled:GeminiCliPreinstalled",
                    "-m", a["model"] if "/" in a["model"] else f"gemini/{a['model']}",
                    "--env-file", str(ROOT / ".env"), "--api-key-name", a.get("api_key_name") or "GEMINI_API_KEY",
                    "--ak", f"reasoning_effort={a['effort']}",
                    "--ak", f"disable_web_search={'false' if web_search else 'true'}"],
           "env": {"PYTHONPATH": os.pathsep.join(filter(None, [str(HARBOR_AGENTS), os.environ.get("PYTHONPATH")]))}}
    if downloads:
        shutil.copy(HARBOR_AGENTS / "download_tool.py", env / "download_tool.py")
        out["install"] += f"COPY download_tool.py {DOWNLOAD_TOOL_PATH}\n"
        out["mcp"] = f'[{{name = "files", transport = "stdio", command = "python3", args = ["{DOWNLOAD_TOOL_PATH}"]}}]'
    return out


HARNESSES = {"codex": _codex, "claude-code": _claude_code, "gemini-cli": _gemini_cli}


def download_note(a: dict) -> str:
    """What to add to the instruction of an agent that has to download files, for this harness."""
    return " " + DOWNLOAD_TOOL_NOTE if a["agent"] == "gemini-cli" else ""


# ---------- Gemini keys ----------

_pool = {"keys": ["GEMINI_API_KEY"], "per_key": None, "busy": {}}
_free = threading.Condition()


def configure(cfg: dict) -> None:
    """Take the Gemini keys and the number of runs allowed on each from the settings (section `gemini`)."""
    g = cfg.get("gemini") or {}
    with _free:
        _pool.update(keys=list(g.get("keys") or ["GEMINI_API_KEY"]), per_key=g.get("runs_per_key"),
                     busy={k: 0 for k in g.get("keys") or ["GEMINI_API_KEY"]})


def gemini_keys() -> list[str]:
    return list(_pool["keys"])


@contextmanager
def _key(a: dict):
    """For a Gemini CLI run, the name of the key it runs on, held while it runs; None for any other harness."""
    if a["agent"] != "gemini-cli":
        yield None
        return
    with _free:
        while True:
            key = min(_pool["keys"], key=lambda k: _pool["busy"].get(k, 0))
            if _pool["per_key"] is None or _pool["busy"].get(key, 0) < _pool["per_key"]:
                break
            _free.wait()
        _pool["busy"][key] = _pool["busy"].get(key, 0) + 1
    try:
        yield key
    finally:
        with _free:
            _pool["busy"][key] -= 1
            _free.notify_all()


# ---------- settings ----------

def check(a: dict, web_search: bool = False) -> None:
    """Refuse settings the harness cannot serve, saying what to change."""
    harness = a.get("agent")
    if harness not in HARNESSES:
        raise ValueError(f"agent {harness!r}: choose one of {', '.join(HARNESSES)}")
    missing = [k for k in ("model", "effort", "timeout_sec") if not a.get(k)]
    key = a.get("api_key_name")
    if harness == "codex":
        missing += [k for k in ("base_url", "api_key_name", "context_window") if not a.get(k)]
    elif harness == "claude-code":
        if a.get("base_url") and not key:
            missing.append("api_key_name")
        key = key or "ANTHROPIC_API_KEY"
        if web_search:
            raise ValueError("web search is wired for codex and gemini-cli only; claude-code runs with it off")
    else:
        if a.get("base_url"):
            raise ValueError("gemini-cli talks only to Google's Gemini API: remove base_url, or use codex or "
                             "claude-code for another endpoint")
        key = None
    if missing:
        raise ValueError(f"the settings of a {harness} agent ({a.get('model')}) lack: {', '.join(missing)}")
    for k in [key] if key else gemini_keys():
        if not os.environ.get(k):
            raise ValueError(f"{k} is not set (put it in {ROOT / '.env'}); the {harness} agent on {a['model']} needs it")


def roles(cfg: dict) -> dict[str, dict]:
    """Every agent role of the settings with its block: the four single roles and each judge."""
    return ({r: cfg[r] for r in ROLES} | {f"judges[{i}]": j for i, j in enumerate(cfg["judges"])}
            | ({"teacher_fallback": cfg["teacher_fallback"]} if cfg.get("teacher_fallback") else {}))


def check_all(cfg: dict) -> None:
    """check() for every role, so that a task does not find out at stage 5 that its judge cannot start."""
    configure(cfg)
    for role, a in roles(cfg).items():
        try:
            check(a, web_search=role == "search_agent" and bool(a.get("web_search")))
        except ValueError as e:
            raise SystemExit(f"settings, {role}: {e}") from None


# ---------- model endpoints on this machine ----------
# A model endpoint that listens only on the host's 127.0.0.1 (a local proxy) cannot be reached from a container,
# where 127.0.0.1 is the container itself. `datasyn forward` listens on the host's address on Docker's default bridge,
# at the endpoint's port + FORWARD_OFFSET, and passes each connection through; the settings give the agent that
# address (http://172.17.0.1:18080/v1 for a proxy on port 8080).
DOCKER_HOST_IP = "172.17.0.1"
FORWARD_OFFSET = 10000


def forward(cfg: dict) -> None:
    """Forward, until stopped, every local endpoint the settings' agents point at."""
    import asyncio
    ports = sorted({urlsplit(a["base_url"]).port - FORWARD_OFFSET for a in roles(cfg).values()
                    if a.get("base_url") and urlsplit(a["base_url"]).hostname == DOCKER_HOST_IP})
    if not ports:
        raise SystemExit(f"no agent in the settings has a base_url on {DOCKER_HOST_IP}: nothing to forward")

    async def pipe(reader, writer):
        try:
            while data := await reader.read(65536):
                writer.write(data)
                await writer.drain()
        finally:
            writer.close()

    def handler(port: int):
        async def handle(client_reader, client_writer):
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            await asyncio.gather(pipe(client_reader, writer), pipe(reader, client_writer), return_exceptions=True)
        return handle

    async def main():
        servers = [await asyncio.start_server(handler(p), DOCKER_HOST_IP, p + FORWARD_OFFSET) for p in ports]
        print("forwarding", ", ".join(f"{DOCKER_HOST_IP}:{p + FORWARD_OFFSET} -> 127.0.0.1:{p}" for p in ports),
              flush=True)
        await asyncio.gather(*(s.serve_forever() for s in servers))

    asyncio.run(main())


def check_endpoint(url: str) -> None:
    """Fail early, with the fix, when an agent is given a forwarded address and nothing is forwarding."""
    import socket
    u = urlsplit(url)
    if u.hostname != DOCKER_HOST_IP:
        return
    try:
        socket.create_connection((u.hostname, u.port), timeout=5).close()
    except OSError:
        raise RuntimeError(f"nothing answers at {u.hostname}:{u.port}; start the forwarding first: "
                           f"datasyn forward --config <settings>") from None


def _harbor() -> str:
    found = shutil.which("harbor") or str(Path.home() / ".local" / "bin" / "harbor")
    if not Path(found).exists():
        raise RuntimeError("harbor is not installed (uv tool install harbor)")
    return found
