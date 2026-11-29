"""Stage 3: evidence graph and task specification (GraphForge 3.3).

The concrete task is written from the files, not before them.

  1. Evidence graph nodes. An agent reads the workspace files with tools and records the facts in them that the
     work demand would draw on (prompts/evidence_agent.md; see extract_with_agent). A fact a file states comes
     with a passage copied from the file, and the program keeps it only if the passage really is in the file and
     every number of the fact is printed in that passage. A figure derived from a data file comes with the code
     that produced it, and the program keeps it only if running that code gives the same numbers. A node is
     therefore a source file, the fact it provides, and a passage or a computation anyone can check.
  2. The task. One model call reads all nodes and writes the edges (cross-file dependencies), the task statement,
     the deliverable requirements and the role of each file (prompts/task.md). It does not write the rubric, so
     the statement is not stretched to carry criteria. The program checks that every filename and sheet name of
     the deliverable requirements is in the statement and asks once for a corrected draft if not.
  3. Reference attempt and statement fix (reference.py, this project's addition): a model works the task once as
     the teacher will; only if it reports a part it could not do as written is that one line of the statement
     fixed, under program checks. The teacher then works the statement as it now reads.
  4. The rubric, written against the finished statement by one model call (settings: rubric; prompts/rubric.md,
     the properties a usable rubric has, then rubric_reference.md with the attempt's deliverables and handover
     note, then rubric_outline.md). The call first hands over an outline: one entry for each thing every correct
     response must contain, with the passage of the statement it comes from, why a response without it would not
     be correct ("asked directly" when the passage asks for it), and whether the statement and nodes fix it or
     leave it open. Each criterion is then one statement about the deliverables and names its outline entry. If
     the attempt did not finish or left no handover note, the rubric is written without it and the specification
     records that. The working agent sees the statement and never the rubric, so the program drops a criterion
     whose entry's passage is not in the statement. A criterion with a formula on an open entry is reported, not
     removed.
  5. Compilation. The program validates references (anchors and edges must name existing nodes, criteria must name
     existing deliverables). For every numeric criterion it evaluates the formula itself — the model writes the
     arithmetic with numbers copied from the nodes, the program does the calculation — and makes sure each number
     of the formula is covered by an anchor, adding the node that carries it when the model left it out.

The specification uses the field names of the released GraphForge data for the files and deliverables
(reference_files_spec, deliverable_files_spec) and for a criterion's description and evidence_anchors. The rubric
itself is this project's own design: every criterion is one statement about the deliverables that is true when the
requirement is met; there are no negative criteria and no weights. In the released format a criterion's
description, expected and verification texts restate one check and drift apart, a negative criterion is mostly the
reverse of a positive one, and a weighted average lets one error be paid back elsewhere. What a negative criterion
was for is done at admission (admission.py): the judge says whether a failed criterion is wrong or only missing,
and a fixed check, the same for every task, looks for anything wrong anywhere in the deliverables. Code-evaluated
formulas, the outline and the quoted passage are also this project's additions.

The graph is not ground truth. It is an intermediate representation whose claims can be traced back to the files.
"""
from __future__ import annotations

import ast
import json
import operator
import os
import re
import shutil
import subprocess
from pathlib import Path

from . import agents, llm, prompt
from .workspace import file_text

CONSTANTS = {0, 1, 2, 3, 4, 12, 52, 100, 360, 365, 1000, 1_000_000}    # numbers a formula may use without a source

DELIVERABLES_SCHEMA = {"type": "array", "items": {
    "type": "object",
    "properties": {"deliverable_id": {"type": "string"}, "filename": {"type": "string"},
                   "type": {"type": "string", "enum": ["docx", "xlsx", "pptx", "pdf", "md", "csv"]},
                   "name": {"type": "string"},
                   "required_sheets": {"type": "array", "items": {"type": "string"}},
                   "requires_live_formulas": {"type": "boolean"}},
    "required": ["deliverable_id", "filename", "type", "name", "required_sheets", "requires_live_formulas"],
    "additionalProperties": False}}
TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "edges": {"type": "array", "items": {
            "type": "object",
            "properties": {"source": {"type": "string"}, "target": {"type": "string"},
                           "relation": {"type": "string", "enum": ["interpret", "compare", "reconcile", "derive"]},
                           "note": {"type": "string"}},
            "required": ["source", "target", "relation", "note"], "additionalProperties": False}},
        "task_statement": {"type": "string"},
        "deliverables": DELIVERABLES_SCHEMA,
        "file_roles": {"type": "array", "items": {
            "type": "object",
            "properties": {"file": {"type": "string"}, "role": {"type": "string", "enum": ["core", "supporting"]},
                           "note": {"type": "string"}},
            "required": ["file", "role", "note"], "additionalProperties": False}},
    },
    "required": ["edges", "task_statement", "deliverables", "file_roles"],
    "additionalProperties": False,
}
# An outline first (prompts/rubric_outline.md): each entry quotes the passage of the statement it comes from and
# says why a correct response needs it. Then the criteria, each one statement naming its outline entry, with no
# expected or verification text, no weight and no negative criteria (see the module note).
_POSITIVE = {
    "outline_item": {"type": "string"}, "description": {"type": "string"},
    "formula": {"type": "string"}, "unit": {"type": "string"},
    "evidence_anchors": {"type": "array", "items": {"type": "string"}},
    "deliverable_ids": {"type": "array", "items": {"type": "string"}},
}
RUBRIC_SCHEMA = {
    "type": "object",
    "properties": {
        "outline": {"type": "array", "items": {
            "type": "object", "additionalProperties": False,
            "required": ["id", "item", "asked_by", "required_because", "status", "alternative"],
            "properties": {"id": {"type": "string"}, "item": {"type": "string"}, "asked_by": {"type": "string"},
                           "required_because": {"type": "string"}, "alternative": {"type": "string"},
                           "status": {"type": "string", "enum": ["fixed", "open", "not established"]}}}},
        "criteria": {"type": "array", "items": {
            "type": "object", "properties": _POSITIVE, "required": list(_POSITIVE), "additionalProperties": False}},
    },
    "required": ["outline", "criteria"], "additionalProperties": False,
}
def build(task_dir: Path, cfg: dict, from_attempt: bool = False) -> dict:
    """Write evidence_graph.json and specification.json for a task whose workspace exists: the nodes, the task
    statement, the reference attempt and, if it reports a blocked part, the statement fix, then the rubric.
    Returns a short report.

    from_attempt: keep the task's evidence graph and its task statement as first written (before any statement
    fix), and do the rest again from the reference attempt on. For a task whose attempt failed, so that its rubric
    can be written with one; the teacher's run must then be redone if the statement fix changes the statement."""
    from . import reference                   # it imports admission, which imports this module
    seed = json.loads((task_dir / "seed.json").read_text())
    manifest = json.loads((task_dir / "workspace.json").read_text())
    model = {"model": cfg["llm"]["model"], "effort": cfg["llm"]["effort"]}

    if from_attempt:
        nodes, task = _written_task(task_dir)
        rejected, names_missing = None, []
    else:
        facts, rejected = extract_with_agent(task_dir, seed, manifest, cfg)
        nodes = [{"id": f"n{i}", **fact} for i, fact in enumerate(facts, 1)]
        if not nodes:
            raise RuntimeError("stage 3 found no usable fact in the workspace files")
    common = dict(occupation=seed["occupation"]["title"], work_demand=seed["work_demand"],
                  company=_case_line(manifest), nodes="\n".join(_node_line(n) for n in nodes))
    if not from_attempt:
        task, names_missing = _write_task(seed, manifest, common, model)
    tried = reference.attempt(task_dir, task, cfg)
    statement, fix = reference.fix_statement(task_dir, task, tried, cfg)
    task = {**task, "task_statement": statement}
    # The attempt is shown to the rubric call only if it finished and left its handover note; otherwise the rubric
    # is written from the statement, the nodes and the outline alone, and the specification says so.
    used = not tried["error"] and bool(tried["note"].strip())
    rubric = _write_rubric(task, common, tried if used else None, cfg)
    graph, spec, problems, not_asked = compile_specification(task, rubric, nodes, manifest, seed)
    if names_missing:
        problems.append(f"the task statement still lacks these names from the deliverable requirements: {names_missing}")
    if not used:
        problems.append("the rubric was written without the reference attempt: "
                        + (f"it did not finish ({tried['error'][:200]})" if tried["error"] else "it left no handover note"))
    outline = {o["id"]: o for o in rubric["outline"]}
    open_with_formula = [f"c{i}" for i, c in enumerate(rubric["criteria"], 1) if (c.get("formula") or "").strip()
                         and outline.get(c["outline_item"], {}).get("status", "fixed") != "fixed"]
    if open_with_formula:          # reported only: the criterion is kept as written
        problems.append(f"criteria with a formula on an open or not established outline entry: {open_with_formula}")
    spec |= {"outline": rubric["outline"], "reference_attempt_used": used, "criteria_dropped": not_asked}
    criteria = spec["rubric_json"]["criteria"]
    (task_dir / "evidence_graph.json").write_text(json.dumps(graph, indent=1, ensure_ascii=False))
    (task_dir / "specification.json").write_text(json.dumps(spec, indent=1, ensure_ascii=False))
    return {"nodes": len(nodes), "facts_rejected": rejected, "edges": len(graph["edges"]),
            "cross_file_edges": sum(1 for e in graph["edges"] if e["cross_file"]),
            "statement_words": len(spec["prompt"].split()),
            "reference_attempt_files": len(tried["files"]), "reference_attempt_used": used,
            "blocked_entries": fix["entries"], "statement_fixed": fix["changed"],
            "outline_entries": len(rubric["outline"]),
            "outline_open": sum(o["status"] != "fixed" for o in rubric["outline"]),
            # entries the statement does not ask for in words, each with the model's reason: read a few of them
            "outline_entries_with_a_reason": sum(o["required_because"].strip().lower().rstrip(".") != "asked directly"
                                                 for o in rubric["outline"]),
            "outline_entries_no_criterion_checks": len(set(outline) - {c["outline_item"] for c in rubric["criteria"]}),
            **outline_checks(rubric),
            "criteria": len(criteria),
            "numeric_criteria": len([c for c in criteria if c.get("expected_value") is not None]),
            "criteria_not_asked_for_dropped": len(not_asked),
            "criteria_with_more_than_3_figures": len([c for c in criteria if figures(c["description"]) > 3]),
            "criteria_with_anchors_added_by_program": len([c for c in criteria if c.get("anchors_added_by_program")]),
            "criteria_with_numbers_in_no_node": len([c for c in criteria if c.get("formula_numbers_not_in_anchors")]),
            "problems": problems}


