"""The dataset export: one row per judged task, deliverables copied, an oversized file left out and named."""
import gzip
import json

from datasyn import batch


def task(root, name, admitted):
    d = root / name
    run = d / "runs" / "initial"
    (run / "output" / "_recalculated").mkdir(parents=True)
    (run / "output" / "model.xlsx").write_bytes(b"x" * 10)
    (run / "output" / "big.xlsx").write_bytes(b"x" * 3000)
    (run / "output" / "_recalculated" / "model.xlsx").write_bytes(b"y")
    (run / "result.json").write_text(json.dumps({"model": "m", "scaffold": "codex", "turns": 3, "tool_calls": 2,
                                                 "seconds": 60, "finished": True}))
    (run / "trajectory.json").write_text(json.dumps({"messages": [{"role": "user", "content": "do it"}]}))
    (d / "seed.json").write_text(json.dumps({"occupation": {"title": "Credit Analysts"}, "dwa": {"name": "Analyze"},
                                             "execution_pattern": "Quantitative modeling"}))
    (d / "workspace.json").write_text(json.dumps({"case": "a case"}))
    (d / "specification.json").write_text(json.dumps({"prompt": "Build the model.", "reference_files_spec": [],
                                                      "deliverable_files_spec": [], "rubric_json": {"criteria": []}}))
    (d / "admission.json").write_text(json.dumps({
        "run": "initial", "admitted": admitted, "reason": "admitted" if admitted else "a deliverable states something wrong",
        "wrong": [] if admitted else ["f2"],
        "criteria": [{"criterion_id": "s1", "line": "Build the model.", "met": 1.0}, {"criterion_id": "c1", "met": 0.0}]}))


def test_export_writes_every_judged_task_and_leaves_out_oversized_files(tmp_path):
    tasks, out = tmp_path / "tasks", tmp_path / "dataset"
    task(tasks, "a-1", True)
    task(tasks, "b-2", False)
    (tasks / "c-3").mkdir()                                  # not judged: not exported
    r = batch.export(out, tasks, max_file_mb=0.001)
    assert r == {"tasks": 2, "admitted": 1, "left_out": ["a-1/big.xlsx", "b-2/big.xlsx"]}
    rows = [json.loads(line) for line in gzip.open(out / "trajectories.jsonl.gz", "rt")]
    assert [x["task_id"] for x in rows] == ["a-1", "b-2"]
    assert rows[0]["checklist"] == [{"criterion_id": "s1", "line": "Build the model.", "met": True}]
    assert rows[1]["wrong"] == ["f2"] and rows[0]["messages"][0]["content"] == "do it"
    assert sorted(p.name for p in (out / "deliverables" / "a-1").iterdir()) == ["model.xlsx"]
