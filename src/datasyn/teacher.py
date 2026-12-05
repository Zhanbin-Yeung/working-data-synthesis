"""Stage 4: the teacher works the task (GraphForge 3.4).

The teacher is a model working as an agent. It sees only the task statement and the workspace files (no node ids,
no file roles, no rubric) and has to hand over the deliverables the task statement asks for. It runs once; batch.py
runs it once more only if the first run handed in no readable deliverable. Nothing about the task or its rubric
changes after the teacher has run.

Its trajectory is the product of this pipeline, so it works through an established agent harness (agents.py; the
settings name it, Codex by default, the harness GraphForge rolled out with) instead of a home-made loop: the tool
calls of the trajectory are then the ones the released GraphForge data contains.

If the teacher cannot run the task, it is tried once more; if that fails too, the run is done with the settings'
teacher_fallback. A run fails when it raises (the endpoint does not answer, Harbor produces nothing) or ends with an
error and no deliverable. A run that hands in something, finished or not, is the teacher's work and stands. When the
endpoint answers that the account has no balance left, there is no second try, and every later run of the process
goes to the fallback directly. Failed runs are kept beside the one that stands (runs/<name>.failed<k>/), and
result.json names the model that did the work.

run() leaves in runs/<name>/:
    output/            the deliverables
    trajectory.json    the conversation as chat messages (assistant messages with tool calls, tool messages with
                       results), converted from the trajectory Harbor records; stage 5 reads it
    result.json        the run's figures: steps, tool calls, tokens, cost, whether it finished
    harbor_job/        everything Harbor recorded, including the trajectory in its own formats
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import threading
from datetime import datetime
from pathlib import Path

from . import agents

WORKDIR_NOTE = ("\n\nThe files for this work are in /workspace, your working directory. Save each deliverable in "
                "/workspace/output/ with exactly the filename requested.")


# what an endpoint says when the account has no money left
NO_BALANCE = re.compile(r"insufficient[ _]?(?:balance|quota|funds)|billing_error|exceeded your current quota|"
                        r"payment required|\b402\b", re.I)
_no_balance = threading.Event()


TRIES = 2                     # tries with the teacher before the fallback


def run(task_dir: Path, run_name: str, cfg: dict) -> dict:
    """Run the teacher on the task's specification, falling back as the module note says. Writes runs/<run_name>/
    and returns result.json."""
    fallback = cfg.get("teacher_fallback")
    if fallback and _no_balance.is_set():
        return _run(task_dir, run_name, cfg, fallback)
    out = task_dir / "runs" / run_name
    for k in range(1, TRIES + 1):
        try:
            result = _run(task_dir, run_name, cfg, cfg["teacher"])
        except Exception as e:                           # the endpoint or Harbor: nothing ran
            if not fallback:
                raise
            result, why = None, f"{type(e).__name__}: {e}"
        else:
            if not fallback or not result["error"] or result["deliverables"]:
                return result
            why = result["error"]
        no_balance = bool(NO_BALANCE.search(why + "\n" + _failure_text(out)))
        if out.exists():
            kept = task_dir / "runs" / f"{run_name}.failed{k}"
            shutil.rmtree(kept, ignore_errors=True)
            out.rename(kept)
        if no_balance:
            _no_balance.set()
            break
    return _run(task_dir, run_name, cfg, fallback)


def _failure_text(out_dir: Path) -> str:
    """What a failed run left to read: Harbor's exception and the agent's own log."""
    parts = []
    for p in out_dir.glob("harbor_job/*/result.json"):
        parts.append(json.dumps((json.loads(p.read_text()).get("exception_info") or {})))
    for p in out_dir.glob("harbor_job/*/agent/*.txt"):
        parts.append(p.read_text(errors="replace")[-20000:])
    return "\n".join(parts)


def _run(task_dir: Path, run_name: str, cfg: dict, t: dict) -> dict:
    spec = json.loads((task_dir / "specification.json").read_text())
    out_dir = task_dir / "runs" / run_name
    files = " ".join(f'"/workspace/output/{d["filename"]}"' for d in spec["deliverable_files_spec"])
    trial = agents.run(
        t, out_dir, task_dir.name, spec["prompt"] + WORKDIR_NOTE + "\n", files=task_dir / "workspace",
        public=t.get("network") == "public",
        test_sh="#!/bin/bash\n# Only checks that every deliverable exists; scoring is done by stage 5 (admission.py).\n"
                f"mkdir -p /logs/verifier\nreward=1\nfor f in {files}; do [ -f \"$f\" ] || reward=0; done\n"
                "echo $reward > /logs/verifier/reward.txt\n")
    harbor_result = json.loads((trial / "result.json").read_text())
    output = out_dir / "output"
    produced = trial / "artifacts" / "workspace" / "output"
    shutil.copytree(produced, output) if produced.exists() else output.mkdir()
    atif_path = trial / "agent" / "trajectory.json"
    atif = json.loads(atif_path.read_text()) if atif_path.exists() else {"steps": [], "agent": {}}
    messages = to_messages(atif)
    (out_dir / "trajectory.json").write_text(json.dumps(
        {"scaffold": atif.get("agent"), "messages": messages}, indent=1, ensure_ascii=False))

    agent_steps = [m for m in messages if m["role"] == "assistant"]
    results = [m["content"] for m in messages if m["role"] == "tool"]
    tokens, cost = agents.usage(trial, t, cfg)
    exception = harbor_result.get("exception_info")
    span = harbor_result.get("agent_execution") or {}
    result = {
        "task": task_dir.name, "run": run_name, "model": t["model"], "effort": t["effort"],
        "scaffold": f"{(atif.get('agent') or {}).get('name')} {(atif.get('agent') or {}).get('version')} via harbor",
        "turns": len(agent_steps), "tool_calls": len(results),
        # Codex ends a command's result with "Process exited with code N" and a file patch's with "Exit code: N"
        "tool_errors": sum(1 for r in results if (m := re.search(r"(?:Process exited with code|Exit code:) (-?\d+)", r))
                           and m.group(1) != "0"),
        "finished": exception is None and bool(agent_steps),
        "error": None if exception is None else f"{exception.get('exception_type')}: "
                                                f"{(exception.get('exception_message') or '')[:300]}",
        "seconds": _seconds(span.get("started_at"), span.get("finished_at")),
        "usage": tokens, "cost_usd": cost,
        "deliverables": sorted(str(x.relative_to(output)) for x in output.rglob("*") if x.is_file()),
        "summary": next((m["content"] for m in reversed(agent_steps) if m["content"]), ""),
        "prompt_sha256": _hash(spec["prompt"]),
    }
    (out_dir / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False))
    return result


def to_messages(atif: dict) -> list[dict]:
    """Harbor's trajectory as chat messages. Harbor records a run in ATIF (its Agent Trajectory Interchange Format),
    a list of steps; they become system and user messages, assistant messages with their reasoning and tool calls,
    and one tool message per tool result."""
    messages = []
    for step in atif.get("steps", []):
        if step.get("source") != "agent":
            messages.append({"role": step.get("source") or "user", "content": step.get("message") or ""})
            continue
        message = {"role": "assistant", "content": step.get("message") or ""}
        if step.get("reasoning_content"):
            message["reasoning_content"] = step["reasoning_content"]
        calls = step.get("tool_calls") or []
        if calls:
            message["tool_calls"] = [{"id": c["tool_call_id"], "type": "function",
                                      "function": {"name": c["function_name"],
                                                   "arguments": json.dumps(c.get("arguments"), ensure_ascii=False)}}
                                     for c in calls]
        messages.append(message)
        for r in (step.get("observation") or {}).get("results") or []:
            content = r.get("content")
            messages.append({"role": "tool", "tool_call_id": r.get("source_call_id"),
                             "content": content if isinstance(content, str) else json.dumps(content)})
    return messages


def _seconds(start: str | None, end: str | None) -> int | None:
    if not start or not end:
        return None
    parse = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))   # noqa: E731
    return round((parse(end) - parse(start)).total_seconds())


def _hash(text: str) -> str:
    """A hash of the task statement a run worked on, whitespace aside."""
    return hashlib.sha256(" ".join(text.split()).encode()).hexdigest()
