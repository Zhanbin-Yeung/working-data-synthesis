"""Stage 5: artifact-level admission (GraphForge 3.5).

A trajectory is admitted only if its deliverables exist, do everything the task statement asks and state nothing
wrong on what is checked. The decision is this project's own; the paper admits on a weighted score (Q > 0.90). How
the rule came about, with the figures behind it, is in docs/design.md, section 6.

  1. Deterministic checks, by program: every required file is in output/ under the required name, opens, has the
     required sheets, has formulas where live formulas are required, and no formula cell ends in an Excel error
     (#REF!, #DIV/0!, ...) after recalculation. Workbooks are recalculated with
     LibreOffice first, so formula results are real; a presentation is read as text through its PDF.
  2. Trajectory cleaning, by program. It looks only for faults in the process that training would teach, that the
     criteria (which read the deliverables alone) cannot see, and that a program finds reliably: the run must have
     finished on its own within the time limit, and must not make the same call with the same result more than 3
     times (waiting on a running command does not count). The paper also discards runs for excessive tool use, high
     tool-failure rates and repeated truncation; this project does not, because a long run is what a hard task takes,
     a failed call followed by a fix is worth learning, and a failure that repeats is caught by the repeat check.
  3. Agent judges (prompts/judge_agent.md), as in the paper: an agent in the sandbox with the workspace files, the
     deliverables as handed over and their text renderings, the criteria and the evidence nodes. For each criterion
     it says whether it is met (yes or no: each criterion is one statement, so there is no partial credit; the
     paper's judge gives a fraction) and whether anything on it is wrong (the workspace files or the deliverables' own
     figures show it false) or only missing. A "wrong" gives the words of the deliverable that are false, and what
     shows them false and where: a workspace file or another place in the deliverables, never the source facts or
     the criteria, which a model wrote. It scores three lists in one pass:
     - the checklist (checklist(): s1, s2, ...): the task statement itself, cut by the program into its sentences
       and list items, word for word (statement_lines). For each line the judge says whether the deliverables do
       what it asks. No model writes or chooses these lines.
     - the task's detailed criteria (c1, c2, ..., written per task in stage 3 from the evidence graph).
     - two fixed ones, the same for every task (FIXED_CRITERIA).
     Every judge of the settings scores the same lists at the same time, each in its own sandbox, and their
     verdicts are merged (_merge): a criterion is met if any judge finds it met, and wrong if any finds it wrong.
     One judge alone finds some of a run's small errors and misses others; and a judge that finds something met
     names where it is, while one that finds it not met points at nothing.
  4. Decision. Admitted if the checks in 1 and 2 pass, every checklist line is met, and nothing is wrong
     (_verify): a wrong vetoes when the program finds its quote in the deliverables and it names a workspace file
     or a deliverable as what shows it false. One that rests on a source fact or a criterion does not: those are a
     model's reading of the files, and a criterion can fix one answer where the statement leaves the way open.
     The program checks where the judge says the error is shown, not the words it copies from there: judges
     paraphrase what they read in a PDF, so a check on the exact words lets real errors through. Anything else
     flagged is listed for a person. The detailed criteria are recorded (detail_coverage) and do not otherwise decide.

Number search, for the record only (this project's addition): for each numeric criterion the program looks for the
code-computed expected number among all numbers in the deliverables. The judge is not told the result. Where the
judge finds a numeric criterion met whose number the program could not find, the criterion is listed under
"judge_and_program_disagree" so a person can look. The search cannot tell a right number in the wrong place from a
right one, so it is a list to read, not a check.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import agents, llm, prompt
from .agents import SANDBOX_IMAGE
from .workspace import file_text

SCALES =[1, 1e3, 1e6, 1e-3, 1e-6, 100, 0.01]     # thousands for millions, a percentage as a fraction, and so on
# The two criteria every task carries besides its own. What a task's criteria cannot ask about, because they are
# written before the deliverables exist, is what the deliverables say on their own: f1 holds their summaries and
# conclusions to their own figures, f2 holds what they give as a file's content to the file. The second half of f2
# is for a figure the deliverable works out itself (a margin, a share): where the statement names only a subject,
# which figure to give is the deliverable's choice, and nothing else checks it.
FIXED_CRITERIA = [
    {"criterion_id": "f1", "description": "Where the deliverables sum up, compare or draw a conclusion from figures or "
                                          "findings that they themselves present, the statement agrees with what they present."},
    {"criterion_id": "f2", "description": "Where the deliverables give a figure, a date or another fact as what a "
                                          "workspace file states, the file states it; and where they give a figure "
                                          "as worked out from figures a workspace file states, it follows from them."},
]
# What the judge writes (prompts/judge_agent.md). `wrong` and `quote` are not in "required": an entry without them is
# still a score, read as not wrong; the report counts such entries, since a wrong without a quote cannot veto.
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "scores": {"type": "array", "items": {
            "type": "object",
            "properties": {"criterion_id": {"type": "string"}, "met": {"type": "boolean"},
                           "wrong": {"type": "boolean"}, "quote": {"type": "string"}, "shown_by": {"type": "string"},
                           "shown_in": {"type": "string"},
                           "reason": {"type": "string"}},
            "required": ["criterion_id", "met", "reason"], "additionalProperties": False}},
    },
    "required": ["scores"], "additionalProperties": False,
}


def admit(task_dir: Path, run_name: str, cfg: dict) -> dict:
    """Judge one run against the task's current specification. Writes and returns admission.json."""
    spec = json.loads((task_dir / "specification.json").read_text())
    graph = json.loads((task_dir / "evidence_graph.json").read_text())
    run_dir = task_dir / "runs" / run_name
    result = json.loads((run_dir / "result.json").read_text())
    trajectory = json.loads((run_dir / "trajectory.json").read_text())["messages"]

    rendered, checks = deterministic_checks(spec["deliverable_files_spec"], run_dir / "output")
    behavior = trajectory_checks(result, trajectory)
    criteria, asked = spec["rubric_json"]["criteria"], checklist(spec)
    numbers = deliverable_numbers(rendered)               # for the record only: see the module note
    search = {c["criterion_id"]: _found(c["expected_value"], numbers)
              for c in criteria if c.get("expected_value") is not None}

    report = {"task": task_dir.name, "run": run_name, "deterministic_checks": checks, "trajectory_checks": behavior,
              "number_search": {"found": sum(search.values()), "of": len(search)}}
    if not rendered:
        report |= {"coverage": None, "admitted": False, "reason": "no readable deliverable"}
    else:
        judges = cfg["judges"]
        with ThreadPoolExecutor(len(judges)) as ex:
            each = list(ex.map(lambda j: _judge_by_agent(task_dir, run_dir, spec, graph, rendered, cfg, j), judges))
        sources = {f["workspace_path"]: file_text(task_dir / "workspace" / f["workspace_path"])
                   for f in spec["reference_files_spec"]}
        judged = _merge(each, rendered, sources)
        report |= _score(asked, criteria, judged, search)
        report |= _wrong(judged)
        passed = all(c["ok"] for c in checks) and all(c["ok"] for c in behavior)
        failed = ([] if passed else ["deterministic or trajectory check failed"]) + (
            ["a deliverable states something wrong"] if report["wrong"] else []) + (
            [f"the statement asks for what is not done: {', '.join(report['checklist_unmet'])}"]
            if report["checklist_unmet"] else []) + (
            [] if asked else ["no checklist: the task statement is empty"])
        report["admitted"] = not failed
        report["reason"] = "; ".join(failed) or "admitted"
        report["judge"] = {"model": " + ".join(j["model"] for j in each), "by": "agent", **judged["usage"],
                           "judges": [{"model": j["model"], **j["usage"]} for j in each]}
    (task_dir / "admission.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
    return report


# ---------- 1. deterministic checks ----------

def deterministic_checks(deliverables: list[dict], output: Path) -> tuple[dict[str, str], list[dict]]:
    """Returns the deliverables rendered as text (filename -> text) and the list of checks with their outcome."""
    rendered, checks = {}, []

    def check(name: str, ok: bool, detail: str = "") -> bool:
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        return ok

    for d in deliverables:
        path = output / d["filename"]
        if not check(f"{d['filename']} exists", path.is_file(),
                     "" if path.is_file() else f"output/ has {sorted(p.name for p in output.glob('*'))}"):
            continue
        try:
            if d["type"] == "xlsx":
                readable = recalculate(path)
            elif d["type"] == "pptx":          # read through its PDF: slide text in reading order
                readable = to_pdf(path)
                if readable is None:
                    raise ValueError("LibreOffice could not convert the presentation")
            else:                              # docx, pdf, md, csv: file_text reads them as they are
                readable = path
            rendered[d["filename"]] = _csv_text(path) if d["type"] == "csv" else file_text(readable)
        except Exception as e:
            check(f"{d['filename']} opens", False, f"{type(e).__name__}: {e}")
            continue
        check(f"{d['filename']} opens", True)
        if d["type"] == "xlsx":
            from openpyxl import load_workbook
            wb = load_workbook(path)
            have = {s.strip().lower() for s in wb.sheetnames}
            missing = [s for s in d["required_sheets"] if s.strip().lower() not in have]
            check(f"{d['filename']} has the required sheets", not missing, f"missing {missing}" if missing else "")
            if d["requires_live_formulas"]:
                n = sum(1 for ws in wb.worksheets for row in ws.iter_rows() for c in row
                        if isinstance(c.value, str) and c.value.startswith("="))
                check(f"{d['filename']} has live formulas", n > 0, f"{n} formula cells")
            errors = formula_errors(path, readable)
            check(f"{d['filename']} has no formula errors after recalculation", not errors,
                  f"{len(errors)} cells: {', '.join(errors[:10])}" if errors else "")
    return rendered, checks


EXCEL_ERRORS = {"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!"}


def formula_errors(original: Path, recalculated: Path) -> list[str]:
    """The formula cells of the workbook as handed over whose recalculated value is an Excel error, as
    "Sheet!A1: #REF!". Only formulas count: a text cell that happens to read "#N/A" is data."""
    from openpyxl import load_workbook
    formulas = load_workbook(original)
    values = load_workbook(recalculated, data_only=True)
    found = []
    for ws in formulas.worksheets:
        if ws.title not in values.sheetnames:
            continue
        shown = values[ws.title]
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith("="):
                    v = shown[c.coordinate].value
                    if isinstance(v, str) and v in EXCEL_ERRORS:
                        found.append(f"{ws.title}!{c.coordinate}: {v}")
    return found


def _csv_text(path: Path) -> str:
    """A CSV deliverable with its cells separated by " | ". Read raw, the comma between two cells looks like a
    thousands separator, and "1,4500.25" would be searched as the one number 14500.25."""
    import csv
    with path.open(newline="", errors="replace") as f:
        return "\n".join(" | ".join(row) for row in csv.reader(f))


# How long LibreOffice may take to recalculate a workbook or convert a presentation. A 28 MB workbook of a teacher
# run took 318 s; past the limit the deliverable counts as not opening, which also makes the teacher work it again.
CONVERT_TIMEOUT_SEC = 1800


def recalculate(xlsx: Path) -> Path:
    """A copy of the workbook with every formula recalculated by LibreOffice (in the sandbox image, no network).
    A workbook written by a Python library has formulas but no results until a spreadsheet engine opens it."""
    out = xlsx.parent / "_recalculated"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    subprocess.run(["docker", "run", "--rm", "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}",
                    "-e", "HOME=/tmp", "-v", f"{xlsx.parent.resolve()}:/work", SANDBOX_IMAGE, "soffice", "--headless",
                    "--convert-to", "xlsx", "--outdir", "/work/_recalculated", f"/work/{xlsx.name}"],
                   capture_output=True, text=True, timeout=CONVERT_TIMEOUT_SEC, check=True)
    return out / xlsx.name


def to_pdf(document: Path) -> Path | None:
    """A presentation as PDF (LibreOffice in the sandbox image), whose text is then read page by page. None if the
    conversion fails."""
    out = document.parent / "_pdf"
    out.mkdir(exist_ok=True)
    pdf = out / (document.stem + ".pdf")
    pdf.unlink(missing_ok=True)              # only this file's old PDF: another deliverable's may be in the folder
    proc = subprocess.run(["docker", "run", "--rm", "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}",
                           "-e", "HOME=/tmp", "-v", f"{document.parent.resolve()}:/work", SANDBOX_IMAGE, "soffice",
                           "--headless", "--convert-to", "pdf", "--outdir", "/work/_pdf", f"/work/{document.name}"],
                          capture_output=True, text=True, timeout=CONVERT_TIMEOUT_SEC)
    return pdf if proc.returncode == 0 and pdf.exists() else None


# ---------- 2. trajectory cleaning ----------

# Codex starts a command's result with a chunk id and the wall time, which differ on every call even when the
# output is the same
VOLATILE_HEADER = re.compile(r"^(?:Chunk ID: \S+\n)?Wall time: [\d.]+ seconds\n")
SLEEP = re.compile(r"^\s*(?:cd [^\n;&]+(?:&&|;)\s*)?sleep\s+\d|\bdo\s+sleep\s+\d")


def _is_poll(name: str, arguments: str) -> bool:
    """Whether a call only waits on a running command: reads its new output without writing to it, or sleeps.
    Waiting is done by repeating such a call, so it is not counted as repeating."""
    try:
        args = json.loads(arguments or "{}")
    except ValueError:
        return False
    if not isinstance(args, dict):
        return False
    if name == "write_stdin":
        return not args.get("chars")
    return name == "exec_command" and bool(SLEEP.search(str(args.get("cmd") or "")))


def trajectory_checks(result: dict, messages: list[dict]) -> list[dict]:
    # the same call with the same result, again and again; rerunning a script after editing it gives a new result
    # each time and does not count
    results = {m["tool_call_id"]: VOLATILE_HEADER.sub("", m["content"]) for m in messages if m["role"] == "tool"}
    calls = Counter((c["function"]["name"], c["function"]["arguments"], results.get(c["id"]))
                    for m in messages if m["role"] == "assistant" for c in m.get("tool_calls", [])
                    if not _is_poll(c["function"]["name"], c["function"]["arguments"]))
    top = calls.most_common(1)
    repeated = top[0][1] if top else 0
    return [
        {"check": "the run finished on its own, within the time limit", "ok": result["finished"] and not result["error"],
         "detail": result["error"] or f"{result['turns']} steps, {result['tool_calls']} tool calls"},
        {"check": "no call repeated with the same result more than 3 times (waiting excluded)", "ok": repeated <= 3,
         "detail": f"most repeated: {repeated}x" + (f" ({top[0][0][0]})" if repeated > 1 else "")},
    ]


# ---------- what a model call is shown of a deliverable ----------

MAX_SHOWN_CHARS = 600_000      # about 150,000 tokens of deliverables


def excerpt(rendered: dict[str, str]) -> dict[str, str]:
    """The rendered deliverables as a model can be shown them. A deliverable that carries a large data table renders
    to more text than fits a model's context (one run handed over a 1.4-million-token workbook), so when the
    deliverables together exceed MAX_SHOWN_CHARS, each long workbook sheet is cut to its first and last rows, with
    a line saying how many rows were left out; other long text is cut to its beginning and end the same way. Used
    where the reference attempt is shown to the rubric call; the program's own checks run on the full rendering."""
    if sum(len(t) for t in rendered.values()) <= MAX_SHOWN_CHARS:
        return rendered
    budget = MAX_SHOWN_CHARS // max(1, len(rendered))

    def cut(lines: list[str], room: int) -> list[str]:
        if sum(len(x) + 1 for x in lines) <= room:
            return lines
        head, used = [], 0
        for x in lines:
            if used + len(x) + 1 > room * 0.8:
                break
            head.append(x[:2000])
            used += len(x) + 1
        tail = [x[:2000] for x in lines[-5:]] if len(lines) - len(head) > 5 else []
        return [*head, f"[... {len(lines) - len(head) - len(tail)} more lines of this part are not shown ...]", *tail]

    out = {}
    for name, text in rendered.items():
        parts, current = [], []
        for line in text.splitlines():
            if line.startswith("## sheet:") and current:
                parts.append(current)
                current = []
            current.append(line)
        parts.append(current)
        room = budget // max(1, len(parts))
        out[name] = "\n".join(x for part in parts for x in cut(part, room))
    return out


# ---------- number search (for the record) ----------

def deliverable_numbers(rendered: dict[str, str]) -> list[float]:
    """Every number the deliverables show. The lines the rendering adds itself ("## sheet: Summary (40 rows x 8
    columns)", "## table 3") are left out: a corruption test found expected values "found" in a sheet's row count."""
    return _numbers("\n".join(line for text in rendered.values() for line in text.splitlines()
                              if not line.startswith(("## sheet:", "## table "))))


def _numbers(text: str) -> list[float]:
    out = []
    for token in re.findall(r"(?<![\w.])\(?-?\$?\d[\d,]*\.?\d*(?:[eE][-+]?\d+)?%?\)?", text):
        digits = re.sub(r"[,$%()]", "", token)
        try:
            out.append(abs(float(digits)))
        except ValueError:
            pass
    return out


def _found(expected: float, numbers: list[float]) -> bool:
    """Whether the expected number is among the deliverables' numbers: within 0.5% as written, or within 0.1% after
    a change of scale (the tighter bound keeps small round numbers such as 1 or 100 from matching by accident).
    Sign is ignored: outflows are written both ways."""
    e = abs(expected)
    if e == 0:
        return 0.0 in numbers
    return any(abs(x - e * s) <= (0.005 if s == 1 else 0.001) * e * s for s in SCALES for x in numbers)


# ---------- 3. agent judge ----------

# A full stop after one of these is not the end of a sentence: "Rev. Proc. 2024-28", "No. 4", "e.g. ...", "U.S. ...".
_ABBREVIATION = re.compile(r"(?:\b(?:[A-Z][a-z]{0,4}|[a-z]{1,3}|[A-Z])\.|\b(?:[A-Za-z]\.){2,})$")


def statement_lines(statement: str) -> list[str]:
    """The task statement cut into the lines of the checklist, every word kept: a list item (bulleted or numbered)
    stays whole, any other line is cut into its sentences. It cuts only where a sentence plainly ends (a full stop,
    question or exclamation mark followed by a capital, and not after an abbreviation or a label of under four
    words): a cut that is missed only makes a longer line, a wrong one would make a line that asks for nothing a
    reader can tell."""
    lines = []
    for line in statement.splitlines():
        line = line.strip()
        if not line:
            continue
        if re.match(r"(?:[-*•]|\d+[.)])\s", line):
            lines.append(line)
            continue
        start = 0
        for end in re.finditer(r"[.?!][\"')\]*`]*\s+(?=[A-Z`\"'(*\[])", line):
            head = line[start:end.end()].rstrip()
            core = re.sub(r"[\"')\]*`]+$", "", head)
            if (core.endswith(".") and _ABBREVIATION.search(core)) or len(head.split()) < 4:
                continue
            lines.append(head)
            start = end.end()
        if line[start:].strip():
            lines.append(line[start:].strip())
    return lines


def checklist(spec: dict) -> list[dict]:
    """The checklist that decides admission (module note, 3 and 4): one line for each sentence or list item of the
    task statement, word for word (statement_lines). A line that asks nothing of the deliverables (who the request
    is from, background) is on the list too and is met; the judge is told so (prompts/judge_agent.md)."""
    ids = [d["deliverable_id"] for d in spec["deliverable_files_spec"]]
    return [{"criterion_id": f"s{i}", "line": line, "deliverable_ids": ids, "evidence_anchors": [],
             "description": f'The deliverables do what this line of the task statement asks: "{line}"'}
            for i, line in enumerate(statement_lines(spec["prompt"]), 1)]


def _judge_inputs(spec: dict, graph: dict) -> tuple[str, str]:
    """What the judge is given as text: the source facts and the criteria."""
    nodes = "\n".join(f"{n['id']} [{n['file']}] {n['fact']}\n    " + (
        f"passage: {' '.join(n['quote'].split())}" if n["quote"] else
        f"computed from the file by: {' '.join(n.get('code', '').split())[:400]}") for n in graph["nodes"])

    def line(c: dict) -> str:
        out = (f"{c['criterion_id']} (deliverables {', '.join(c['deliverable_ids'])}, "
               f"anchors {', '.join(c['evidence_anchors'])})\n    requirement: {c['description']}")
        if c.get("expected_value") is not None:
            out += f"\n    expected number: {c['expected_value']:,.4g} {c['unit']} (= {c['formula']})"
        return out

    fixed = [{**f, "deliverable_ids": [d["deliverable_id"] for d in spec["deliverable_files_spec"]], "evidence_anchors": []}
             for f in FIXED_CRITERIA]
    return nodes, "\n".join(line(c) for c in checklist(spec) + spec["rubric_json"]["criteria"] + fixed)


def _judge_by_agent(task_dir: Path, run_dir: Path, spec: dict, graph: dict, rendered: dict[str, str],
                    cfg: dict, judge: dict) -> dict:
    """One judge as an agent (the paper's "agent judge ... consulting the referenced source files and produced
    artifacts"): the agent of the settings `judge` in the sandbox with the workspace files as they are, the
    deliverables as handed over and their renderings. It writes output/judgment.json. A judge reads the workspace
    files with its own tools, as the teacher does; one whose settings say text_renderings also gets this project's
    text rendering of each file (under _text/), for a model endpoint that takes no PDF. The deliverables'
    renderings are always given: the program looks for a "wrong" quote in them."""
    nodes, criteria = _judge_inputs(spec, graph)
    job = task_dir / "judge_agent" / run_dir.name / judge["model"].replace("/", "_")
    staged = job / "files"
    shutil.rmtree(job, ignore_errors=True)
    shutil.copytree(task_dir / "workspace", staged)
    instruction = prompt("judge_agent")
    if judge.get("text_renderings"):
        for f in spec["reference_files_spec"]:
            text = file_text(task_dir / "workspace" / f["workspace_path"])
            if text.strip():
                out = staged / "_text" / (f["workspace_path"] + ".txt")
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(text)
        where = "The workspace files themselves are at the top level of /workspace."
        assert where in instruction, "prompts/judge_agent.md no longer says where the workspace files are"
        instruction = instruction.replace(where, where[:-1] + ", with a plain-text rendering of each under "
                                                               "/workspace/_text/.")
    (staged / "_task").mkdir()
    (staged / "_task" / "task_statement.md").write_text(spec["prompt"])
    (staged / "_task" / "source_facts.txt").write_text(nodes)
    (staged / "_task" / "criteria.txt").write_text(criteria)
    shutil.copytree(run_dir / "output", staged / "deliverables", ignore=shutil.ignore_patterns("_recalculated"))
    (staged / "deliverables" / "_rendered").mkdir()
    for name, text in rendered.items():
        (staged / "deliverables" / "_rendered" / (name + ".txt")).write_text(text)
    trial = agents.run(judge, job / "run", f"judge-{task_dir.name}", instruction, files=staged)
    shutil.rmtree(staged)
    try:
        found = json.loads((trial / "artifacts" / "workspace" / "output" / "judgment.json").read_text())
    except (OSError, ValueError):
        raise RuntimeError(f"the judge agent ({judge['model']}) left no readable judgment.json") from None
    out = {key: [x for x in found.get(key) or [] if llm.conforms(x, JUDGE_SCHEMA["properties"][key]["items"])]
           for key in ("scores",)}
    tokens, cost = agents.usage(trial, judge, cfg)
    return {**out, "model": judge["model"],
            "usage": {"input_tokens": tokens["input_tokens"], "output_tokens": tokens["output_tokens"],
                      "cache_write_tokens": 0, "cache_read_tokens": tokens["cache_read_tokens"], "cost_usd": cost}}


def _verify(s: dict, text: str, sources: dict[str, str]) -> str:
    """What a judge's score amounts to as a "wrong" (module note, point 4): "veto", "unchecked" (flagged, but its
    quote is not in the deliverables or it does not name a workspace file or a deliverable), or "" (not flagged)."""
    if not s.get("wrong"):
        return ""
    where = str(s.get("shown_in") or "").strip().removeprefix("/workspace/")
    # a judge may add a page or Bates number after the file name: the name is what counts
    by_file = (not where.startswith("_task/")
               and (where.startswith(("deliverables/", "_rendered/")) or any(f in where for f in sources)))
    return "veto" if _quote_found(str(s.get("quote") or ""), text) and by_file else "unchecked"


def _merge(each: list[dict], rendered: dict[str, str], sources: dict[str, str]) -> dict:
    """The judges' scores as one (see the module note, point 3): met if any judge finds it met; wrong if any judge's
    wrong is a veto (_verify), with that judge's quote and source. The reason gives every judge's verdict and reason,
    and each row keeps the verdicts by judge. Usage is summed."""
    text = "\n".join(rendered.values())
    ids = list(dict.fromkeys(s["criterion_id"] for j in each for s in j["scores"]))
    order = {"veto": 0, "unchecked": 1, "": 2}
    scores = []
    for cid in ids:
        by = {j["model"]: next((s for s in j["scores"] if s["criterion_id"] == cid), {}) for j in each}
        level = {m: _verify(s, text, sources) for m, s in by.items()}
        top = min(by, key=lambda m: order[level[m]])
        scores.append({"criterion_id": cid, "met": any(s.get("met") is True for s in by.values()),
                       "wrong": level[top] == "veto", "flagged": level[top] == "unchecked",
                       **{k: by[top].get(k, "") if level[top] else "" for k in ("quote", "shown_by", "shown_in")},
                       "reason": " | ".join(f"[{m}: {'met' if s.get('met') is True else 'not met'}"
                                            f"{', wrong (' + level[m] + ')' if level[m] else ''}] {s.get('reason', 'not scored')}"
                                            for m, s in by.items()),
                       "by_judge": {m: {"met": s.get("met") is True, "wrong": level[m]} for m, s in by.items()}})
    usage = {k: round(sum(j["usage"][k] for j in each), 4) for k in each[0]["usage"]}
    return {"scores": scores, "usage": usage}


# ---------- 4. score ----------

def _score(asked: list[dict], criteria: list[dict], judged: dict, search: dict[str, bool]) -> dict:
    """The checklist's coverage (the share of its lines met; all must be) and the lines not met, the detailed
    criteria's coverage (recorded only), and every row with the number search beside each numeric criterion for the
    record. A criterion the judge skipped, or scored with anything but true or false, counts as not met."""
    met = {s["criterion_id"]: s for s in judged["scores"]}
    rows = []
    for c in asked + criteria + FIXED_CRITERIA:
        s = met.get(c["criterion_id"], {})
        rows.append({"criterion_id": c["criterion_id"], "met": 1.0 if s.get("met") is True else 0.0,
                     "program_search": search.get(c["criterion_id"]), "wrong": bool(s.get("wrong", False)),
                     "quote": s.get("quote", ""), **{k: s[k] for k in ("shown_by", "shown_in") if s.get(k)},
                     "reason": s.get("reason", "not scored by the judge"),
                     **({"line": c["line"]} if c.get("line") else {}),
                     **({"by_judge": s["by_judge"]} if s.get("by_judge") else {})})
    disagree = [r["criterion_id"] for r in rows if r["program_search"] is False and r["met"] >= 0.99]
    share = lambda ids: round(sum(r["met"] for r in rows if r["criterion_id"] in ids) / len(ids), 4) if ids else 0.0
    asked_ids, detail_ids = {c["criterion_id"] for c in asked}, {c["criterion_id"] for c in criteria}
    return {"coverage": share(asked_ids), "checklist_unmet": [r["criterion_id"] for r in rows
                                                              if r["criterion_id"] in asked_ids and r["met"] < 1],
            "detail_coverage": share(detail_ids),
            "judge_and_program_disagree": disagree, "criteria": rows}


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[`*]", "", s)).strip().lower()


def _quote_found(quote: str, text: str) -> bool:
    """Whether a quote is in a text, both compared with whitespace and case squashed, Markdown marks dropped and
    punctuation at the ends ignored. A quote of fewer than 6 characters does not count; one the judge joined from
    several places with "..." counts if every piece of 6 characters or more is there."""
    squash = lambda s: re.sub(r"\s+", " ", re.sub(r"[`*]", "", s)).strip().lower()
    quote, text = squash(quote).strip(" .,;:'\"“”"), squash(text)
    if len(quote) >= 6 and quote in text:
        return True
    pieces = [p.strip(" .,;:'\"“”") for p in re.split(r"\s*(?:\.\.\.|…)\s*", quote)]
    pieces = [p for p in pieces if len(p) >= 6]
    return len(pieces) > 1 and all(p in text for p in pieces)


def _wrong(judged: dict) -> dict:
    """The veto: criteria whose wrong vetoes, and criteria flagged wrong that do not (listed for a person)."""
    rows = judged["scores"]
    return {"wrong": [s["criterion_id"] for s in rows if s.get("wrong")],
            "wrong_not_shown": [s["criterion_id"] for s in rows if s.get("flagged")]}
