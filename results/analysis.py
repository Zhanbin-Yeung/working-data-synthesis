"""Recompute the measured results from the tables in this folder (standard library only).

    python results/analysis.py

tasks.csv           one row per judged task (41)
judgments.csv       one row per criterion that both judges scored (2,592): each judge's verdict and the merged one
audit.csv           the blind audit: one row per audited task (33 admitted, 5 rejected controls)
audit_findings.csv  every error and unmet requirement the audit found
seeds.csv           every seed of stage 1: occupation, execution pattern, and whether batches choose from it
"""
import csv
import math
import random
import statistics
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).parent


def read(name: str) -> list[dict]:
    with open(HERE / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def yes(v: str) -> bool:
    return v == "True"


def kappa(pairs: list[tuple[bool, bool]]) -> tuple[float, float]:
    """Raw agreement and Cohen's kappa of two raters' yes/no verdicts."""
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    pa, pb = sum(a for a, _ in pairs) / n, sum(b for _, b in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return po, (po - pe) / (1 - pe)


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval of a proportion."""
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centre - half, centre + half


tasks, judgments, audit = read("tasks.csv"), read("judgments.csv"), read("audit.csv")
admitted = [t for t in tasks if yes(t["admitted"])]

print("== Output")
print(f"judged {len(tasks)}, admitted {len(admitted)} ({len(admitted) / len(tasks):.0%}); "
      f"statement fixed after the reference attempt: {sum(yes(t['statement_fixed_after_attempt']) for t in tasks)}")
print(f"occupations {len({t['occupation'] for t in admitted})}, execution patterns "
      f"{len({t['execution_pattern'] for t in admitted})} among the admitted")
kept = [t for t in tasks if t["facts_extracted"]]
ext, kpt = sum(int(t["facts_extracted"]) for t in kept), sum(int(t["facts_kept"]) for t in kept)
print(f"facts extracted {ext}, kept after the program's check {kpt} ({kpt / ext:.1%}) over {len(kept)} tasks with records")
tok = [int(t["teacher_tokens"]) for t in admitted]
calls = [int(t["teacher_tool_calls"]) for t in admitted]
print(f"admitted trajectories: tokens median {statistics.median(tok):,.0f}, mean {statistics.mean(tok):,.0f}, "
      f"max {max(tok):,}, total {sum(tok):,}; tool calls mean {statistics.mean(calls):.0f} ({min(calls)}-{max(calls)})")
cost = [float(t["known_cost_usd"]) for t in tasks]
print(f"known cost per task (teacher not included): median ${statistics.median(cost):.2f}, "
      f"range ${min(cost):.2f}-{max(cost):.2f}")

print("\n== Agreement of the two judges on 'met' (every criterion both scored)")
groups = defaultdict(list)
for r in judgments:
    pair = (yes(r["a_met"]), yes(r["b_met"]))
    groups["all"].append(pair)
    groups[f"{r['judge_a']} + {r['judge_b']}"].append(pair)
    groups[f"kind {r['kind']}"].append(pair)
for name, pairs in groups.items():
    po, k = kappa(pairs)
    print(f"{name:40s} n={len(pairs):5d}  agreement {po:.1%}  kappa {k:.2f}")

print("\n== How often each judge flagged a criterion as wrong (by judge pair)")
flags = defaultdict(lambda: [0, set(), set()])          # criteria flagged, tasks flagged in, tasks judged
for r in judgments:
    pair = f"{r['judge_a']} + {r['judge_b']}"
    for side in ("a", "b"):
        f = flags[(pair, r[f"judge_{side}"])]
        f[2].add(r["task"])
        if r[f"{side}_wrong"]:
            f[0] += 1
            f[1].add(r["task"])
for (pair, judge), (n, flagged, judged) in sorted(flags.items()):
    print(f"{pair:40s} {judge:20s} flagged {n:3d} criteria in {len(flagged):2d} of {len(judged)} tasks")

print("\n== Blind audit")
adm = [a for a in audit if a["group"] == "admitted"]
good = [a for a in adm if a["material_errors"] == "0" and a["requirements_not_met"] == "0"]
clean = [a for a in adm if a["verdict"] == "clean"]
lo, hi = wilson(len(good), len(adm))
print(f"admitted audited {len(adm)}: no material error and every requirement met {len(good)} "
      f"({len(good) / len(adm):.1%}, 95% CI {lo:.1%}-{hi:.1%}); with no error at all {len(clean)} ({len(clean) / len(adm):.1%})")
for pair, rows in sorted(Counter(a["judges"] for a in adm).items()):
    k = sum(1 for a in good if a["judges"] == pair)
    print(f"  judged by {pair}: {k}/{rows}")
print(f"claims checked in the admitted deliverables: {sum(int(a['claims_checked']) for a in adm):,}")
ctl = [a for a in audit if a["group"] == "control"]
print(f"controls (rejected for a known error, audited blind): the known error found in "
      f"{sum(a['known_error_found'] == 'yes' for a in ctl)} of {len(ctl)}")

print("\n== If a checklist line counted as met only when both judges found it met")
lines = defaultdict(list)
for r in judgments:
    if r["kind"] == "s":
        lines[r["task"]].append(yes(r["a_met"]) and yes(r["b_met"]))
verdict = {a["task"]: a for a in adm}
kept = [t for t in admitted if all(lines.get(t["task"], [True]))]
dropped = [t for t in admitted if t not in kept]
good_kept = sum(1 for t in kept if verdict[t["task"]] in good)
print(f"kept {len(kept)} of {len(admitted)}; no material error and every requirement met among them: {good_kept} "
      f"({good_kept / len(kept):.0%}); of the {len(dropped)} dropped, "
      f"{sum(1 for t in dropped if verdict[t['task']] in good)} had no material error")
split = Counter()
names = {t["task"] for t in admitted}
for r in judgments:
    if r["kind"] == "s" and r["task"] in names and yes(r["a_met"]) != yes(r["b_met"]):
        split[r["judge_a"] if not yes(r["a_met"]) else r["judge_b"]] += 1
print(f"checklist lines of the admitted on which the judges split: {sum(split.values())}; found not met by "
      + ", ".join(f"{j} {n}" for j, n in split.most_common()))

print("\n== Coverage: the 33 admitted against 33 seeds drawn at random from the pool batches choose from (1,000 draws)")
seeds = [s for s in read("seeds.csv") if yes(s["in_batch_pool"])]


def spread(values: list[str]) -> tuple[int, float, float]:
    """Kinds, the largest kind's share, and evenness (entropy over the log of the number of kinds)."""
    c = Counter(values)
    n = len(values)
    h = -sum(v / n * math.log(v / n) for v in c.values())
    return len(c), max(c.values()) / n, h / math.log(len(c))


random.seed(0)
for field in ("occupation", "execution_pattern"):
    draws = [spread([s[field] for s in random.sample(seeds, len(admitted))]) for _ in range(1000)]
    ours = spread([t[field] for t in admitted])
    mean = [sum(d[i] for d in draws) / len(draws) for i in range(3)]
    print(f"{field:18s} kinds {ours[0]} vs {mean[0]:.1f}; largest share {ours[1]:.0%} vs {mean[1]:.0%}; "
          f"evenness {ours[2]:.2f} vs {mean[2]:.2f}")
