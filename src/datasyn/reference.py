"""Stage 3, between the task statement and the rubric: the reference attempt and the statement fix (this project's
addition; GraphForge's revision looks at the teacher's run after the rubric is written, here the task is worked once
before it).

  1. Reference attempt. A model of another family than the one that wrote the task (settings: reference_attempt)
     does the task exactly as the teacher will: the task statement and the workspace files, in the sandbox, nothing
     else. At the end it leaves two more files (prompts/handover.md): handover_note.md, the points where the request
     left a choice open and what else would have been reasonable, and blocked.json, the parts of the request it
     could not do as written, because an input is missing from the files or a stated fact is contradicted by one.
     Nobody checks the attempt; the rubric call sees it as one way of doing the work, not as the answer key.
  2. Statement fix, only when blocked.json is not empty. The program checks each entry: the quoted words of the
     request are on exactly one line of the statement, the named file exists, and for "contradicted" the passage
     quoted from the file really is in it. For an entry that passes, one model call (the settings' rubric model)
     sees that one line with the one permission its kind allows (prompts/statement_fix.md, statement_fix_kinds.md)
     and returns a short before/after. The program checks the edit (it touches the quoted words, adds at most a few
     words, says nothing about the files, adds no file name, keeps every deliverable name) and splices it in;
     otherwise the line stays as it was. There is no retry, and the attempt is not redone after a fix: the teacher
     works the task next anyway.

Everything is written to <task>/reference/: output/ (the attempt's deliverables, note and list), attempt.json (its
run) and fix.json (what was checked and changed).
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from . import agents, llm, prompt, teacher
from .workspace import file_text

MAX_ENTRIES = 3            # more than this is reported as unusual; the attempt is not told a number
EXTRA_WORDS = 12           # how much longer than `before` an `after` may be
ABOUT_FILES = re.compile(r"\b(files?|workspace|folder|data ?room|not (available|provided|included|in the))\b", re.I)
FILENAME = re.compile(r"[\w\-]+\.(?:xlsx|docx|pptx|csv|pdf|html?|json|md|txt)\b", re.I)
FIX_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["before", "after", "reason"],
              "properties": {"before": {"type": "string"}, "after": {"type": "string"}, "reason": {"type": "string"}}}


def attempt(task_dir: Path, task: dict, cfg: dict) -> dict:
    """Run the reference attempt on a task statement. Returns what the rubric call and the fix need: the note, the
    blocked entries, the deliverables' folder, and a record of the run (also written to reference/attempt.json)."""
    a = cfg["reference_attempt"]
    work = task_dir / "reference"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    instruction = task["task_statement"] + teacher.WORKDIR_NOTE + "\n\n" + prompt("handover")
    trial = agents.run(a, work / "run", f"reference-{task_dir.name}", instruction, files=task_dir / "workspace")
    result = json.loads((trial / "result.json").read_text())
    out = work / "output"
    produced = trial / "artifacts" / "workspace" / "output"
    shutil.copytree(produced, out) if produced.is_dir() else out.mkdir()
    note = out / "handover_note.md"
    try:
        blocked = json.loads((out / "blocked.json").read_text())
        blocked_problem = "" if isinstance(blocked, list) else "blocked.json is not a list"
    except (OSError, ValueError) as e:
        blocked, blocked_problem = [], f"blocked.json unreadable: {type(e).__name__}"
    if not isinstance(blocked, list):
        blocked = []
    usage = result.get("agent_result") or {}
    exception = result.get("exception_info")
    record = {"model": a["model"], "files": sorted(p.name for p in out.glob("*")),
              "finished": exception is None,
              "error": None if exception is None else f"{exception.get('exception_type')}: "
                                                      f"{(exception.get('exception_message') or '')[-300:]}",
              "usage": {k: usage.get(k) for k in ("n_input_tokens", "n_cache_tokens", "n_output_tokens")},
              "blocked_entries": len(blocked), "blocked_problem": blocked_problem}
    (work / "attempt.json").write_text(json.dumps(record, indent=1, ensure_ascii=False))
    return {**record, "output": out, "note": note.read_text() if note.exists() else "", "blocked": blocked}


