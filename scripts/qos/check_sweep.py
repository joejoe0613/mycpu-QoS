# SPDX-License-Identifier: MIT
"""Check the Task 2F matrix and reduce by policy over all four launch phases."""
import argparse
import json
from collections import defaultdict
from statistics import mean

from task2_inputs import frozen
from check_regression import REF, read
from grid import GRID, ROOT, check, validate
from parse import N, write

PRIMARY = "h2-win2048-lat6"


def verify(rows, primary=False):
    grid = json.loads(GRID.read_text())
    settings = json.loads((frozen()/"calibration.json").read_text())["points"]
    expected = [r for r in validate(grid) if not primary or r["point"] == PRIMARY]
    reference = {(r["point"], r["policy"], r["offset"]): r
                 for r in read(REF/"model/replay-extended/replay.csv")}
    check(len(rows) == len(expected), "wrong run count")
    groups = defaultdict(list)
    matched = 0
    for r, exp in zip(rows, expected):
        point, policy = r["point"], r["config"]
        label = (point, policy, r["lead_delta"], r["offset"])
        check(all(r[k] == ("" if v is None else str(v)) for k, v in exp.items()),
              f"plan mismatch at {label}")
        c = settings[point]
        offset = exp["offset_slot"]
        off = c["offsets"][-1] if offset == "v1_boundary" else offset
        check(int(r["offset"]) == off, f"offset {label}")
        lead = c["A"]+exp["lead_delta"] if policy == "v2s" else ""
        check(r["lead"] == str(lead), f"lead {label}")
        d = 3*c["idle_job_cycles"]//2
        check(int(r["deadline"]) == d and
              r["fit"] == ("FIT" if d <= exp["WIN_LEN"] else "INFEASIBLE_CPU"), label)
        completed, misses = int(r["completed"]), int(r["misses"])
        check(0 < completed <= N and N-completed <= misses <= N, f"jobs {label}")
        check(0 < int(r["job_p99"]) <= int(r["job_max"]) and
              (misses > N-completed) == (int(r["job_max"]) > d), f"deadline {label}")
        rate = int(r["w_bytes"])/int(r["cycles"])
        check(0 < rate <= 4 and int(r["w_bytes"]) % 4 == 0 and
              abs(rate-float(r["write_B_per_cycle"])) < 5.1e-9, f"write rate {label}")
        bins = {b: int(r[f"b{b}"]) for b in grid["sizes"]}
        check(min(bins.values()) >= 0 and sum(bins.values()) == int(r["fragments"]) > 0,
              f"fragment totals {label}")
        if policy.startswith(("v2-", "v2q-")):
            check(bins[int(policy.split("-")[1])] == int(r["fragments"]), label)
        if policy == "v2s":
            bc = max(b for b in bins if exp["H"]+b*(1+exp["w"]) <= exp["LAT_MAX"])
            check(all(not n or b in (bc, 16) for b, n in bins.items()), label)
        if policy in ("v0","v1"):
            check(bins[16] == int(r["fragments"]), label)
            ref = reference[point, policy, r["offset"]]
            for name in ("first_ar_minus_E", "cpu_wait", "max_wait", "job_p99",
                         "misses", "write_B_per_cycle"):
                k = name if name == "first_ar_minus_E" else "model_"+name
                check(r[name] == ref[k], f"{label}: {name} {r[name]} vs 2E {ref[k]}")
            matched += 1
        groups[label[:3]].append(r)
    check(matched == (8 if primary else 344), "missing controls")
    print(f"PASS {len(rows)} scheduled rows, {matched} V0/V1 matches against 2E")
    return groups


def summarize(groups):
    records = []
    for (point, config, delta), cases in groups.items():
        check(len(cases) == len({r["offset"] for r in cases}) == 4, point)
        r = cases[0]
        worst = max(int(x["misses"]) for x in cases)
        eligible = r["fit"] == "FIT" and worst == 0
        records.append(dict(point=point, config=config, lead_delta=delta,
                            lead=r["lead"], deadline=r["deadline"], fit=r["fit"],
                            eligible=int(eligible), worst_misses=worst,
                            worst_job_p99=max(int(x["job_p99"]) for x in cases),
                            worst_job_max=max(int(x["job_max"]) for x in cases),
                            worst_in_latency=max(int(x["max_in_latency"]) for x in cases),
                            mean_write_B_per_cycle=f'{mean(float(x["write_B_per_cycle"]) for x in cases):.8f}'))
    return records


def report(summary):
    points = defaultdict(list)
    for r in summary:
        points[r["point"]].append(r)
    records = []
    for point, group in points.items():
        by_name = {r["config"]: r for r in group if r["config"] != "v2s"}
        # Compare against fixed strategies with the same strict quota rule.
        fixed = "v2q-" if "v2q-1" in by_name else "v2-"
        feasible = [r for r in group if r["config"].startswith(fixed) and r["eligible"]]
        best = max(feasible, key=lambda x: float(x["mean_write_B_per_cycle"]), default=None)
        v3 = by_name["v3"]
        gain = ""
        if best and v3["eligible"]:
            gain = f'{100*(float(v3["mean_write_B_per_cycle"])/float(best["mean_write_B_per_cycle"])-1):.4f}'
        records.append(dict(point=point, fit=v3["fit"], v1_misses=by_name["v1"]["worst_misses"],
                            v3_misses=v3["worst_misses"], v3_eligible=v3["eligible"],
                            v3_write=v3["mean_write_B_per_cycle"],
                            best_fixed=best["config"] if best else "",
                            fixed_write=best["mean_write_B_per_cycle"] if best else "",
                            v3_gain_pct=gain))
    return records


def check_folder(folder, primary=False):
    groups = verify(list(read(folder/"runs.csv")), primary)
    summary = summarize(groups)
    table = report(summary)
    write(folder/"summary.csv", summary)
    write(folder/"comparison.csv", table)
    print(f"PASS {len(groups)} four-offset groups, {len(table)} points")
    print(f'V3 eligible {sum(r["v3_eligible"] for r in table)}/{len(table)}')
    print(next(r for r in table if r["point"] == PRIMARY))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--primary", action="store_true")
    args = parser.parse_args()
    check_folder(ROOT/"build/qos/sweep"/("primary" if args.primary else "all"), args.primary)
