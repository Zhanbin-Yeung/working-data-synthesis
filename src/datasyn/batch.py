"""Running the five stages for one seed, for a batch of seeds, and summing up what came out.

run_task      one seed through stages 2 to 5 (stage 1 made the seed). A seed for which no sufficient real files
              are found stops at stage 2. If the teacher's first run handed in no readable deliverable, the teacher
              runs once more on the same task (the paper's missing-trajectory case); the task and the rubric are not
              changed after the teacher has run. Whatever happens is recorded in the task folder, so a batch can be
              resumed; a workspace that is already built is kept, not searched for again.
run_batch     picks the next seeds by coverage (seed.select, the paper's rule) and runs several tasks at once.
summarize     reads every task folder and writes SUMMARY.md and summary.csv: the construction funnel (as in the
              paper's Table 4b), coverage of occupations and execution patterns, signals of task quality, tool
              calls and cost. Like TASK.md it is a document for people and is written in Chinese.
export        writes every judged task as a dataset: its trajectory with the task it worked, and its deliverables.

How far a task got is read from its files, there is no separate state:
    workspace.json says "dropped"        -> dropped at stage 2
    admission.json exists                -> admitted or rejected
    error.json exists                    -> a stage raised an error; the batch retries it next time
    anything else                        -> not finished; the batch runs it again
"""
from __future__ import annotations

import csv
import gzip
import json
import shutil
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import HOME, TASKS, admission, agents, llm, report, seed, specification, teacher, workspace


def run_task(seed_: dict, cfg: dict, log=print) -> dict:
    """One seed through stages 2 to 5. Returns the task's row of the summary."""
    agents.check_all(cfg)
    task_id = seed_["seed_id"]
    task_dir = TASKS / task_id
    task_dir.mkdir(parents=True, exist_ok=True)
    (task_dir / "error.json").unlink(missing_ok=True)
    (task_dir / "seed.json").write_text(json.dumps(seed_, indent=1, ensure_ascii=False))
    stage = "2 workspace"
    try:
        with llm.tagged(task_id):
            m = _built_workspace(task_dir) or workspace.build(seed_, task_dir, cfg)
            log(f"[{task_id}] stage 2: {m['status']} {m.get('case', '')}")
            if m["status"] == "ok":
                stage = "3 specification"
                built = specification.build(task_dir, cfg)
                log(f"[{task_id}] stage 3: { {k: v for k, v in built.items() if k != 'problems'} }")
                stage = "4 teacher"
                r = teacher.run(task_dir, "initial", cfg)
                log(f"[{task_id}] stage 4: the teacher {'finished' if r['finished'] else 'did not finish'}, {r['tool_calls']} tool calls")
                run = "initial"
                missing = handed_in_nothing(task_dir, "initial")
                if missing:              # a required file missing or not opening: one more run, nothing changed
                    stage = "4 teacher (rerun)"
                    r = teacher.run(task_dir, "rerun", cfg)
                    run = "rerun"
                    log(f"[{task_id}] stage 4: {missing} not handed in, run once more: "
                        f"{'finished' if r['finished'] else 'did not finish'}, {r['tool_calls']} tool calls")
                stage = "5 admission"
                adm = admission.admit(task_dir, run, cfg)
                log(f"[{task_id}] stage 5: checklist met {adm['coverage']}, {'admitted' if adm['admitted'] else 'not admitted'} ({adm['reason']})")
    except Exception as e:                       # recorded, so one failed task does not stop a batch
        (task_dir / "error.json").write_text(json.dumps(
            {"stage": stage, "error": f"{type(e).__name__}: {e}", "traceback": traceback.format_exc()[-3000:]},
            indent=1, ensure_ascii=False))
        log(f"[{task_id}] failed in stage {stage}: {type(e).__name__}: {str(e)[:200]}")
    # the single model calls of stage 3 at list prices; each agent's cost is in its own record
    (task_dir / "cost.json").write_text(json.dumps({"model_calls_usd": round(llm.spent_by(task_id), 4)}))
    report.write(task_dir)
    return row(task_dir)


def handed_in_nothing(task_dir: Path, run_name: str) -> list[str]:
    """The required deliverables a run did not hand in readable: missing from output/ or not opening. Missing
    sheets or formulas are not counted here; stage 5 checks those."""
    spec = json.loads((task_dir / "specification.json").read_text())
    _, checks = admission.deterministic_checks(spec["deliverable_files_spec"], task_dir / "runs" / run_name / "output")
    return [c["check"].rsplit(" ", 1)[0] for c in checks
            if not c["ok"] and c["check"].endswith((" exists", " opens"))]


