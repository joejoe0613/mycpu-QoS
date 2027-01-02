# SPDX-License-Identifier: MIT
"""Rebuild both ordered transfer counts from actual per-seed stimulus hits."""
import csv
import sys
from collections import Counter
from pathlib import Path

seeds, count = map(int, sys.argv[1:])
root = Path(__file__).resolve().parents[3]
with (root/"results/qos/ref/support.csv").open() as f:
    records = list(csv.DictReader(f))
    support = {(int(r["len"]), int(r["len_limit"])): (int(r["split"]), int(r["slverr"]))
               for r in records}
if (len(records) != 256 or any(int(r["cache"]) != 0 for r in records)
        or support != {(n, cap): (int(n > cap), int(n < cap))
                       for n in range(16) for cap in range(16)}):
    raise SystemExit("support.csv does not match the per-cell exception policy")
expected = {seed: Counter() for seed in range(1, seeds+1)}
seen = set()
with open("coverage.tmp") as f:
    for row in csv.DictReader(f):
        s, cache, length, limit, hits = (int(row[k]) for k in ("seed", "cache", "len", "len_limit", "hits"))
        direction = row["dir"]
        key = s, direction, cache, length, limit
        if (key in seen or hits < 1 or direction not in ("W", "R") or cache not in (0, 2)
                or not 0 <= length < 16 or not 0 <= limit < 16):
            raise SystemExit(f"Invalid or uncovered cell {key}")
        seen.add(key)
        e = expected[s]
        split, reject = (0, 0) if cache else support[length, limit]
        e["ref_split"] += hits*split
        e["ref_slverr"] += hits*reject
        e["transactions"] += hits
        e["cells"] += 1
        for side in ("ref", "dut"):
            if side == "ref" and reject:
                continue
            fragments = 1+length//(limit+1) if cache or (side == "ref" and split) else 1
            e[side+"_ax"] += hits*fragments
            e[side+"_"+direction.lower()] += hits*(length+1)
            if direction == "W":
                e[side+"_b"] += hits*fragments
        e["accepted_bytes"] += hits*(length+1)*4
with open("diff.tmp") as f:
    rows = list(csv.DictReader(f))
if len(rows) != seeds:
    raise SystemExit("Incomplete run")
for seed, row in enumerate(rows, 1):
    data = {k: int(v) for k, v in row.items()}
    e = expected[seed]
    if (data["seed"] != seed or e["transactions"] != count or e["cells"] != 1024
            or not 0 < data["debited_bytes"] <= e["accepted_bytes"]
            or not 0 < data["blocked_cycles"] < data["cycles"]
            or any(data[k] != v for k, v in e.items())):
        raise SystemExit(f"Seed {seed} counter mismatch {data} vs {e}")
print(f"PASS {seeds} seeds x {count} transactions, 1024 cells/seed, 2 counters")
