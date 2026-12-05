"""One task's TASK.md: everything the stages produced, as a document for people. The pipeline does not read it.

The sections follow the five stages: seed, workspace files, evidence graph, the task statement (with the reference
attempt and the statement fix), deliverable requirements, the checklist that decides admission and the rubric that
is only recorded, the teacher's trajectory, admission. The document
is written in Chinese, like the README and the summary.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .admission import FIXED_CRITERIA


def _met(met: float) -> str:
    return "满足" if met >= 1 else "不满足"


def write(task_dir: Path) -> Path:
    def load(name: str):
        path = task_dir / name
        return json.loads(path.read_text()) if path.exists() else None

    seed, manifest, graph = load("seed.json"), load("workspace.json"), load("evidence_graph.json")
    spec, admission = load("specification.json"), load("admission.json")
    out = [f"# {task_dir.name}", ""]

    if seed:
        out += ["## 1. seed（第 1 阶段）", "",
                f"- occupation（职业）：{seed['occupation']['title']}（{seed['occupation']['soc_code']}）",
                f"- DWA（细分工作活动）：{seed['dwa']['name']}",
                f"- work demand（工作需求）：{seed['work_demand']}",
                f"- execution pattern（执行方式）：{seed['execution_pattern']}",
                f"- input file family（文件类型）：{', '.join(seed['input_file_family'])}",
                f"- 依据：{seed['evidence']['source']}"]
        out += [f"  - “{p}”" for p in seed["evidence"]["passages"]] + [""]

    if manifest and manifest.get("files"):
        out += ["## 2. 工作区文件（第 2 阶段）", "", f"案例：{manifest.get('case', '')}", ""]
        out += [f"第 2 阶段判断只能做收窄的版本：{manifest['scope']}", ""] if manifest.get("scope") else []
        roles = {f["workspace_path"]: f for f in (spec or {}).get("reference_files_spec", [])}
        for f in manifest["files"]:
            r = roles.get(f["workspace_path"], {})
            out.append(f"- **[{r.get('workspace_role', '?')}]** `{f['workspace_path']}`（{f['bytes'] / 1e6:.1f} MB）"
                       f"{r.get('note', '')}\n  - 来源：{f['url']}")
        out.append("")

    if graph:
        cross = sum(e["cross_file"] for e in graph["edges"])
        out += ["## 3. evidence graph（第 3 阶段）", "",
                f"{len(graph['nodes'])} 个节点，{len(graph['edges'])} 条边（其中 {cross} 条跨文件）。前 5 个节点：", ""]
        def source(n: dict) -> str:
            return ("原文：“" + " ".join(n["quote"].split()) + "”" if n["quote"] else
                    "由代码算出：`" + " ".join(n.get("code", "").split())[:300] + "`")
        out += [f"- **{n['id']}** `{n['file']}`：{n['fact']}\n  - {source(n)}"
                for n in graph["nodes"][:5]] + [""]

    if spec:
        out += ["## 4. 题目（给 agent 看的原文）", "", spec["prompt"], ""]
        attempt, fix = load("reference/attempt.json"), load("reference/fix.json")
        if attempt:
            note = task_dir / "reference" / "output" / "handover_note.md"
            out += ["### 试做和改题面（第 3 阶段）", "",
                    f"试做模型 `{attempt['model']}`，{'做完' if attempt['finished'] else '没做完：' + str(attempt['error'])[:150]}；"
                    f"留下的文件：{', '.join(attempt['files']) or '无'}；“做不了的地方”清单 {attempt['blocked_entries']} 条。"]
            if fix:
                out.append(f"题面{'改了' if fix['changed'] else '没改'}（{fix['words_before']} → {fix['words_after']} 词）。")
                for e in fix["log"]:
                    if e.get("acted"):
                        out.append(f"- 改：“{e['before']}” → “{e['after']}”（{e['reason']}）")
                    elif "entry" in e:
                        out.append(f"- 第 {e['entry']} 条没改（{e['by']}）：{e['reason']}")
                    else:
                        out.append(f"- {e['problem']}")
            text = re.sub(r"^#{1,3} ", "#### ", note.read_text().strip(), flags=re.M) if note.exists() else "（没留下）"
            out += ["", "交接说明：", "", text, ""]          # its headings sit below this document's
        out += ["## 5. 交付要求", ""]
        out += ["- " + json.dumps(d, ensure_ascii=False) for d in spec["deliverable_files_spec"]]
        scores = {r["criterion_id"]: r for r in (admission or {}).get("criteria", [])}
        out += ["", "## 6. 题面清单和细节标准", ""]
        checklist = [r for cid, r in scores.items() if cid.startswith("s")]
        if checklist:
            out += ["### 题面清单（决定收不收：题面切成的每一行都要做到）", ""]
            for r in checklist:
                out.append(f"- **{r['criterion_id']}** “{' '.join(r.get('line', '').split())}” → {_met(r['met'])}"
                           f"{'，写错' if r.get('wrong') else ''}\n  - judge 的理由：{r['reason']}")
            out.append("")
        out += ["### 细节标准（rubric，只记录，不决定收不收）", ""]
        if "reference_attempt_used" in spec:
            out += [f"写细节标准时{'参考了试做' if spec['reference_attempt_used'] else '没有参考试做（试做没做完或没留交接说明）'}。", ""]
        outline = {o["id"]: o for o in spec.get("outline", [])}
        for c in spec["rubric_json"]["criteria"]:
            s = scores.get(c["criterion_id"])
            mark = "" if not s else f" → {_met(s['met'])}{'，写错' if s.get('wrong') else ''}"
            out.append(f"- **{c['criterion_id']}** {c['description']}{mark}")
            if c.get("expected_value") is not None:
                found = "" if not s else f"；程序在交付物里{'找到' if s.get('program_search') else '没找到'}这个数"
                out.append(f"  - 程序算出的期望数字：{c['formula']} = {c['expected_value']:,.6g} {c['unit']}{found}")
            if c.get("asked_by"):
                out.append(f"  - 题面出处：“{' '.join(c['asked_by'].split())}”")
            entry = outline.get(c.get("outline_item"), {})
            reason = (entry.get("required_because") or "").strip()
            if reason and reason.lower().rstrip(".") != "asked directly":      # shown only where the statement is silent
                out.append(f"  - 为何必需（题面没有明说）：{reason}")
            out.append(f"  - 依据节点：{', '.join(c['evidence_anchors'])}")
            if s:
                out.append(f"  - judge 的理由：{s['reason']}")
                if s.get("quote"):
                    out.append(f"  - judge 摘的交付物原文：“{' '.join(s['quote'].split())}”")
        if spec.get("criteria_dropped"):
            out += ["", "程序去掉的标准（不打分）："]
            out += [f"- **{d['criterion_id']}** {' '.join(d['description'].split())}\n  - 原因：{d['reason']}"
                    for d in spec["criteria_dropped"]]
        out.append("")

    runs = sorted(p.parent.name for p in (task_dir / "runs").glob("*/result.json")) if (task_dir / "runs").exists() else []
    for name in runs:
        r = json.loads((task_dir / "runs" / name / "result.json").read_text())
        messages = json.loads((task_dir / "runs" / name / "trajectory.json").read_text())["messages"]
        out += [f"## 7. 做题轨迹：{name}（第 4 阶段）", "",
                f"{'做完' if r['finished'] else '没做完'}，{r['turns']} 轮，{r['tool_calls']} 次工具调用（失败 "
                f"{r['tool_errors']} 次），{r['seconds']} 秒，花费 ${r['cost_usd']}。交付物：{', '.join(r['deliverables']) or '无'}",
                "", "每步只留开头：", ""]
        step = 0
        for m in messages:
            for call in m.get("tool_calls", []) if m["role"] == "assistant" else []:
                step += 1
                args = " ".join(call["function"]["arguments"].split())
                out.append(f"{step}. `{call['function']['name']}` {args[:200]}{'…' if len(args) > 200 else ''}")
        out += ["", "agent 最后的总结：", "", r["summary"] or "（无）", ""]

    if admission:
        rows = {r["criterion_id"]: r for r in admission.get("criteria", [])}
        out += ["## 8. 准入结果（第 5 阶段）", "",
                f"**{'收' if admission['admitted'] else '不收'}**（{admission['reason']}；打分用的是 `{admission['run']}` 这次运行）", "",
                f"- 题面清单做到 {admission['coverage']}（须全部做到），没做到的：" + ("；".join(
                    i + (f"（题面原句：“{rows[i]['line']}”）" if rows.get(i, {}).get("line") else "")
                    for i in admission.get("checklist_unmet", [])) or "无") + "；"
                f"细节标准满足 {admission.get('detail_coverage')}（只记录）",
                f"- 写错并否决（交付物原文已核对，出处是工作区文件或交付物本身）：{', '.join(admission.get('wrong', [])) or '无'}",
                f"- 判为写错、但原文没找到或出处不是文件（不否决，留给人看）："
                f"{', '.join(admission.get('wrong_not_shown', [])) or '无'}",
                "- 每题都有的两条固定标准："]
        for f in FIXED_CRITERIA:
            r = rows.get(f["criterion_id"], {})
            out.append(f"  - **{f['criterion_id']}** {f['description']} → {_met(r['met']) if 'met' in r else '—'}{'，写错' if r.get('wrong') else ''}"
                       + (f"；原文“{' '.join(r['quote'].split())[:200]}”" if r.get("quote") else "")
                       + (f"；judge 的理由：{r['reason']}" if r.get("reason") else ""))
        out.append("")
        if admission.get("judge"):
            j = admission["judge"]
            out.append(f"- judge：{j['model']}，输入 {j['input_tokens']} token，输出 {j['output_tokens']} token，"
                       f"花费 ${j['cost_usd']}")
        out += ["", "程序检查："]
        out += [f"- {'通过' if c['ok'] else '未过'}：{c['check']} {c['detail']}"
                for c in admission["deterministic_checks"] + admission["trajectory_checks"]]
        out.append("")

    path = task_dir / "TASK.md"
    path.write_text("\n".join(out))
    return path