def _built_workspace(task_dir: Path) -> dict | None:
    """The workspace manifest, if stage 2 already built this task's workspace and every file is still there."""
    path = task_dir / "workspace.json"
    m = json.loads(path.read_text()) if path.exists() else {}
    there = m.get("files") and all((task_dir / "workspace" / f["workspace_path"]).is_file() for f in m["files"])
    return m if m.get("status") == "ok" and there else None


def state(task_dir: Path) -> str:
    if (task_dir / "error.json").exists():
        return "error"
    if (task_dir / "admission.json").exists():
        return "admitted" if json.loads((task_dir / "admission.json").read_text())["admitted"] else "rejected"
    manifest = task_dir / "workspace.json"
    if manifest.exists() and json.loads(manifest.read_text())["status"].startswith("dropped"):
        return "dropped at stage 2"
    return "unfinished"


def run_batch(cfg: dict, n: int, workers: int, log=print, dry_run: bool = False) -> list[dict]:
    """Run n more seeds: first the ones an earlier batch left unfinished or in error, then new ones chosen by
    coverage against everything already attempted. dry_run only says which seeds it would run."""
    skip = set(cfg.get("skip_skills", []))     # skills that describe a data tool, not a piece of work
    pool = {s["seed_id"]: s for s in seed.load(seed.SEEDS) if s["status"] == "ok"
            and s["derived_from"]["situation_id"].split("#")[0].split("/")[-1] not in skip}
    attempted = [d.name for d in sorted(TASKS.glob("*")) if d.is_dir()]
    retry = [pool[t] for t in attempted if t in pool and state(TASKS / t) in ("error", "unfinished")]
    taken = [pool[t] for t in attempted if t in pool]
    todo = retry[:n] + seed.select(list(pool.values()), n - len(retry[:n]), taken)
    if len(todo) < n:
        log(f"not enough seeds: {n} wanted, {len(todo)} unused (make more with `datasyn seed`)")
    log(f"{len(retry[:n])} resumed, {len(todo) - len(retry[:n])} new:")
    for t in todo:
        log(f"  {t['seed_id']}  |  {t['occupation']['title']}  |  {t['execution_pattern']}  |  {t['dwa']['name']}")
    if dry_run:
        return []
    with ThreadPoolExecutor(max(1, workers)) as ex:
        rows = list(ex.map(lambda s: run_task(s, cfg, log), todo))
    summarize()
    return rows


# ---------- summary ----------

def row(task_dir: Path) -> dict:
    """Everything the summary shows about one task, read from its folder."""
    def load(name: str):
        path = task_dir / name
        return json.loads(path.read_text()) if path.exists() else None

    seed_, manifest, graph, spec = load("seed.json"), load("workspace.json"), load("evidence_graph.json"), load("specification.json")
    adm, cost, err = load("admission.json"), load("cost.json"), load("error.json")
    fix = load("reference/fix.json")
    runs = [json.loads(p.read_text()) for p in sorted((task_dir / "runs").glob("*/result.json"))
            if p.parent.name in ("initial", "rerun")] if (task_dir / "runs").exists() else []
    kept = next((r for r in runs if adm and r["run"] == adm["run"]), None)
    criteria = spec["rubric_json"]["criteria"] if spec else []
    return {
        "task_id": task_dir.name, "state": state(task_dir),
        "occupation": seed_["occupation"]["title"] if seed_ else "", "dwa": seed_["dwa"]["name"] if seed_ else "",
        "execution_pattern": seed_["execution_pattern"] if seed_ else "",
        "case": (manifest or {}).get("case", "")[:80],
        "files": len((manifest or {}).get("files", [])),
        "narrower_scope": bool((manifest or {}).get("scope")),
        "nodes": len(graph["nodes"]) if graph else "", "cross_file_edges": sum(e["cross_file"] for e in graph["edges"]) if graph else "",
        "statement_words": len(spec["prompt"].split()) if spec else "",
        "criteria": len(criteria) if spec else "",
        "numeric_criteria": sum(c.get("expected_value") is not None for c in criteria) if spec else "",
        "reference_attempt_used": spec.get("reference_attempt_used", "") if spec else "",
        "blocked_entries": fix["entries"] if fix else "", "statement_fixed": fix["changed"] if fix else "",
        "teacher_runs": len(runs), "tool_calls": kept["tool_calls"] if kept else "",
        "teacher_minutes": round(kept["seconds"] / 60, 1) if kept and kept["seconds"] else "",
        # the share of the checklist's lines met (all must be), and of the detailed criteria (recorded only)
        "coverage": adm.get("coverage", "") if adm else "",
        "detail_coverage": adm.get("detail_coverage", "") if adm else "",
        "numbers_found": f"{adm['number_search']['found']}/{adm['number_search']['of']}" if adm else "",
        "judge_program_disagree": len(adm.get("judge_and_program_disagree", [])) if adm else "",
        "search_usd": ((manifest or {}).get("search") or {}).get("cost_usd", ""),
        "teacher_usd": round(sum(r["cost_usd"] for r in runs), 3) if runs else "",
        "judge_usd": adm["judge"]["cost_usd"] if adm and adm.get("judge") else "",
        "model_calls_usd": cost["model_calls_usd"] if cost else "",
        "note": (err["stage"] + ": " + err["error"][:120]) if err else
                (manifest["status"][:160] if manifest and manifest["status"] != "ok" else ""),
    }


