# SPDX-License-Identifier: MIT
"""Task 3 evidence checks. Run at the repository root."""
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from grid import GRID, ROOT, check, points, validate
from parse import N, write

REF = ROOT / "results/qos"
OUT = ROOT / "build/qos/regression"
FIELDS = ["cycles", "instret", "hpm_cycles", "hpm_instret"] + [f"hpm{i}" for i in range(1, 9)]


def read(path):
    with path.open(newline="") as f:
        reader = csv.DictReader(f)
        check(len(set(reader.fieldnames)) == len(reader.fieldnames), f"{path}: duplicate header")
        for row in reader:
            check(None not in row and None not in row.values(), f"{path}: malformed row")
            yield row


def table(path, tag):
    rows = {}
    for r in read(path):
        variant = r["variant"]
        check(r["task"] == "T5" and variant.endswith(tag) and r["exit"] == "0",
              f"{path}: unexpected task, variant or exit: {r}")
        key = (variant.removesuffix(tag), r["arch"], r["benchmark"])
        check(key not in rows, f"{path}: duplicate {key}")
        check(all(r[k].isdecimal() for k in FIELDS), f"{path}: invalid counters {key}")
        rows[key] = r
    check(len(rows) == 60, f"{path}: expected 60 keys, got {len(rows)}")
    return rows


def bench(folder=OUT):
    target = folder / "comparison.csv"
    target.unlink(missing_ok=True)
    results = []
    for w in (0, 1):
        base = table(REF / f"b0-bench-w{w}.csv", "")
        v1 = table(folder / f"v1-bench-w{w}.csv", "-v1-h0-log0")
        check(base.keys() == v1.keys(), f"w={w}: unmatched keys {base.keys() ^ v1.keys()}")
        for key, r in base.items():
            diff = [f"{k}={r[k]}->{v1[key][k]}" for k in FIELDS if r[k] != v1[key][k]]
            results.append(dict(w=w, variant=key[0], arch=key[1], benchmark=key[2],
                                status="FAIL" if diff else "PASS", differences=" ".join(diff)))
    write(target, results)
    bad = [r for r in results if r["status"] == "FAIL"]
    if bad:
        raise ValueError(f"{len(bad)}/120 mismatches, see {target}. First: {bad[0]}")
    if folder == OUT:
        print("PASS B0 vs idle V1: 120/120 keys, 12 fields per key")


def phase(folder=REF):
    grid = json.loads(GRID.read_text())
    validate(grid)
    configs = dict(points(grid))
    path = GRID.parent if folder == REF else folder
    data = json.loads((path / "calibration.json").read_text())
    check(data["full"] is True and data["points"].keys() == configs.keys()
          and len(configs) == 43, "incomplete grid")
    rows = {}
    for r in read(folder / "phase.csv"):
        key = (r["point"], r["policy"], r["offset"])
        check(key not in rows, f"duplicate phase {key}")
        rows[key] = r
    check(len(rows) == 430, "expected 430 phase rows")
    for name, p in configs.items():
        info = data["points"][name]
        offsets = info["offsets"]
        check(info["settings"] == p and offsets[:3] == grid["offsets"]["fixed_cycles"]
              and len(offsets) == len(set(offsets)) == 4, name)
        for policy in ("v0", "v1"):
            for off in ["idle", *offsets]:
                r = rows[name, policy, str(off)]
                check((int(r["H"]), int(r["w"]), r["bg"], int(r["idle_max"])) ==
                      (p["H"], p["w"], "wfi" if off == "idle" else p["bg"], info["idle_job_cycles"]), name)
        b = rows[name, "v1", str(offsets[-1])]
        check(b == {k: str(v) for k, v in info["boundary"].items()} and
              b["boundary"] in ("AR", "AW") and int(b["edge"]) == int(b["epoch"])-1
              and b["beats"] == "16", f"{name}: E-1")
        worst = max(int(rows[name, "v1", str(o)]["isr_max"]) for o in offsets)
        lead = p["H"] + 16*(1+p["w"]) + p["G"] + worst
        check(int(rows[name, "v1", "idle"]["isr_max"]) == info["idle_L_isr"]
              and (worst, lead) == (info["L_isr"], info["A"])
              and info["leads"] == [lead+d for d in grid["v2s"]["lead_delta_cycles"]], name)
    count, last, payload = Counter(), {}, Counter()
    for r in read(folder / "cpu-profile.csv"):
        k = int(r["H"]), int(r["w"])
        issue, latency = int(r["issue_from_mark"]), int(r["latency"])
        gap = str(issue-last[k]) if k in last else ""
        check(int(r["index"]) == count[k] and latency > 0 and r["gap"] == gap
              and (not gap or int(gap) >= 0), f"bad profile {k} row {count[k]}")
        count[k] += 1
        last[k] = issue + latency
        if r["job"]:
            payload[k, int(r["job"])] += 1
    check(set(count) == {(p["H"], p["w"]) for p in configs.values()}, "missing profile")
    check(payload == Counter({(k, j): 80 for k in count for j in range(N)}), "job payload")
    print(f"PASS 43 points, 430 phase rows, 43 E-1 handshakes, {sum(count.values())} CPU accesses")


if __name__ == "__main__":
    if sys.argv[1:] == ["bench"]:
        bench()
    elif sys.argv[1:] == ["phase"]:
        phase()
    elif sys.argv[1:] == ["fresh-phase"]:
        phase(ROOT / "build/qos/phase/all")
    else:
        sys.exit("expected bench, phase or fresh-phase")
