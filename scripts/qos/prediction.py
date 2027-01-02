# SPDX-License-Identifier: MIT
"""Task 2G. Materialize the pre-RTL prediction and verify it without editing it."""
from collections import defaultdict
import json
from statistics import mean
from tempfile import TemporaryDirectory

from task2_inputs import frozen
from check_regression import read, REF, phase
from check_sweep import verify, PRIMARY
from grid import GRID, ROOT, check, points
from parse import write
from sweep import sweep

DOC = ROOT/"docs/qos/prediction.md"
MODEL = REF/"model"


def maximum(rows, name):
    return max((int(r[name]) for r in rows if r[name] != "NA"), default="NA")


def reduce_group(rows):
    r = rows[0]
    check(len(rows) == len({x["offset"] for x in rows}) == 4, r["point"])
    h, w, lat = (int(r[x]) for x in ("H", "w", "LAT_MAX"))
    bc = max(b for b in (1, 2, 4, 8, 16) if h+b*(1+w) <= lat)
    bound = 2*h+(bc+1)*(1+w)-1
    for x in rows:
        c, rd, wr, ni, no = (int(x[k]) for k in ("cycles", "r_beats", "w_beats",
                                                 "task_in", "task_out"))
        check(min(rd, wr) > 0 and abs(rd-wr) <= 16 and wr*4 == int(x["w_bytes"])
              and abs(float(x["thr"])-(rd+wr)/c) <= 5.01e-11, "payload")
        check(min(ni, no) >= 0 and ni+no == 16000, "task population")
        for count, key in ((ni, "task_max_in"), (no, "task_max_out")):
            check((x[key] == "NA") if not count else
                  h+1+w <= int(x[key]) <= int(x["max_wait"])+h+1+w, key)
    inside = maximum(rows, "task_max_in")
    misses = maximum(rows, "misses")
    valid = inside == "NA" or inside <= bound
    config = r["config"]
    if config == "v3" or (config.startswith(("v2-", "v2q-")) and int(config.split("-")[1]) <= bc):
        check(valid, f"latency violation {r['point']} {config}")
    eligible = valid and misses == 0 and r["fit"] == "FIT"
    return dict(point=r["point"], config=config, lead=r["lead"], B_c=bc, bound=bound,
                mean_thr=f'{mean(float(x["thr"]) for x in rows):.10f}',
                task_max_in=inside, task_max_out=maximum(rows, "task_max_out"),
                misses=misses, ram_p99=maximum(rows, "ram_p99"), fit=r["fit"],
                eligible=int(eligible))


def compare(group):
    v = next(x for x in group if x["config"] == "v3")
    fixed = [x for x in group if x["config"].startswith("v2-") and x["eligible"]]
    best = min(fixed, key=lambda x: (-float(x["mean_thr"]), x["ram_p99"],
                                    int(x["config"].split("-")[1])), default=None)
    status = ("INFEASIBLE_CPU" if v["fit"] != "FIT" else
              "V3_INELIGIBLE" if not v["eligible"] else
              "NO_ELIGIBLE_FIXED" if not best else "COMPARABLE")
    return dict(point=v["point"], status=status, v3_thr=v["mean_thr"],
                best_fixed=best["config"] if best else "NA",
                fixed_thr=best["mean_thr"] if best else "NA",
                gain_pct=f'{100*(float(v["mean_thr"])/float(best["mean_thr"])-1):.4f}'
                if status == "COMPARABLE" else "NA")


def document(groups, scores):
    lines = [
        "# Task 2 | Original pre-RTL prediction", "",
        "Freeze this version before controller RTL. Keep later revisions in prediction-v2.md.",
        "These are model estimates. RTL counter, watchdog and area checks remain open.", "",
        "Each row covers four offsets. Throughput is the mean of (R + W) payload beats per MARK cycle.",
        "Task maxima use first VALID to response for the 64 table reads and 16 result writes per job.",
        "Classify by first VALID. NA means there was no access in that population.",
        "Miss count and RAM P99 are worst across offsets. Each run has 200 jobs.",
        "Eligible requires a fitting deadline, zero misses and in-window task latency within",
        "T(Bc) - 1 + T(1). V2* ranks eligible V2 sizes by rate, then RAM P99, then size.",
        "Only comparable points get a gain. Each heading links to the four-offset records.", "",
        "V2s latches Bc or 16 per original burst using calibrated store delays.",
        "The model omits additional timer-handler traffic. The wait1 and loop slices",
        "use approximate preemption and polling. See [model limits](special.md).",
        "The post hoc LAT_MAX 3–5 experiments are excluded.", ""]
    for point, rows in groups.items():
        v = scores[point]
        lines += [f"## [{point}](../../results/qos/model/{point}.csv)", "",
                  f"Bc = {rows[0]['B_c']}, bound = {rows[0]['bound']} cycles. "
                  f"Status `{v['status']}`. Best fixed `{v['best_fixed']}`. Gain (%) {v['gain_pct']}.", "",
                  "| Policy | Lead | Mean thr | In max | Out max | Misses | RAM P99 | Eligible |",
                  "|---|---:|---:|---:|---:|---:|---:|---:|"]
        for x in rows:
            fields = ("config", "lead", "mean_thr", "task_max_in", "task_max_out",
                      "misses", "ram_p99", "eligible")
            lines.append("| " + " | ".join(str(x[k]) if x[k] != "" else "–" for k in fields) + " |")
        lines.append("")
    return "\n".join(lines)


def produce(rows, dest):
    # The sweep returns typed fields. Audit and verification use CSV strings.
    rows = [{k: "" if v is None else str(v) for k, v in r.items()} for r in rows]
    groups = verify(rows)
    results, by_point = defaultdict(list), defaultdict(list)
    for (point, _, _), cases in groups.items():
        results[point].append(reduce_group(cases))
        by_point[point].extend(cases)
    scores = {p: compare(g) for p, g in results.items()}
    for name, cases in by_point.items():
        write(dest/(name+".csv"), cases)
    write(dest/"prediction-summary.csv", [r for group in results.values() for r in group])
    write(dest/"prediction-comparison.csv", list(scores.values()))
    (dest/"prediction.md").write_text(document(results, scores), encoding="utf8")
    print("PASS 1932 predictions, 483 groups, 43 points")
    print(scores[PRIMARY])


def run(jobs, audit=False):
    phase(frozen())
    grid = json.loads(GRID.read_text())
    for r in read(frozen()/"cpu-profile.csv"):
        check(bool(r["job"]) == (26 <= (int(r["index"])+9) % 109 < 106), "task layout")
    if audit:
        rows = [x for name, _ in points(grid) for x in read(MODEL/(name+".csv"))]
    else:
        check(jobs > 0, "jobs must be positive")
        rows = sweep(jobs)
    with TemporaryDirectory() as tmp:
        from pathlib import Path
        folder = Path(tmp)
        produce(rows, folder)
        for src in folder.iterdir():
            target = DOC if src.name == DOC.name else MODEL/src.name
            check((not target.exists() and not audit and not DOC.exists()) or
                  (target.is_file() and target.read_bytes() == src.read_bytes()),
                  f"missing or changed prediction {target.name}")
        if not audit and not DOC.exists():
            for src in folder.glob("*.csv"):
                (MODEL/src.name).write_bytes(src.read_bytes())
            DOC.write_bytes((folder/DOC.name).read_bytes())
    print("PASS prediction.md and per-point tables")