def summarize() -> Path:
    """Write SUMMARY.md and summary.csv over all task folders. Returns the path of SUMMARY.md."""
    rows = [row(d) for d in sorted(TASKS.glob("*")) if d.is_dir()]
    if not rows:
        raise SystemExit("no task yet")
    with open(HOME / "summary.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    n = len(rows)
    states = Counter(r["state"] for r in rows)
    built = [r for r in rows if r["nodes"] != ""]
    judged = [r for r in rows if r["coverage"] != ""]
    covered = [r["coverage"] for r in judged if r["coverage"] not in ("", None)]
    detail = [r["detail_coverage"] for r in judged if r["detail_coverage"] not in ("", None)]
    mean = lambda xs, digits=1: round(sum(xs) / len(xs), digits) if xs else "—"     # noqa: E731
    funnel = [("进入第 2 阶段的 seed", n),
              ("第 2 阶段淘汰（没找到够用的真实文件）", states["dropped at stage 2"]),
              ("出了题（走完第 3 阶段）", len(built)), ("打了分（走完第 5 阶段）", len(judged)),
              ("通过准入", states["admitted"]),
              ("出错或没跑完", states["error"] + states["unfinished"])]
    out = ["# 汇总", "", f"共 {n} 条 seed 进入第 2 阶段。数字都是从各题的文件夹里读出来的。", "",
           "## 漏斗", "", "| 阶段 | 数量 | 占比 |", "|---|---|---|"]
    out += [f"| {name} | {k} | {k / n:.0%} |" for name, k in funnel] + [""]

    out += ["## 覆盖面", "", "| occupation | 进入 | 通过 |", "|---|---|---|"]
    for occ, k in Counter(r["occupation"] for r in rows).most_common():
        out.append(f"| {occ} | {k} | {sum(r['occupation'] == occ and r['state'] == 'admitted' for r in rows)} |")
    out += ["", "| execution pattern | 进入 | 通过 |", "|---|---|---|"]
    for p, k in Counter(r["execution_pattern"] for r in rows).most_common():
        out.append(f"| {p} | {k} | {sum(r['execution_pattern'] == p and r['state'] == 'admitted' for r in rows)} |")
    out += ["", f"不同的 DWA：{len({r['dwa'] for r in rows})} 个；通过的题里 {len({r['dwa'] for r in rows if r['state'] == 'admitted'})} 个。", ""]

    if judged:
        out += ["## 题目质量信号（只算出了题的）", "", "| 信号 | 数值 |", "|---|---|",
                f"| 试做发现做不了、改了题面的题 | {sum(r['statement_fixed'] is True for r in built)} / {len(built)} |",
                f"| 写评分标准时没用上试做的题（试做没做完或没留交接说明） | {sum(r['reference_attempt_used'] is False for r in built)} / {len(built)} |",
                f"| 题面长度（词），平均 | {mean([r['statement_words'] for r in built])} |",
                f"| 评分标准，平均每题 | {mean([r['criteria'] for r in built])} |",
                f"| 其中期望数字由程序算出，平均每题 | {mean([r['numeric_criteria'] for r in built])} |",
                f"| 打分给满分但程序没找到数字的标准，平均每题 | {mean([r['judge_program_disagree'] for r in judged])} |", "",
                "## 做题和花费（只算打了分的）", "", "| 项目 | 数值 |", "|---|---|",
                f"| 工具调用次数，平均（最少 – 最多） | {mean([r['tool_calls'] for r in judged])}（{min(r['tool_calls'] for r in judged)} – {max(r['tool_calls'] for r in judged)}） |",
                f"| 做题耗时（分钟），平均 | {mean([r['teacher_minutes'] for r in judged if r['teacher_minutes'] != ''])} |",
                *([f"| 题面清单做到的比例，平均（最低 – 最高） | {mean(covered, 3)}（{min(covered)} – {max(covered)}） |"] if covered else []),
                *([f"| 细节标准满足的比例（只记录），平均（最低 – 最高） | {mean(detail, 3)}（{min(detail)} – {max(detail)}） |"] if detail else []),
                f"| 第 2 阶段找文件花费（美元，牌价），平均每次（有记录的） | {mean([r['search_usd'] for r in rows if r['search_usd'] != ''], 2)} |",
                f"| 做题花费（美元，牌价），平均每题 | {mean([r['teacher_usd'] for r in judged], 2)} |",
                f"| 打分花费（美元），平均每题 | {mean([r['judge_usd'] for r in judged if r['judge_usd'] != ''], 2)} |", "",
                "花费按配置里的价格算，配置里价格记为 0 的模型（价格未知）不计入。", ""]

    out += ["## 每道题", "", "| 题 | occupation | 案例 | 状态 | 文件 | 标准 | 调用 | 清单做到 | 细节满足 | 备注 |", "|---|---|---|---|---|---|---|---|---|---|"]
    label = {"admitted": "通过", "rejected": "不通过", "dropped at stage 2": "第 2 阶段淘汰", "error": "出错", "unfinished": "没跑完"}
    for r in rows:
        out.append(f"| [{r['task_id']}](tasks/{r['task_id']}/TASK.md) | {r['occupation']} | {r['case']} | {label[r['state']]} | "
                   f"{r['files'] or ''} | {r['criteria']} | {r['tool_calls']} | {r['coverage']} | {r['detail_coverage']} | {r['note'][:80]} |")
    path = HOME / "SUMMARY.md"
    path.write_text("\n".join(out) + "\n")
    return path


def export(out: Path, tasks: Path = TASKS, max_file_mb: float = 50) -> dict:
    """Write every judged task, admitted or not, as a dataset in out/: trajectories.jsonl.gz, one row per task (its
    seed, the task statement with the files and deliverables it names, the rubric, the teacher's messages, the
    checklist with each line's verdict and the admission decision; field names as in the released GraphForge data
    where it has them), and deliverables/<task>/, the files the teacher handed in. A file larger than max_file_mb is
    left out and named in the row. Returns counts."""
    shutil.rmtree(out / "deliverables", ignore_errors=True)
    rows = []
    for task_dir in sorted(d for d in tasks.glob("*") if (d / "admission.json").exists()):
        def load(name: str):
            return json.loads((task_dir / name).read_text())
        adm, spec, seed_, manifest = load("admission.json"), load("specification.json"), load("seed.json"), load("workspace.json")
        run = task_dir / "runs" / adm["run"]
        result = json.loads((run / "result.json").read_text())
        handed_in, left_out = [], []
        for f in sorted((run / "output").glob("*")):
            if not f.is_file():                      # the renderings admission made (_recalculated/, _pdf/)
                continue
            if f.stat().st_size > max_file_mb * 1e6:
                left_out.append(f.name)
                continue
            (out / "deliverables" / task_dir.name).mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, out / "deliverables" / task_dir.name / f.name)
            handed_in.append(f.name)
        rows.append({
            "task_id": task_dir.name, "admitted": adm["admitted"], "reason": adm["reason"],
            "occupation": seed_["occupation"]["title"], "dwa": seed_["dwa"]["name"],
            "execution_pattern": seed_["execution_pattern"], "case": manifest.get("case", ""),
            "prompt": spec["prompt"], "reference_files_spec": spec["reference_files_spec"],
            "deliverable_files_spec": spec["deliverable_files_spec"], "rubric_json": spec["rubric_json"],
            "teacher": {k: result.get(k) for k in ("model", "scaffold", "turns", "tool_calls", "seconds", "finished")},
            "messages": json.loads((run / "trajectory.json").read_text())["messages"],
            "deliverables": handed_in, "deliverables_left_out": left_out,
            "checklist": [{"criterion_id": r["criterion_id"], "line": r.get("line", ""), "met": r["met"] >= 1}
                          for r in adm["criteria"] if r["criterion_id"].startswith("s")],
            "wrong": adm.get("wrong", []),
        })
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "trajectories.jsonl.gz", "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as gz:
        gz.write("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8"))
    return {"tasks": len(rows), "admitted": sum(r["admitted"] for r in rows),
            "left_out": [f"{r['task_id']}/{n}" for r in rows for n in r["deliverables_left_out"]]}