def _written_task(task_dir: Path) -> tuple[list[dict], dict]:
    """The nodes and the task as stage 3 wrote them, read back from the task folder: the task statement with any
    statement fix undone (reference/fix.json records each change), the deliverables, the edges and the file roles."""
    graph = json.loads((task_dir / "evidence_graph.json").read_text())
    spec = json.loads((task_dir / "specification.json").read_text())
    statement = spec["prompt"]
    fix = task_dir / "reference" / "fix.json"
    for e in reversed(json.loads(fix.read_text())["log"] if fix.exists() else []):
        if e.get("acted"):
            assert statement.count(e["after"]) == 1, f"cannot undo the statement fix: {e['after']!r}"
            statement = statement.replace(e["after"], e["before"], 1)
    task = {"task_statement": statement,
            "deliverables": [{k: v for k, v in d.items() if k != "allowed_formats"} for d in spec["deliverable_files_spec"]],
            "edges": [{k: v for k, v in e.items() if k != "cross_file"} for e in graph["edges"]],
            "file_roles": [{"file": f["workspace_path"], "role": f["workspace_role"], "note": f["note"]}
                           for f in spec["reference_files_spec"]]}
    return graph["nodes"], task


def outline_checks(rubric: dict) -> dict:
    """Counts on the outline and its criteria, reported only. An item close to its criterion's description means the
    outline has turned into a draft of the criteria instead of the expected answer."""
    from difflib import SequenceMatcher
    outline = {o["id"]: o for o in rubric["outline"]}
    formulas = [" ".join(c["formula"].split()) for c in rubric["criteria"] if (c.get("formula") or "").strip()]
    return {
        "criteria_nearly_copying_their_item": sum(
            1 for c in rubric["criteria"] if c["outline_item"] in outline and SequenceMatcher(
                None, outline[c["outline_item"]]["item"].lower(), c["description"].lower()).ratio() > 0.9),
        "repeated_formulas": len(formulas) - len(set(formulas)),
    }


