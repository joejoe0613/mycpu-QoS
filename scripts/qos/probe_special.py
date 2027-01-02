# SPDX-License-Identifier: MIT
"""Optional live diagnostic. Run separately on the T5 simulation host."""
from collections import Counter
import json

from task2_inputs import frozen
from check_regression import read
from grid import GRID, check
from parse import N, write
from phase import OUT, measure


def load_gaps(rows):
    counts = Counter()
    for r in rows:
        if r["kind"] == "table" and r["job"] not in counts:
            counts[r["job"]] = int(r["gap"])
    check(set(counts) == set(map(str, range(N))), "missing first table access")
    return Counter(counts.values())


def main():
    # Separate output from the original primary/all calibration directories.
    target = OUT/"diagnostic"
    target.mkdir(parents=True, exist_ok=True)
    summary = target/"first-load.csv"
    summary.unlink(missing_ok=True)
    data = json.loads((frozen()/"calibration.json").read_text())["points"]["wait1"]
    folder = target/"wait1"
    folder.mkdir(exist_ok=True)
    settings = data["settings"]
    idle = measure(folder, settings, "v1")
    check(idle["idle_max"] == data["idle_job_cycles"], "idle firmware changed")
    rows = []
    for off in (0, 1025):
        run = measure(folder, settings, "v1", off, idle["idle_max"], collect=True)
        access = list(read(folder/f"v1-stream-{off}.access.csv"))
        check(sum(int(r["wait"]) for r in access) == run["cpu_wait"], "trace/counter mismatch")
        histogram = load_gaps(access)
        print(f"V1 wait1 offset={off} first table gap histogram {dict(histogram)}")
        for gap, jobs in sorted(histogram.items()):
            rows.append(dict(offset=off, gap=gap, jobs=jobs, job_p99=run["job_p99"],
                             cpu_wait=run["cpu_wait"]))
    write(summary, rows)


if __name__ == "__main__":
    main()