def fix_statement(task_dir: Path, task: dict, attempt: dict, cfg: dict) -> tuple[str, dict]:
    """The task statement after acting on the attempt's blocked entries, and a report (also reference/fix.json).
    An empty list means no model call and the statement as it was."""
    statement = task["task_statement"]
    entries = attempt["blocked"]
    log = [{"problem": attempt["blocked_problem"]}] if attempt["blocked_problem"] else []
    if len(entries) > MAX_ENTRIES:
        log.append({"problem": f"{len(entries)} entries: more than expected"})
    kinds = dict(re.findall(r"^(missing|contradicted):\n(.+?)(?=\n\n\w+:\n|\Z)", prompt("statement_fix_kinds"),
                            re.S | re.M))
    rubric_model = cfg["rubric"]
    lines, taken = statement.split("\n"), set()
    names = [n for d in task["deliverables"] for n in (d["filename"], *d["required_sheets"])]
    for n, e in enumerate(entries, 1):
        i, why = _check_entry(e, lines, task_dir / "workspace")
        if i is not None and i in taken:
            i, why = None, "an earlier entry already changed this line"
        if i is None:
            log.append({"entry": n, "acted": False, "by": "program", "reason": why, "entry_text": e})
            continue
        out = llm.call_json(
            prompt("statement_fix").format(
                line=lines[i], request=e["request"],
                problem=kinds[e["kind"]].strip().format(file=e["file"],
                                                        file_says=" ".join(str(e.get("file_says", "")).split()))),
            FIX_SCHEMA, model=rubric_model["model"], effort=rubric_model["effort"])
        if not out["before"].strip():
            log.append({"entry": n, "acted": False, "by": "model", "reason": out["reason"], "entry_text": e})
            continue
        refused = _check_edit(lines[i], e, out["before"], out["after"])
        new_line = lines[i].replace(out["before"], out["after"], 1)
        if not refused and any(_squash(x) in _squash(lines[i]) and _squash(x) not in _squash(new_line) for x in names):
            refused = "the edit removes a deliverable file name or sheet name"
        if refused:
            log.append({"entry": n, "acted": False, "by": "program", "reason": refused, "proposed": out,
                        "entry_text": e})
            continue
        lines[i] = new_line
        taken.add(i)
        log.append({"entry": n, "acted": True, "before": out["before"], "after": out["after"],
                    "reason": out["reason"], "entry_text": e})
    fixed = "\n".join(lines)
    report = {"entries": len(entries), "changed": fixed != statement, "words_before": len(statement.split()),
              "words_after": len(fixed.split()), "log": log}
    (task_dir / "reference" / "fix.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
    return fixed, report


def _squash(s: str) -> str:
    return " ".join(s.split()).lower()


def _check_entry(e: dict, lines: list[str], workspace: Path) -> tuple[int | None, str]:
    """The line of the statement an entry concerns, or why the entry is not acted on."""
    if not isinstance(e, dict) or e.get("kind") not in ("missing", "contradicted"):
        return None, "not one of the two kinds"
    quote = _squash(str(e.get("request", "")))
    hits = [i for i, line in enumerate(lines) if len(quote) >= 10 and quote in _squash(line)]
    if len(hits) != 1:
        return None, f"the quoted words are on {len(hits)} lines of the statement, not exactly one"
    path = workspace / str(e.get("file", ""))
    if not e.get("file") or not path.is_file():
        return None, "the named file is not in the workspace"
    if e["kind"] == "contradicted":
        says = _squash(str(e.get("file_says", "")))
        if len(says) < 10 or says not in _squash(file_text(path)):
            return None, "the quoted passage of the file is not in the file"
    return hits[0], ""


def _check_edit(line: str, e: dict, before: str, after: str) -> str:
    """Why an edit is refused; empty if it is accepted."""
    if not before or before not in line:
        return "`before` is not a stretch of the line"
    if before == after:
        return "nothing changed"
    if not set(_squash(e["request"]).split()) & set(_squash(before).split()):
        return "`before` does not touch what the analyst quoted"
    if len(after.split()) > len(before.split()) + EXTRA_WORDS:
        return f"`after` is more than {EXTRA_WORDS} words longer than `before`"
    if ABOUT_FILES.search(after) and not ABOUT_FILES.search(before):
        return "`after` talks about the files"
    if set(FILENAME.findall(after)) - set(FILENAME.findall(before)):
        return "`after` adds a file name"
    return ""
