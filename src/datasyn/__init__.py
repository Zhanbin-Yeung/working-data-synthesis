"""Finance work tasks built from real public files, and the trajectories of an agent working them that pass
admission. The stages follow GraphForge's data construction (arXiv 2609.38923, section 3); the statement fix, the
revision step and admission differ from the paper (docs/design.md, section 1).

One module per stage, in pipeline order; the names are the paper's:

    seed.py            3.1  O*NET-grounded task-form seeds
    workspace.py       3.2  real-file workspace construction
    specification.py   3.3  evidence graph and task specification (task statement, deliverable requirements, rubric)
    reference.py            reference attempt and statement fix, between the task statement and the rubric
    teacher.py         3.4  the teacher works the task
    admission.py       3.5  artifact-level admission (deterministic checks, agent judges, decision)

and around them:

    agents.py          running an agent (Codex, Claude Code or Gemini CLI) in the sandbox; five roles use it
    batch.py           one seed through stages 2-5, a batch of seeds chosen by coverage, and the summary
    report.py          one readable TASK.md per task, for people; the pipeline does not read it
    llm.py             a model call that returns JSON of a given schema, cached on disk
    config.py          paths, the settings file, keys from .env
    cli.py             the commands

Everything a stage produces is written into the task folder, so each stage can be rerun on its own:

    data/graphforge/skills.jsonl, situations.jsonl, seeds.jsonl     stage 1
    data/graphforge/SUMMARY.md, summary.csv     the funnel, coverage, quality signals and cost over all tasks
    data/graphforge/tasks/<task_id>/
        seed.json                 stage 1
        workspace/                stage 2: the real files, exactly what the working agent gets
        workspace.json            stage 2: the case, where each file came from, what was left out or not found
        search/                   stage 2: the search agent's run (its trajectory and downloads)
        evidence/                 stage 3: the evidence agent's run
        evidence_graph.json       stage 3
        reference/                stage 3: the reference attempt (output/, attempt.json) and the statement fix (fix.json)
        specification.json        stage 3: task statement, deliverable requirements, outline and rubric
        runs/<name>/              stage 4: trajectory.json, result.json, output/ (the deliverables); "initial", and
                                  "rerun" if the first run handed in no readable deliverable
        judge_agent/<run>/<model>/    stage 5: each judge's run
        admission.json            stage 5
        TASK.md                   all of the above as one readable document

Differences from the paper, all deliberate: the search agent downloads from official sites only, there are no
confuser files, expected numbers in the rubric are computed by code, and the task is worked once (the reference
attempt) before its rubric is written, in place of the paper's revision after the teacher's run: nothing about the
task or its rubric changes once the teacher has run. Admission is not the paper's weighted score either (see
admission.py). The model that works the task is of another family than the ones that write it and judge it.
The reasons are in docs/design.md.
"""
from pathlib import Path

from .config import DATA

HOME = DATA / "graphforge"
TASKS = HOME / "tasks"
PROMPTS = Path(__file__).parent / "prompts"


def prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text()
