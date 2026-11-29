"""Stage 2: real-file workspace construction (GraphForge 3.2).

A seed names no company. This stage turns it into a concrete case: a search agent finds one real public case for
which the work could be done and downloads the real documents and data it needs, in their native formats. Those
files are the workspace the working agent gets.

build()   The search agent (settings: search_agent) runs in the sandbox with network access limited to official
          sites (allowed_hosts) and, if web_search is on, its harness's web search tool. Its brief is
          prompts/search_agent.md. It leaves the files and a manifest: the case, each file's URL and purpose,
          whether the files are sufficient for the work, and what it could not find. The paper says only that a
          search agent gathers the files; the brief and the host list are this project's.
          As in the paper, invalid files (missing, empty) and exact duplicates are removed. The seed sets the
          direction and the task is written from the files in stage 3, so the agent says whether the files support
          the work demand as it stands ("yes"), a narrower version of it at the level the public record allows
          ("narrower", with the scope, which stage 3 then writes the task within), or neither ("no": the seed is
          dropped here and counted). Nothing is synthesized to fill a gap and no confuser files are added. File
          roles (core / supporting) are assigned in stage 3, when the evidence graph shows which files the task
          actually rests on.

file_text()   The one place that turns a workspace file or a deliverable into plain text. Stage 3, the reference
          attempt's renderings and stage 5 all read files through it.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
from datetime import date, timedelta
from pathlib import Path

import warnings

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from functools import lru_cache

from pypdf import PdfReader
from pypdf.generic import ContentStream

from . import agents, prompt

logging.getLogger("pypdf").setLevel(logging.ERROR)    # font-encoding notices on every page of some PDFs

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)   # filings are XHTML with inline XBRL

SEARCH_TOOL = ("You have a web search tool: use it to find a suitable case and to locate its documents, restricting "
               "queries to official sites where that helps (for example site:gov). A search result is only a lead: "
               "every file must be downloaded from one of the reachable official sites.")
NO_SEARCH_TOOL = ("There is no search engine: use the search and catalog APIs these sites offer (for example "
                  "catalog.data.gov/api/3/action/package_search, efts.sec.gov/LATEST/search-index, api.fdic.gov, "
                  "federalregister.gov/api/v1, api.fiscaldata.treasury.gov, api.usaspending.gov), site listings, and "
                  "URLs you know.")


def build(seed: dict, task_dir: Path, cfg: dict) -> dict:
    """Build the workspace for one seed in task_dir with the search agent. Returns the manifest (also written to
    workspace.json); manifest["status"] is "ok" or says why the seed was dropped at this stage."""
    a = cfg["search_agent"]
    instruction = prompt("search_agent").format(
        occupation=seed["occupation"]["title"], work_demand=seed["work_demand"],
        execution_pattern=seed["execution_pattern"], needed_inputs=", ".join(seed["needed_inputs"]),
        how_to_search=(SEARCH_TOOL if a.get("web_search") else NO_SEARCH_TOOL) + agents.download_note(a))
    # A search result is only a lead: whatever the agent's search tool reads, a file comes into the workspace
    # through the sandbox, which reaches only the allowed hosts.
    trial = agents.run(
        a, task_dir / "search", f"search-{seed['seed_id']}", instruction, hosts=a["allowed_hosts"],
        web_search=bool(a.get("web_search")), downloads=True,
        artifacts=["/workspace/files", "/workspace/manifest.json"],
        test_sh="#!/bin/bash\nmkdir -p /logs/verifier\n[ -f /workspace/manifest.json ] && echo 1 > "
                "/logs/verifier/reward.txt || echo 0 > /logs/verifier/reward.txt\n")
    tokens, cost = agents.usage(trial, a, cfg)       # without the search requests, where a provider bills them apart
    manifest = {"seed_id": seed["seed_id"], "status": "ok", "case": "", "files": [],
                "search": {"model": a["model"], "allowed_hosts": a["allowed_hosts"], "usage": tokens,
                           "cost_usd": cost}}
    found_path = trial / "artifacts" / "workspace" / "manifest.json"
    try:
        found = json.loads(found_path.read_text())
        listed = [f for f in found["files"] if isinstance(f, dict) and f.get("path") and f.get("url")]
    except (OSError, ValueError, KeyError, TypeError):
        found, listed = None, []
    if found is None:
        manifest["status"] = "dropped: the search agent left no readable manifest"
    else:
        workspace = task_dir / "workspace"
        shutil.rmtree(workspace, ignore_errors=True)
        workspace.mkdir(parents=True)
        files, left_out = _collect(listed, found_path.parent, workspace)
        verdict = {True: "yes", False: "no"}.get(found.get("sufficient"), str(found.get("sufficient")).lower())
        manifest |= {"case": str(found.get("case", "")), "files": files,
                     "sufficient": verdict, "sufficient_reason": found.get("sufficient_reason", ""),
                     "scope": str(found.get("scope") or "") if verdict == "narrower" else "",
                     "left_out": left_out, "not_found": found.get("not_found", []),
                     "request_would_state": found.get("request_would_state", [])}
        if verdict not in ("yes", "narrower") or (verdict == "narrower" and not manifest["scope"].strip()):
            manifest["status"] = ("dropped: the search agent could not find sufficient files "
                                  f"({manifest['sufficient_reason']})")
        elif not files:
            manifest["status"] = "dropped: the search agent left no usable file"
        if manifest["status"] != "ok":
            shutil.rmtree(workspace)
            manifest["files"] = []
    (task_dir / "workspace.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
    return manifest


def _collect(listed: list[dict], downloaded: Path, workspace: Path) -> tuple[list[dict], list[dict]]:
    """Copy the files the agent listed into the workspace, leaving out invalid ones (missing or empty) and exact
    duplicates. Returns the manifest entries of the files kept, and the ones left out with the reason."""
    files, left_out, seen = [], [], set()
    for f in listed:
        src = (downloaded / f["path"]).resolve()
        name = Path(f["path"]).name
        if not src.is_relative_to(downloaded.resolve()) or not src.is_file() or src.stat().st_size == 0:
            left_out.append({"file": name, "url": f["url"], "why": "missing or empty"})
            continue
        content = src.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if digest in seen or (workspace / name).exists():
            left_out.append({"file": name, "url": f["url"], "why": "duplicate"})
            continue
        seen.add(digest)
        files.append(_save(workspace, name, content, f["url"], digest,
                           what=str(f.get("what", "")), why=str(f.get("why", ""))))
    return files, left_out


def _save(workspace: Path, path: str, content: bytes, url: str, digest: str, **meta) -> dict:
    dest = workspace / path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(content)
    return {"filename": path, "workspace_path": path, "type": dest.suffix.lstrip(".").lower(), "source": "real_public_file",
            "url": url, "bytes": len(content), "sha256": digest, **meta}


# ---------- reading workspace files as text ----------

NO_TEXT = {".zip", ".jpg", ".jpeg", ".png", ".gif"}      # kept in the workspace for the agent; not read in stage 3


def file_text(path: Path) -> str:
    """A workspace or deliverable file as plain text. HTML: visible text with table cells separated by " | ".
    XBRL company facts JSON: a table of recent values (see _facts_text). xlsx: every sheet, formulas shown.
    docx: paragraphs and tables. pdf: the text of its pages, with struck-through and underlined text marked where
    the file is a redline (see _pdf_text). Archives and images: empty. Anything else: the raw text."""
    suffix = path.suffix.lower()
    if suffix in NO_TEXT:
        return ""
    if suffix in (".htm", ".html"):
        return _html_text(path.read_text(errors="replace"))
    if suffix == ".json":
        data = json.loads(path.read_text())
        if isinstance(data, dict) and {"cik", "entityName", "facts"} <= data.keys():      # XBRL company facts
            return _facts_text(data)
    if suffix == ".xlsx":
        return _xlsx_text(path)
    if suffix == ".docx":
        return _docx_text(path)
    if suffix == ".pdf":
        return _pdf_text(str(path), path.stat().st_mtime)
    return path.read_text(errors="replace")


# Strikethrough and underline in a PDF made from a word processor are thin filled rectangles drawn over the text, not
# part of the text, so text extraction drops them. In a redline (an SEC rule filing's Exhibit 5, a marked-up contract)
# that turns deleted language into current language: deleted clauses of a clearing agency's rule became "current"
# evidence nodes and rubric criteria, and the judge read the same text. Measured on that file: a strike line's middle
# sits about 0.23 of the font height above the baseline, an underline's about 0.16 below it.
STRIKE_BAND = (0.12, 0.38)          # rule middle above the baseline, in font heights
UNDERLINE_BAND = (-0.26, -0.06)     # below it
RULE_THICKNESS = 2.0                # a rectangle at most this tall (points) and wider than it is a rule, not a box


def _mul(m: list[float], n: list[float]) -> list[float]:
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return [a * A + b * C, a * B + b * D, c * A + d * C, c * B + d * D, e * A + f * C + E, e * B + f * D + F]


@lru_cache(maxsize=64)
def _pdf_text(path: str, mtime: float) -> str:
    """The text of a PDF's pages. Where some text is struck through, the file is taken as a redline and its pages
    with rules are rendered from their text runs with "[deleted: ...]" around struck text and "[added: ...]" around
    underlined text; a file with no struck text comes out exactly as plain extraction gives it, so an underlined
    heading or a table rule changes nothing. Cached by path and modification time: stage 3 reads a file many times."""
    pages = []
    for page in PdfReader(path).pages:
        rules, runs, font = [], [], [12.0]

        def before(op, args, cm, tm, rules=rules, runs=runs, font=font):
            if op == b"re" and len(args) == 4:
                x, y, w, h = (float(v) for v in args)
                x0, y0 = cm[0] * x + cm[2] * y + cm[4], cm[1] * x + cm[3] * y + cm[5]
                x1, y1 = cm[0] * (x + w) + cm[2] * (y + h) + cm[4], cm[1] * (x + w) + cm[3] * (y + h) + cm[5]
                if abs(y1 - y0) <= RULE_THICKNESS < abs(x1 - x0):
                    rules.append((min(x0, x1), max(x0, x1), (y0 + y1) / 2))
            elif op == b"Tf" and len(args) == 2:
                font[0] = float(args[1])
            elif op in (b"Tj", b"TJ", b"'", b'"'):
                m = _mul(tm, cm)
                runs.append((m[4], m[5], font[0] * (abs(m[3]) or 1.0)))      # start x, baseline y, font height

        text = page.extract_text(visitor_operand_before=before) or ""
        # a cheap first look: is any rule at strike height over a run that starts under it? Only then is the page
        # laid out run by run (several times slower), and the file taken as a redline only if a rule then crosses
        # a letter or digit
        struck = any(rx0 - 2 <= x <= rx1 and STRIKE_BAND[0] < (ry - y) / h < STRIKE_BAND[1]
                     for rx0, rx1, ry in rules for x, y, h in runs if h > 0)
        pages.append((page, text, rules, [x for x, _, _ in runs], struck))
    if not any(struck for *_, struck in pages):
        return "\n".join(text for _, text, *_ in pages)
    laid = [(text, _marked_lines(page, rules, starts) if rules else None) for page, text, rules, starts, _ in pages]
    if not any(kind == "deleted" and re.search(r"[A-Za-z0-9]", part)
               for _, lines in laid if lines for line in lines for kind, part in line):
        return "\n".join(text for text, _ in laid)
    return "\n".join(text if lines is None else _render(lines) for text, lines in laid)


def _marked_lines(page, rules: list[tuple[float, float, float]], starts: list[float]) -> list[list[tuple]]:
    """A page's text runs, line by line, each line a list of (kind, text) with kind "deleted", "added" or None. Runs
    come from pypdf's layout mode, which gives each run's start and end; it shifts every run left by the page's
    leftmost run start, which is added back here. A rule counts only if both its ends lie on text of that line: a
    strike or underline is as long as the text it marks, while a table border or a chart line runs past it (lines
    through the dates of a board packet's charts would otherwise be read as deletions). Within
    a run, characters are placed evenly between its start and end, so a boundary inside a run can be a character or
    two off; it is moved to the nearest space."""
    from pypdf._text_extraction import _layout_mode
    contents = page.get("/Contents")
    if contents is None:
        return []
    groups = _layout_mode.text_show_operations(iter(ContentStream(contents.get_object(), page.pdf, "bytes").operations),
                                               page._layout_mode_fonts(), True, None)
    shift = min(starts, default=0.0)
    spans = [(g["tx"] + shift, g["displaced_tx"] + shift, g["ty"]) for g in groups if g["text"].strip()]

    def on_text(x: float, y: float) -> bool:          # a point at most 3 points off some text of the line at y
        return any(abs(ty - y) < 1.0 and sx0 - 3 <= x <= sx1 + 3 for sx0, sx1, ty in spans)

    lines: list[tuple[float, list[tuple]]] = []
    for g in sorted(groups, key=lambda g: (-g["ty"], g["tx"])):
        text, x0, x1, y, h = g["text"], g["tx"] + shift, g["displaced_tx"] + shift, g["ty"], g["font_height"] or 1.0
        marking = [(rx0, rx1, ry) for rx0, rx1, ry in rules
                   if -1.0 < (ry - y) / h < 1.0 and on_text(rx0, y) and on_text(rx1, y)]
        kinds = []
        for i in range(len(text)):
            cx = x0 + (i + 0.5) * (x1 - x0) / max(len(text), 1)
            kind = None
            for rx0, rx1, ry in marking:
                if rx0 <= cx <= rx1:
                    off = (ry - y) / h
                    if STRIKE_BAND[0] < off < STRIKE_BAND[1]:
                        kind = "deleted"
                    elif UNDERLINE_BAND[0] < off < UNDERLINE_BAND[1] and kind is None:
                        kind = "added"
            kinds.append(kind)
        for b in range(1, len(text)):           # a boundary inside a word moves to the nearest space, up to 3 away
            if kinds[b] != kinds[b - 1] and text[b - 1].isalnum() and text[b].isalnum():
                for d in (1, -1, 2, -2, 3, -3):
                    j = b + d
                    if 0 < j < len(text) and text[j].isspace():
                        lo, hi, k = (b, j, kinds[b - 1]) if j > b else (j, b, kinds[b])
                        kinds[lo:hi] = [k] * (hi - lo)
                        break
        segments = []
        for ch, kind in zip(text, kinds):
            if segments and segments[-1][0] == kind:
                segments[-1][1] += ch
            else:
                segments.append([kind, ch])
        if lines and abs(lines[-1][0] - y) < 1.0:
            lines[-1][1].extend(tuple(s) for s in segments)
        else:
            lines.append((y, [tuple(s) for s in segments]))
    return [segments for _, segments in lines]


def _render(lines: list[list[tuple]]) -> str:
    """Lines of (kind, text) as text, with "[deleted: ...]" and "[added: ...]" around marked runs; a mark that goes on
    to the next line is closed at the end of the line and opened again."""
    out = []
    for line in lines:
        parts, kind_open, buf = [], None, ""
        for kind, text in line + [("end", "")]:            # the sentinel flushes the last run
            if kind != kind_open:
                if buf.strip():
                    parts.append(f"[{kind_open}: {buf.strip()}] " if kind_open else buf)
                elif buf:
                    parts.append(buf)
                kind_open, buf = kind, ""
            buf += text
        out.append(re.sub(r"[ \t]+", " ", "".join(parts)).strip())
    return "\n".join(out)


def _html_text(html: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "ix:header", "head"]):
        tag.decompose()
    for hidden in soup.find_all(style=re.compile(r"display:\s*none")):
        hidden.decompose()
    for row in soup.find_all("tr"):
        cells = [re.sub(r"\s+", " ", c.get_text(" ")).strip() for c in row.find_all(["td", "th"])]
        row.replace_with(soup.new_string(" | ".join(c for c in cells if c) + "\n"))
    text = soup.get_text("\n")
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def _facts_text(facts: dict, since_years: int = 5) -> str:
    """XBRL company facts as lines "concept | unit | period | value | form filed". Only values reported in 10-K and
    10-Q filings of the last few years (a case may lie a few years back); the JSON itself holds the company's whole
    history."""
    cutoff = (date.today() - timedelta(days=365 * since_years)).isoformat()
    lines = [f"{facts.get('entityName')} (CIK {facts.get('cik')}) — XBRL facts reported since {cutoff}",
             "concept | label | unit | period | value | form, filed"]
    for taxonomy, concepts in facts.get("facts", {}).items():
        for concept, body in concepts.items():
            for unit, values in body.get("units", {}).items():
                latest = {}                          # one line per period: the most recently filed value
                for v in values:
                    if v.get("form") in ("10-K", "10-Q") and v.get("filed", "") >= cutoff:
                        period = f"{v['start']}..{v['end']}" if v.get("start") else v["end"]
                        if period not in latest or v["filed"] > latest[period]["filed"]:
                            latest[period] = v
                for period, v in sorted(latest.items()):
                    lines.append(f"{taxonomy}:{concept} | {body.get('label')} | {unit} | {period} | {v['val']} | "
                                 f"{v['form']}, {v['filed']}")
    return "\n".join(lines)


def _xlsx_text(path: Path) -> str:
    from openpyxl import load_workbook
    formulas, values = load_workbook(path), load_workbook(path, data_only=True)
    out = []
    for ws in formulas.worksheets:
        out.append(f"## sheet: {ws.title} ({ws.max_row} rows x {ws.max_column} columns)")
        cached = values[ws.title]
        for row in ws.iter_rows():
            cells = []
            for c in row:
                if c.value is None:
                    continue
                shown = c.value
                if isinstance(shown, str) and shown.startswith("="):
                    shown = f"{shown} -> {cached[c.coordinate].value}"   # None if never calculated by a spreadsheet app
                cells.append(f"{c.coordinate}: {shown}")
            if cells:
                out.append(" | ".join(cells))
    return "\n".join(out)


def _docx_text(path: Path) -> str:
    import docx
    document = docx.Document(str(path))
    out = [f"[{p.style.name}] {p.text}" if p.style.name.startswith("Heading") else p.text
           for p in document.paragraphs if p.text.strip()]
    for i, table in enumerate(document.tables, 1):
        out.append(f"## table {i}")
        out += [" | ".join(c.text.strip() for c in row.cells) for row in table.rows]
    return "\n".join(out)