def _write_rubric(task: dict, common: dict, tried: dict | None, cfg: dict) -> dict:
    """The rubric call (prompts/rubric.md as it is), with the reference attempt appended if there is one
    (rubric_reference.md: its deliverables rendered as text and its handover note), and the outline
    (rubric_outline.md): one entry for each thing the statement asks for, fixed, open or not established, and
    every criterion tied to one entry."""
    from .admission import deterministic_checks, excerpt
    edge_lines = "\n".join(f"- {e['source']} -> {e['target']} ({e['relation']}): {e['note']}" for e in task["edges"])
    text = prompt("rubric").format(task_statement=task["task_statement"], edges=edge_lines or "(none)",
                                   deliverables=json.dumps(task["deliverables"], ensure_ascii=False), **common)
    if tried:
        rendered, _ = deterministic_checks(task["deliverables"], tried["output"])
        text += prompt("rubric_reference").format(
            note=tried["note"],
            deliverables_rendered="\n\n".join(f'<deliverable filename="{k}">\n{v}\n</deliverable>'
                                               for k, v in excerpt(rendered).items()) or "(no readable deliverable)")
    text += prompt("rubric_outline")
    r = cfg["rubric"]
    return llm.call_json(text, RUBRIC_SCHEMA, model=r["model"], effort=r["effort"])


def figures(text: str) -> int:
    """How many numbers a text contains. A criterion is meant to check one thing; the count of figures in its
    expected content shows whether it does (GraphForge's released criteria have a median of 1, 84% at most 3)."""
    return len(re.findall(r"(?<![\w.])\$?\d[\d,]*\.?\d*%?", text or ""))


MAX_DELIVERABLES = 3      # the prompt states no number (a stated maximum gets filled); this only catches the unusual


def _write_task(seed: dict, manifest: dict, common: dict, model: dict) -> tuple[dict, list[str]]:
    """The task-writing call. A draft with more than MAX_DELIVERABLES files is drawn once more from the same prompt,
    and the seed is given up if the second draft has as many. If the statement does not contain every filename and
    sheet name of the deliverable requirements, the call is made once more with that pointed out. Returns the draft
    and the names still missing."""
    def draft(feedback: str, cache_dir: Path = llm.LLM_CACHE) -> dict:
        return llm.call_json(
            prompt("task").format(dwa=seed["dwa"]["name"], execution_pattern=seed["execution_pattern"],
                                  files="\n".join(f"- {f['workspace_path']} ({_describe(f)})" for f in manifest["files"]),
                                  feedback=feedback, **common),
            TASK_SCHEMA, cache_dir=cache_dir, **model)

    def missing(task: dict) -> list[str]:
        statement = _squash(task["task_statement"])
        names = [n for d in task["deliverables"] for n in (d["filename"], *d["required_sheets"])]
        return [n for n in names if _squash(n) not in statement]

    task = draft("")
    if len(task["deliverables"]) > MAX_DELIVERABLES:          # a second draw, not served from the first one's cache
        task = draft("", cache_dir=llm.LLM_CACHE / "second_draw")
        if len(task["deliverables"]) > MAX_DELIVERABLES:
            raise RuntimeError(f"the task statement asked for more than {MAX_DELIVERABLES} files twice")
    if missing(task):
        task = draft("\nA previous draft was rejected: its task statement did not contain these names from its own "
                     f"deliverable requirements: {missing(task)}. Use identical filenames and sheet names in both.\n")
    return task, missing(task)


# ---------- nodes ----------

def _listed_file(name: str, paths: set[str]) -> str:
    """The workspace file a fact names. The agent reads the renderings, and sometimes names a file by its rendering
    ("x.pdf.txt" or "_text/x.pdf.txt") although the prompt asks for the path as listed; a rendering belongs to exactly
    one file, so it is taken as that file (one run named all 143 of its facts that way)."""
    name = name.strip().removeprefix("/workspace/").removeprefix("_text/")
    return name[:-4] if name not in paths and name.endswith(".txt") and name[:-4] in paths else name


