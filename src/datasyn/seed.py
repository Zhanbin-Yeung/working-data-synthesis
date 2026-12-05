"""Stage 1: O*NET-grounded task-form seeds (GraphForge 3.1).

A seed fixes what kind of work a task will be before any file is retrieved:

    occupation          an O*NET occupation
    dwa                 one of its Detailed Work Activities (GraphForge's controlled "task type")
    work_demand         what someone in the occupation needs done; names no company, event, dataset or result
    execution_pattern   how the work is mainly carried out, one of GraphForge's 16 patterns
    input_file_family   the file formats the work is expected to start from
    evidence            passages that support the work demand, and where they come from

GraphForge retrieves professional passages for each (occupation, DWA) pair and keeps only the work demands those
passages support. Here the direction is the other way round, as in the skill route of WorkFactory (arXiv 2610.37161): the passages are public
skill documents (SKILL.md files in GitHub repositories) that describe professional workflows, and the occupation is
found for them. Three steps, each written to data/graphforge/ and done once:

  1. fetch_skills -> skills.jsonl. Every SKILL.md of the repositories the settings list, each pinned to a commit,
     without exact duplicates. The documents are kept under data/raw/skills/ and are only ever read as text.
  2. derive_situations -> situations.jsonl. The model reads one skill document and derives who would need this
     work done and to what end (role, setting, event, objective; prompts/situation_derive.md); a second call maps
     each role to the closest O*NET occupation (prompts/situation_occupation.md). Situations outside the configured
     occupations go no further.
  3. build -> seeds.jsonl. One situation becomes a seed with one model call (prompts/seed.md). The program then
     checks the model's answer:
     - every quoted passage must really be in the skill document, otherwise the demand counts as unsupported;
     - the DWA must be one O*NET lists for the occupation, and the pattern must be in the vocabulary.

`needed_inputs` (kinds of source documents the work needs) is this project's own field, not the paper's; it goes
into the search agent's brief in stage 2 as the list of materials to look for.

select() picks seeds for a batch by marginal coverage, the paper's rule.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import pandas as pd
import requests
import yaml

from . import HOME, llm, prompt
from .config import RAW, ROOT, soc_codes

SKILLS, SITUATIONS, SEEDS = HOME / "skills.jsonl", HOME / "situations.jsonl", HOME / "seeds.jsonl"
SKILLS_RAW = RAW / "skills"
DWA_FILE = RAW / "onet" / "tasks_to_dwas.csv"
GITHUB_API = "https://api.github.com/repos"
GITHUB_RAW = "https://raw.githubusercontent.com"

# Figure 2a of the paper.
EXECUTION_PATTERNS = [
    "Data analysis & reporting", "Research & source synthesis", "Criteria-based evaluation", "Structured completion",
    "Quantitative modeling", "Option evaluation & recommendation", "Process, policy & control design",
    "Technical specification & design", "Transaction / case package", "Artifact revision",
    "Instruction & presentation", "Technical implementation", "Stakeholder communication",
    "Investigation & adjudication", "Reconciliation & exceptions", "Planning & allocation",
]
FILE_FAMILIES = ["PDF", "XLSX", "HTML", "CSV", "DOCX", "JSON", "TXT", "PPTX"]

_STR = {"type": "string"}
DERIVE_SCHEMA = {"type": "object", "properties": {
    "purpose": _STR, "applicability": _STR, "prerequisites": _STR, "operations": {"type": "array", "items": _STR},
    "situations": {"type": "array", "items": {"type": "object", "properties": {
        "role": _STR, "setting": _STR, "event": _STR, "objective": _STR},
        "required": ["role", "setting", "event", "objective"], "additionalProperties": False}}},
    "required": ["purpose", "applicability", "prerequisites", "operations", "situations"],
    "additionalProperties": False}
OCCUPATION_SCHEMA = {"type": "object", "properties": {"mappings": {"type": "array", "items": {"type": "object", "properties": {
    "index": {"type": "integer"}, "soc_code": _STR, "fit": {"type": "string", "enum": ["exact", "approximate"]}},
    "required": ["index", "soc_code", "fit"], "additionalProperties": False}}}, "required": ["mappings"],
    "additionalProperties": False}
SCHEMA = {
    "type": "object",
    "properties": {
        "work_demand": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "supported": {"type": "boolean"},
        "dwa_id": {"type": "string"},
        "execution_pattern": {"type": "string", "enum": EXECUTION_PATTERNS},
        "input_file_family": {"type": "array", "items": {"type": "string", "enum": FILE_FAMILIES}},
        "needed_inputs": {"type": "array", "items": {"type": "string"}},
        "reason": {"type": "string"},
    },
    "required": ["work_demand", "evidence", "supported", "dwa_id", "execution_pattern", "input_file_family",
                 "needed_inputs", "reason"],
    "additionalProperties": False,
}


# ---------- 1. skills ----------

def fetch_skills(cfg: dict) -> list[dict]:
    """The skills of the repositories in the settings (`skills`), one row each: skill_id, name, description and
    where it comes from. The same skill is often repeated word for word in several plugins of one repository, so
    skills are told apart by their body. Writes skills.jsonl and returns its rows."""
    rows, seen = [], set()
    for src in cfg["skills"]:
        repo, ref, prefix = src["repo"], src["ref"], src.get("path", "")
        license_id = (requests.get(f"{GITHUB_API}/{repo}", timeout=60).json().get("license") or {}).get("spdx_id")
        tree = requests.get(f"{GITHUB_API}/{repo}/git/trees/{ref}?recursive=1", timeout=60)
        tree.raise_for_status()
        for path in sorted(t["path"] for t in tree.json()["tree"]
                           if t["path"].endswith("SKILL.md") and t["path"].startswith(prefix)):
            name, description, body = _parse_skill(_skill_file(repo, ref, path), fallback_name=Path(path).parent.name)
            digest = hashlib.sha256(body.strip().encode()).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            rows.append({"skill_id": f"{repo}/{name}", "name": name, "description": description,
                         "repo": repo, "ref": ref, "path": path, "license": license_id})
    same_id = Counter(r["skill_id"] for r in rows)       # same name, different body, in one repository: use the path
    for r in rows:
        if same_id[r["skill_id"]] > 1:
            r["skill_id"] = f"{r['repo']}/{r['path']}"
    _write_lines(SKILLS, rows)
    return rows


def skill_text(skill: dict) -> str:
    """The full SKILL.md of one row of skills.jsonl."""
    return _skill_file(skill["repo"], skill["ref"], skill["path"])


def _skill_file(repo: str, ref: str, path: str) -> str:
    """One SKILL.md, downloaded to data/raw/skills/<repository>/<first 8 of the commit>/ if it is not there yet."""
    local = SKILLS_RAW / repo.replace("/", "__") / ref[:8] / path
    if not local.exists():
        r = requests.get(f"{GITHUB_RAW}/{repo}/{ref}/{path}", timeout=60)
        r.raise_for_status()
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(r.content)
    return local.read_text(errors="replace")


def _parse_skill(text: str, fallback_name: str) -> tuple[str, str, str]:
    """The name and description in a SKILL.md's front matter (the description may run over several lines), and
    the body."""
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", text, re.S)
    if not m:
        return fallback_name, "", text
    front, body = m.groups()
    meta = yaml.safe_load(front) or {}
    name = str(meta.get("name") or fallback_name).strip()
    description = re.sub(r"\s+", " ", str(meta.get("description") or "")).strip()
    return name, description, body


# ---------- 2. situations ----------

def derive_situations(cfg: dict) -> list[dict]:
    """Derive situations for every skill that has none yet and append them to situations.jsonl; the skill list is
    fetched first if it is not there. Returns the new rows. A skill whose derivation fails is skipped and tried
    again next time."""
    done = {r["skill_id"] for r in load(SITUATIONS)}
    todo = [s for s in (load(SKILLS) or fetch_skills(cfg)) if s["skill_id"] not in done]
    titles = pd.read_csv(ROOT / cfg["onet"]["file"])[["O*NET-SOC Code", "Title"]].drop_duplicates()
    titles = dict(zip(titles["O*NET-SOC Code"], titles["Title"]))
    occupations = "\n".join(f"{code} {title}" for code, title in titles.items())
    domain = set(soc_codes(cfg))
    model = {"model": cfg["llm"]["model"], "effort": cfg["llm"]["effort"]}

    def one(skill: dict) -> list[dict]:
        try:
            derived = llm.call_json(prompt("situation_derive").format(skill=skill_text(skill)), DERIVE_SCHEMA, **model)
            found = derived["situations"]
            mapped = llm.call_json(prompt("situation_occupation").format(
                situations=_situations_text(found), occupations=occupations),
                OCCUPATION_SCHEMA, **model)["mappings"] if found else []
        except Exception as e:                     # one skill failing must not lose the others
            print(f"skipped {skill['skill_id']}: {type(e).__name__}: {str(e)[:120]}")
            return []
        by_index = {m["index"]: m for m in mapped}
        rows = []
        for i, s in enumerate(found, 1):
            soc = by_index.get(i, {}).get("soc_code")
            soc = soc if soc in titles else None
            rows.append({"situation_id": f"{skill['skill_id']}#{i}", "skill_id": skill["skill_id"],
                         "skill": skill["name"], **s, "prerequisites": derived["prerequisites"], "soc_code": soc,
                         "soc_title": titles.get(soc), "fit": by_index.get(i, {}).get("fit"),
                         "in_domain": soc in domain, "derived_by": model["model"]})
        return rows

    new = [row for rows in llm.pmap(one, todo, cfg["llm"]["workers"]) for row in rows]
    SITUATIONS.parent.mkdir(parents=True, exist_ok=True)
    with SITUATIONS.open("a") as f:
        f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in new)
    return new


def _situations_text(situations: list[dict]) -> str:
    return "\n".join(f"{i}. role: {s['role']}\n   setting: {s['setting']}\n   event: {s['event']}\n   objective: {s['objective']}"
                     for i, s in enumerate(situations, 1))


def candidates(cfg: dict) -> list[dict]:
    """The situations that fall in the configured occupations."""
    domain = set(soc_codes(cfg))
    return [r for r in load(SITUATIONS) if r["soc_code"] in domain]


# ---------- 3. seeds ----------

def occupation_dwas(soc_code: str) -> dict[str, dict]:
    """The DWAs O*NET lists for one occupation: id -> {name, tasks}."""
    df = pd.read_csv(DWA_FILE)
    df = df[df["O*NET-SOC Code"] == soc_code]
    return {dwa_id: {"name": g["DWA Element Name"].iloc[0], "tasks": sorted(g["Task"].unique())}
            for dwa_id, g in df.groupby("DWA Element ID")}


def make(situation: dict, skill: dict, cfg: dict, seed_id: str) -> dict:
    """One situation -> one seed. `status` is "ok" or says why the seed was dropped."""
    text = skill_text(skill)
    dwas = occupation_dwas(situation["soc_code"])
    dwa_lines = "\n".join(f"- {i}: {d['name']}\n    covers: " + " | ".join(d["tasks"]) for i, d in dwas.items())
    out = llm.call_json(
        prompt("seed").format(occupation=situation["soc_title"], role=situation["role"], setting=situation["setting"],
                              objective=situation["objective"], skill_text=text, dwas=dwa_lines,
                              patterns="\n".join(f"- {p}" for p in EXECUTION_PATTERNS)),
        SCHEMA, model=cfg["llm"]["model"], effort=cfg["llm"]["effort"])

    quotes_found = [q for q in out["evidence"] if _contains(text, q)]
    if not out["supported"]:
        status = "dropped: the skill document does not support the demand"
    elif not quotes_found:
        status = "dropped: no quoted passage is in the skill document"
    elif out["dwa_id"] not in dwas:
        status = "dropped: no DWA of the occupation fits"
    else:
        status = "ok"
    return {
        "seed_id": seed_id,
        "status": status,
        "occupation": {"soc_code": situation["soc_code"], "title": situation["soc_title"]},
        "dwa": {"id": out["dwa_id"], "name": dwas.get(out["dwa_id"], {}).get("name")},
        "work_demand": out["work_demand"],
        "execution_pattern": out["execution_pattern"],
        "input_file_family": out["input_file_family"],
        "needed_inputs": out["needed_inputs"],
        "evidence": {"source": f"{skill['repo']}@{skill['ref'][:8]}:{skill['path']}", "license": skill.get("license"),
                     "passages": quotes_found, "passages_not_found": len(out["evidence"]) - len(quotes_found)},
        "derived_from": {"situation_id": situation["situation_id"], "role": situation["role"],
                         "objective": situation["objective"]},
        "reason": out["reason"],
    }


def build(cfg: dict, situation_ids: list[str] | None = None, limit: int | None = None) -> list[dict]:
    """Seeds for the named situations, or for the first `limit` situations of distinct skills, or for every
    situation that has no seed yet."""
    rows = candidates(cfg)
    ids = seed_ids(rows)
    # a seed keeps the id it already has: task folders are named after it
    have = {s["derived_from"]["situation_id"]: s["seed_id"] for s in load(SEEDS)}
    taken = set(have.values())
    ids = {k: (v if v not in taken else f"{k.split('/')[0]}-{v}") for k, v in ids.items()} | have
    if not situation_ids and not limit:
        rows = [r for r in rows if r["situation_id"] not in have]
    if situation_ids:
        rows = [r for r in rows if r["situation_id"] in set(situation_ids)]
    elif limit:
        seen, picked = set(), []
        for r in rows:
            if r["skill_id"] not in seen:
                seen.add(r["skill_id"])
                picked.append(r)
        rows = picked[:limit]
    skills = {s["skill_id"]: s for s in load(SKILLS)}
    return llm.pmap(lambda r: make(r, skills[r["skill_id"]], cfg, ids[r["situation_id"]]), rows,
                    cfg["llm"]["workers"])


def seed_ids(rows: list[dict]) -> dict[str, str]:
    """situation_id -> seed id, e.g. anthropics/financial-services/earnings-analysis#5 -> earnings-analysis-5.
    Two repositories can have a skill of the same name; those get the repository owner in front."""
    owners: dict[str, set] = {}
    for r in rows:
        owners.setdefault(r["skill"], set()).add(r["skill_id"].split("/")[0])
    slug = lambda s: re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")   # noqa: E731
    return {r["situation_id"]: slug((r["skill_id"].split("/")[0] + "-" if len(owners[r["skill"]]) > 1 else "")
                                    + r["situation_id"].split("/")[-1]) for r in rows}


def write(seeds: list[dict]) -> None:
    """Add seeds to seeds.jsonl, replacing those with the same id."""
    old = {s["seed_id"]: s for s in load(SEEDS)}
    old.update({s["seed_id"]: s for s in seeds})
    _write_lines(SEEDS, list(old.values()))


def _contains(text: str, quote: str) -> bool:
    """Whether the quote is in the text, ignoring whitespace, case and markdown emphasis marks."""
    norm = lambda s: re.sub(r"[\s*_`]+", " ", s).strip().lower()   # noqa: E731
    return len(norm(quote)) >= 20 and norm(quote) in norm(text)


# ---------- choosing seeds for a batch ----------

def dimensions(seed: dict) -> dict[str, str]:
    """The four dimensions GraphForge balances: occupation, DWA task type, execution pattern, input file family."""
    return {"occupation": seed["occupation"]["soc_code"], "dwa": seed["dwa"]["id"],
            "execution_pattern": seed["execution_pattern"],
            "input_file_family": "+".join(sorted(seed["input_file_family"]))}


def select(pool: list[dict], n: int, taken: list[dict]) -> list[dict]:
    """Pick n seeds from the pool by marginal coverage, as in the paper: the gain of a candidate is the sum over
    the four dimensions of 1 / (1 + number of already chosen seeds with the candidate's value in that dimension);
    take the candidate with the highest gain, ties broken by a hash of the seed id, and repeat. `taken` are the
    seeds already used, so a later batch fills what earlier ones left thin instead of repeating them."""
    counts: dict[tuple, int] = {}
    for t in taken:
        for d, v in dimensions(t).items():
            counts[(d, v)] = counts.get((d, v), 0) + 1
    used = {t["seed_id"] for t in taken}
    rest = [c for c in pool if c["status"] == "ok" and c["seed_id"] not in used]
    chosen = []
    while rest and len(chosen) < n:
        gain = lambda c: sum(1 / (1 + counts.get(k, 0)) for k in dimensions(c).items())   # noqa: E731
        best = max(rest, key=lambda c: (gain(c), hashlib.sha256(c["seed_id"].encode()).hexdigest()))
        chosen.append(best)
        rest.remove(best)
        for k in dimensions(best).items():
            counts[k] = counts.get(k, 0) + 1
    return chosen


# ---------- files ----------

def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()] if path.exists() else []


def _write_lines(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
