"""Command line: one command per stage, then the commands that run a whole task or a batch. `datasyn -h` lists them."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from . import HOME, TASKS, agents, llm
from .config import load_config


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="datasyn", description="Build work tasks from real public files and collect "
                                "admitted agent trajectories on them (the stages of GraphForge, finance only).")
    sub = p.add_subparsers(dest="cmd", required=True, metavar="<command>")

    def command(name: str, help: str, func, config: bool = True):
        c = sub.add_parser(name, help=help, description=help)
        if config:
            c.add_argument("--config", type=Path, required=True, help="settings file, e.g. configs/finance.yaml")
        c.set_defaults(func=func)
        return c

    c = command("seed", "stage 1: make seeds (occupation, DWA, work demand, execution pattern, file types) from "
                "skill documents", cmd_seed)
    c.add_argument("--derive", action="store_true",
                   help="first derive situations for the skills that have none (fetches the skill list if needed)")
    c.add_argument("--situations", nargs="*", help="only these situations (situation_id)")
    c.add_argument("--limit", type=int, help="only the first situation of the first N skills (for a preview)")

    c = command("workspace", "stage 2: a search agent finds one real case for a seed and downloads the real files "
                "the work needs", cmd_workspace)
    c.add_argument("seed_id")

    c = command("spec", "stage 3: extract facts from the files into an evidence graph, write the task statement, "
                "work it once (reference attempt), then write the rubric", cmd_spec)
    c.add_argument("task_id")
    c.add_argument("--from-attempt", action="store_true", help="keep the evidence graph and the task statement; redo "
                   "the reference attempt, the statement fix and the rubric (redo stage 4 if the statement changes)")

    c = command("teach", "stage 4: the teacher works the task from the statement and the files alone, leaving a "
                "trajectory and deliverables", cmd_teach)
    c.add_argument("task_id")
    c.add_argument("--run", default="initial", help="name of this run (default: initial; the rerun after a run "
                                                    "that handed in nothing is called rerun)")

    c = command("admit", "stage 5: check the deliverables and have the judges score them; admitted if every line of "
                "the task statement is met and nothing is wrong", cmd_admit)
    c.add_argument("task_id")
    c.add_argument("--run", help="which run to judge (default: rerun if there is one, else initial)")

    c = command("task", "one seed through stages 2 to 5", cmd_task)
    c.add_argument("seed_id")

    c = command("batch", "pick seeds by coverage and run them through stages 2 to 5; tasks an earlier batch left "
                "unfinished are resumed first", cmd_batch)
    c.add_argument("--n", type=int, required=True, help="how many tasks in a batch")
    c.add_argument("--workers", type=int, default=3, help="how many tasks at once (default 3)")
    c.add_argument("--rounds", type=int, default=1, help="run this many batches one after another (default 1)")
    c.add_argument("--dry-run", action="store_true", help="only list the seeds this batch would run")
    c.add_argument("--budget-usd", type=float, help="spending limit for the batch's model calls (not the agents'); "
                                                    "default: the settings' limit times the number of tasks")

    command("summary", "write SUMMARY.md and summary.csv over all tasks: funnel, coverage, quality signals, cost",
            cmd_summary, config=False)
    c = command("show", "write one task's TASK.md, a readable account of everything the stages produced",
                cmd_show, config=False)
    c.add_argument("task_id")
    c = command("export", "write every judged task's trajectory, with the task it worked, to trajectories.jsonl.gz, and "
                "its deliverables to deliverables/<task>/", cmd_export, config=False)
    c.add_argument("--out", type=Path, default=Path("dataset"), help="folder to write (default: dataset)")
    c.add_argument("--max-file-mb", type=float, default=50, help="leave out a deliverable larger than this (default: 50)")
    command("forward", "pass on to the sandbox containers the model endpoints of the settings that listen only on "
            "this machine; keep it running while agents run", cmd_forward)

    a = p.parse_args(argv)
    if getattr(a, "config", None):
        llm.configure(load_config(a.config))
        agents.configure(load_config(a.config))
    try:
        a.func(a)
    finally:
        if llm.spent():
            print(f"model calls in this command: about ${llm.spent():.2f}")


def cmd_seed(a) -> None:
    from . import seed
    cfg = load_config(a.config)
    if a.derive:
        new = seed.derive_situations(cfg)
        print(f"{len(new)} new situations from {len({r['skill_id'] for r in new})} skills; "
              f"{sum(r['in_domain'] for r in new)} in the configured occupations")
    rows = seed.build(cfg, situation_ids=a.situations, limit=a.limit)
    seed.write(rows)
    for r in rows if len(rows) <= 20 else []:
        print(f"{r['seed_id']}: {r['status']}\n   {r['occupation']['title']} | {r['dwa']['name']} | "
              f"{r['execution_pattern']}\n   {r['work_demand']}\n   needs: {', '.join(r['needed_inputs'])}")
    print(f"{sum(r['status'] == 'ok' for r in rows)} of {len(rows)} usable, written to {seed.SEEDS}")


def _seed(seed_id: str) -> dict:
    from . import seed
    found = [r for r in seed.load(seed.SEEDS) if r["seed_id"] == seed_id and r["status"] == "ok"]
    if not found:
        raise SystemExit(f"no usable seed {seed_id} in seeds.jsonl (run `datasyn seed` first)")
    return found[0]


def cmd_workspace(a) -> None:
    from . import workspace
    cfg = load_config(a.config)
    seed = _seed(a.seed_id)
    task_dir = TASKS / a.seed_id
    task_dir.mkdir(parents=True, exist_ok=True)
    (task_dir / "seed.json").write_text(json.dumps(seed, indent=1, ensure_ascii=False))
    m = workspace.build(seed, task_dir, cfg)
    print(m["status"])
    if m.get("case"):
        print(f"case: {m['case']}\ncost: ${m['search']['cost_usd']} at list prices")
    for f in m["files"]:
        print(f"  {f['workspace_path']}  {f['bytes'] / 1e6:.1f} MB  {f.get('what') or ''}")
    for f in m.get("left_out", []):
        print(f"  left out: {f['file']} ({f['why']})")


def cmd_spec(a) -> None:
    from . import specification
    report = specification.build(TASKS / a.task_id, load_config(a.config), from_attempt=a.from_attempt)
    problems = report.pop("problems")
    print(json.dumps(report, ensure_ascii=False))
    for line in problems:
        print("  !", line)


def cmd_teach(a) -> None:
    from . import teacher
    r = teacher.run(TASKS / a.task_id, a.run, load_config(a.config))
    print(f"{a.task_id} [{a.run}] ({r['scaffold']}): {'finished' if r['finished'] else 'did not finish'}, "
          f"{r['turns']} steps, {r['tool_calls']} tool calls ({r['tool_errors']} failed), {r['seconds']} s, "
          f"${r['cost_usd']}  {r['error'] or ''}")
    print(f"deliverables: {r['deliverables']}")


def _retained_run(task_dir: Path) -> str:
    """The run that is judged: "rerun" if the first run handed in nothing readable, else "initial"."""
    return "rerun" if (task_dir / "runs" / "rerun" / "result.json").exists() else "initial"


def cmd_admit(a) -> None:
    from . import admission
    task_dir = TASKS / a.task_id
    run = a.run or _retained_run(task_dir)
    r = admission.admit(task_dir, run, load_config(a.config))
    for c in r["deterministic_checks"] + r["trajectory_checks"]:
        print(f"  {'ok  ' if c['ok'] else 'FAIL'}  {c['check']}  {c['detail']}")
    print(f"{a.task_id} [{run}]: checklist met {r['coverage']}, {'admitted' if r['admitted'] else 'not admitted'} "
          f"({r['reason']})")
    if "criteria" in r:
        print(f"wrong: {r['wrong'] or 'none'}; expected numbers the program found: "
              f"{r['number_search']['found']}/{r['number_search']['of']}; met by the judge though the program "
              f"did not find the number: {r['judge_and_program_disagree']}")


def cmd_task(a) -> None:
    from . import batch
    batch.run_task(_seed(a.seed_id), load_config(a.config))


def cmd_batch(a) -> None:
    from . import batch
    cfg = load_config(a.config)
    # the tasks of a batch share one process: the spending limit, set for one command, is scaled by their number
    llm.configure(cfg, budget_usd=a.budget_usd or cfg["llm"]["budget_usd"] * max(1, a.n) * max(1, a.rounds))
    for k in range(1, (1 if a.dry_run else a.rounds) + 1):
        if a.rounds > 1:
            print(f"--- batch {k} of {a.rounds}", flush=True)
        rows = batch.run_batch(cfg, a.n, a.workers, dry_run=a.dry_run)
        if not a.dry_run:
            print(f"{len(rows)} tasks: {dict(Counter(r['state'] for r in rows))}. Summary: {HOME / 'SUMMARY.md'}",
                  flush=True)


def cmd_summary(a) -> None:
    from . import batch
    print(batch.summarize().read_text())


def cmd_show(a) -> None:
    from . import report
    print(report.write(TASKS / a.task_id))


def cmd_export(a) -> None:
    from . import batch
    r = batch.export(a.out, max_file_mb=a.max_file_mb)
    print(f"{r['tasks']} tasks ({r['admitted']} admitted) written to {a.out}"
          + (f"; left out for size: {', '.join(r['left_out'])}" if r["left_out"] else ""))


def cmd_forward(a) -> None:
    from . import agents
    agents.forward(load_config(a.config))


if __name__ == "__main__":
    main()