def extract_with_agent(task_dir: Path, seed: dict, manifest: dict, cfg: dict) -> tuple[list[dict], int]:
    """The facts of the whole workspace, recorded by an agent that reads the files with tools (settings:
    evidence_agent; in the sandbox, without network), and how many of its facts the program rejected.

    Handing a model each file's full text fails on what real workspaces contain: a file larger than the context
    window, an archive, a data table whose useful facts are counts and totals that no passage states. The agent
    greps the text renderings and queries data files with code instead. The rule that nothing may be made up is
    kept by the program, in two forms: a quoted fact is kept only if its passage is in the file's rendering and its
    numbers are printed in the passage (as before); a computed fact comes with the code that produced it, and is
    kept only if the program, running that code itself, gets the same numbers."""
    workspace = task_dir / "workspace"
    job = task_dir / "evidence"
    staged = job / "files"
    shutil.rmtree(job, ignore_errors=True)
    shutil.copytree(workspace, staged)
    texts, lines = {}, []
    for f in manifest["files"]:
        text = file_text(workspace / f["workspace_path"])
        if text.strip():
            texts[f["workspace_path"]] = text
            out = staged / "_text" / (f["workspace_path"] + ".txt")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(text)
        lines.append(f"- {f['workspace_path']} ({_describe(f)}; {f['bytes'] / 1e6:.1f} MB"
                     + ("" if text.strip() else "; no text rendering") + ")")
    trial = agents.run(cfg["evidence_agent"], job / "run", f"evidence-{seed['seed_id']}", prompt("evidence_agent").format(
        occupation=seed["occupation"]["title"], work_demand=seed["work_demand"], company=_case_line(manifest),
        files="\n".join(lines)), files=staged)
    shutil.rmtree(staged)
    path = trial / "artifacts" / "workspace" / "output" / "facts.json"
    try:
        facts = [f for f in json.loads(path.read_text())["facts"] if isinstance(f, dict)]
    except (OSError, ValueError, KeyError, TypeError):
        raise RuntimeError("the evidence agent left no readable facts.json") from None

    paths = {f["workspace_path"] for f in manifest["files"]}
    flat = {p: _squash(t) for p, t in texts.items()}
    computed = [f for f in facts if (f.get("code") or "").strip() and not (f.get("quote") or "").strip()]
    printed = _run_snippets([f["code"] for f in computed], workspace, job / "verify")
    kept = []
    for fact in facts:
        try:
            values = [{"name": str(v["name"]), "value": float(v["value"]), "unit": str(v.get("unit", "")),
                       "period": str(v.get("period", ""))} for v in fact.get("values") or []]
            node = {"file": _listed_file(str(fact["file"]), paths), "fact": str(fact["fact"]),
                    "quote": str(fact.get("quote") or ""), "values": values, "use": str(fact.get("use", ""))}
        except (KeyError, TypeError, ValueError):
            continue
        if node["file"] not in paths:
            continue
        if any(fact is c for c in computed):
            got = printed[next(i for i, c in enumerate(computed) if c is fact)]
            if values and len(got) >= len(values) and all(
                    abs(g - v["value"]) <= 1e-6 * max(1.0, abs(v["value"])) for g, v in zip(got, values)):
                kept.append({**node, "quote": "", "code": fact["code"].strip()})
        else:
            quote = _squash(node["quote"])
            if (len(quote) >= 15 and quote in flat.get(node["file"], "")
                    and all(_printed(v["value"], node["quote"]) for v in values)):
                kept.append(node)
    return kept, len(facts) - len(kept)


def _run_snippets(snippets: list[str], workspace: Path, scratch: Path) -> list[list[float]]:
    """Run each snippet in the sandbox image with the workspace mounted read-only as the working directory and no
    network, and return the numbers each one printed (an empty list if it failed, timed out or printed anything
    that is not a number)."""
    if not snippets:
        return []
    scratch.mkdir(parents=True, exist_ok=True)
    (scratch / "snippets.json").write_text(json.dumps(snippets))
    (scratch / "run.py").write_text(
        "import json, subprocess, sys\nout = []\n"
        "for code in json.load(open('/verify/snippets.json')):\n"
        "    try:\n"
        "        p = subprocess.run([sys.executable, '-I', '-c', code], cwd='/workspace', capture_output=True, text=True, timeout=120)\n"
        "        out.append([float(x.replace(',', '')) for x in p.stdout.split()] if p.returncode == 0 else [])\n"
        "    except Exception:\n        out.append([])\n"
        "json.dump(out, open('/verify/printed.json', 'w'))\n")
    subprocess.run(["docker", "run", "--rm", "--network", "none", "--user", f"{os.getuid()}:{os.getgid()}",
                    "-e", "HOME=/tmp", "-v", f"{workspace.resolve()}:/workspace:ro", "-v", f"{scratch.resolve()}:/verify",
                    agents.SANDBOX_IMAGE, "python3", "/verify/run.py"], capture_output=True, text=True, timeout=3600)
    try:
        return json.loads((scratch / "printed.json").read_text())
    except (OSError, ValueError):
        return [[] for _ in snippets]


def _squash(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _printed(value: float, quote: str) -> bool:
    """Whether the number appears in the quote as printed there (commas and a parenthesized minus allowed)."""
    printed = {float(x.replace(",", "")) for x in re.findall(r"\d[\d,]*\.?\d*", quote) if x.strip(",.")}
    return any(abs(abs(value) - p) <= 1e-9 * max(1.0, abs(p)) for p in printed)


def _node_line(n: dict) -> str:
    values = "; ".join(f"{v['name']} = {v['value']:g} {v['unit']}, {v['period']}" for v in n["values"])
    return f"{n['id']} [{n['file']}] {n['fact']}" + (f"  ({values})" if values else "")


def _describe(f: dict) -> str:
    return f.get("what") or ""               # the search agent's own description of the file


def _case_line(manifest: dict) -> str:
    """What the workspace is about: the sentence with which the search agent named its case."""
    scope = (manifest.get("scope") or "").strip()      # stage 2 found files for a narrower version of the work
    return manifest["case"] + (f" The public files support this part of the work, and the task must stay "
                               f"within it: {scope}" if scope else "")


# ---------- compilation ----------

def compile_specification(task: dict, rubric: dict, nodes: list[dict], manifest: dict,
                          seed: dict) -> tuple[dict, dict, list[str], list[dict]]:
    """Validate the two drafts against the nodes, the files and each other, and put them in the released GraphForge
    format. Returns (evidence graph, specification, problems found, criteria dropped because the passage they quote
    is not in the task statement). Invalid references are removed and reported. Dropped criteria keep their ids; the
    rest are not renumbered."""
    problems = []
    by_id = {n["id"]: n for n in nodes}
    paths = {f["workspace_path"] for f in manifest["files"]}
    deliverable_ids = {d["deliverable_id"] for d in task["deliverables"]}
    statement = _squash(task["task_statement"])

    edges = []
    for e in task["edges"]:
        if e["source"] in by_id and e["target"] in by_id:
            edges.append({**e, "cross_file": by_id[e["source"]]["file"] != by_id[e["target"]]["file"]})
        else:
            problems.append(f"edge {e['source']}->{e['target']} names a missing node; removed")

    roles = {r["file"]: r for r in task["file_roles"] if r["file"] in paths}
    reference_files = [{"filename": f["workspace_path"], "workspace_path": f["workspace_path"], "type": f["type"],
                        "source": f["source"], "url": f["url"],
                        "workspace_role": roles.get(f["workspace_path"], {}).get("role", "supporting"),
                        "note": roles.get(f["workspace_path"], {}).get("note", "")} for f in manifest["files"]]

    # A criterion quotes the statement through its outline entry; it is dropped when that passage is not in the
    # statement or when it names no outline entry.
    outline = {o["id"]: o for o in rubric["outline"]}
    criteria, not_asked = [], []
    for i, c in enumerate(rubric["criteria"], 1):
        entry = outline.get(c["outline_item"])
        if entry is None or not _quoted(entry["asked_by"], statement):
            not_asked.append({"criterion_id": f"c{i}", "description": c["description"], "by": "program", "reason": (
                f"it names no outline entry ({c['outline_item']!r})" if entry is None else
                f"outline entry {entry['id']} quotes a passage that is not in the task statement: "
                f"{entry['asked_by'][:120]!r}")})
            continue
        compiled = compile_criterion(f"c{i}", {**c, "asked_by": entry["asked_by"]}, by_id, deliverable_ids, problems)
        if compiled:
            criteria.append(compiled)

    graph = {"nodes": nodes, "edges": edges}
    spec = {
        "task_id": seed["seed_id"],
        "task_type": seed["dwa"]["name"],
        "prompt": task["task_statement"],
        "reference_files_spec": reference_files,
        "deliverable_files_spec": [{**d, "allowed_formats": [d["type"]]} for d in task["deliverables"]],
        "rubric_json": {"criteria": criteria},
    }
    return graph, spec, problems, not_asked


def compile_criterion(cid: str, c: dict, by_id: dict, deliverable_ids: set, problems: list[str]) -> dict | None:
    """One criterion as the model wrote it -> one rubric entry, or None if it rests on nothing: no valid evidence
    anchor and no passage of the task statement. For a criterion with a formula, the program evaluates it and checks
    that every number in it is carried by an anchored node; where the model left such a node out of the anchors, the
    program adds it. Numbers that no node carries are recorded."""
    anchors = [a for a in c["evidence_anchors"] if a in by_id]
    if len(anchors) < len(c["evidence_anchors"]):
        problems.append(f"{cid}: anchors to missing nodes removed")
    # A criterion about the form of a deliverable (a sheet exists, formulas are live) rests on the task statement
    # alone and has no fact to anchor to; it is kept if it quotes the statement. Anything else needs an anchor.
    if not anchors and not c.get("asked_by"):
        problems.append(f"{cid}: no valid evidence anchor; criterion removed")
        return None
    out = {"criterion_id": cid,
           "deliverable_ids": [d for d in c["deliverable_ids"] if d in deliverable_ids] or sorted(deliverable_ids),
           "description": c["description"], "evidence_anchors": anchors}
    if c.get("asked_by"):
        out["asked_by"] = c["asked_by"]
    if c.get("outline_item"):
        out["outline_item"] = c["outline_item"]
    if (c.get("formula") or "").strip():
        try:
            value, literals = evaluate(c["formula"])
        except (ValueError, ZeroDivisionError, SyntaxError) as e:
            problems.append(f"{cid}: formula {c['formula']!r} cannot be evaluated ({e}); kept without a number")
        else:
            def carries(node_id: str, x: float) -> bool:
                # a figure may be restated in another scale (thousands as millions), so compare at those scales too
                return any(abs(abs(x) - abs(v["value"]) * scale) <= 1e-9 * max(1.0, abs(v["value"]) * scale)
                           for v in by_id[node_id]["values"] for scale in (1, 1e3, 1e6, 1e-3, 1e-6))

            added, untraced = [], []
            for x in literals:
                if abs(x) in CONSTANTS or any(carries(a, x) for a in anchors):
                    continue
                source = next((n for n in by_id if carries(n, x)), None)
                if source:
                    anchors.append(source)
                    added.append(source)
                else:
                    untraced.append(x)
            out |= {"formula": c["formula"].split("=")[0].strip(), "expected_value": value, "unit": c.get("unit", ""),
                    "formula_numbers_not_in_anchors": untraced}
            if added:
                out["anchors_added_by_program"] = added
            if untraced:
                problems.append(f"{cid}: formula uses numbers that no node carries: {untraced}")
    return out


# ---------- checks on the rubric ----------

def _quoted(quote: str, statement: str) -> bool:
    """Whether a quoted passage is in the task statement (both compared with whitespace and case squashed). The
    model often joins two separate passages into one quote — a bullet of the deliverable list and the sentence that
    defines its terms, say, with "...", " / " or nothing between them — so a quote also counts if every sentence of
    it is in the statement. Pieces shorter
    than 15 characters are ignored, and a quote with no longer piece does not count. Punctuation at the ends of a
    piece is ignored too: the model tends to close a clause with its own full stop. Markdown marks (backticks around
    a sheet or file name, asterisks) are ignored on both sides, because the model quotes with or without them."""
    quote, statement = (_squash(re.sub(r"[`*]", "", x)) for x in (quote, statement))
    quote = quote.strip(" .,;:")
    if len(quote) >= 15 and quote in statement:
        return True
    pieces = [p.strip(" -/•….,;:") for p in re.split(r"(?<=[.;:!?])\s+|\s*(?:\.\.\.|…)\s*|\s+[-/]\s+", quote)]
    pieces = [p for p in pieces if len(p) >= 15]
    return bool(pieces) and all(p in statement for p in pieces)


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.USub: operator.neg, ast.UAdd: operator.pos}


def evaluate(formula: str) -> tuple[float, list[float]]:
    """Evaluate an arithmetic expression of numbers, + - * / and parentheses. Returns the result and the numbers
    that appear in it. Anything else in the expression is an error."""
    literals: list[float] = []

    def walk(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            literals.append(float(node.value))
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](walk(node.left), walk(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](walk(node.operand))
        raise ValueError(f"not plain arithmetic: {ast.dump(node)[:60]}")

    # the model sometimes appends its own result ("a / b = 3.66"); only the expression before "=" is used
    cleaned = formula.split("=")[0].replace(",", "").replace("%", "").replace("$", "")
    cleaned = cleaned.replace("×", "*").replace("−", "-")
    return walk(ast.parse(cleaned.strip(), mode="eval").body), literals
