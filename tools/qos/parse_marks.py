"""Pair alternating SimCtrl MARK pulses with ordered platform HPM reports."""
import argparse
import csv
from pathlib import Path
import re
import sys

MARK = re.compile(r"mark cycle=(\d+) instret=(\d+)")
END = re.compile(r"end cycles=(\d+) instret=(\d+) exit=0")
HPM = re.compile(r"perf: hpm cycles=(\d+) instret=(\d+) events=(\d+(?:,\d+){7})")


def parse(marks, console, workload, policy):
    lines = marks.splitlines()
    end = END.fullmatch(lines.pop()) if lines else None
    if not end or not lines or len(lines) % 2:
        raise ValueError("need complete MARK pairs followed by exit=0")
    total = tuple(map(int, end.groups()))
    points = []
    for line in lines:
        m = MARK.fullmatch(line)
        if not m:
            raise ValueError(f"invalid snapshot: {line}")
        points.append(tuple(map(int, m.groups())))
    c, i = 0, 0
    for cycle, inst in points + [total]:
        if cycle <= c or not 0 <= inst - i <= cycle - c:
            raise ValueError("inconsistent cycle or retirement counters")
        c, i = cycle, inst

    reports = [HPM.fullmatch(s) for s in console.splitlines() if s.startswith("perf: hpm")]
    if len(reports) * 2 != len(points) or not all(reports):
        raise ValueError("need exactly one valid HPM report per MARK pair")
    rows = []
    for n, report in enumerate(reports):
        (c0, i0), (c1, i1) = points[2*n:2*n+2]
        hc, hi = map(int, report.groups()[:2])
        events = list(map(int, report[3].split(",")))
        # Events 2 and 3 count occurrences, not mutually exclusive stall cycles.
        if hc - hi != events[0] + sum(events[3:]):
            raise ValueError(f"region {n+1}: HPM partition mismatch")
        if not (0 < hc <= c1-c0 and hi <= i1-i0 and max(events) <= hc < 2**32):
            raise ValueError(f"region {n+1}: HPM outside MARK interval")
        row = dict(workload=workload, policy=policy, region=n+1,
                   start_cycle=c0, end_cycle=c1, start_instret=i0, end_instret=i1,
                   mark_cycles=c1-c0, mark_instret=i1-i0, hpm_cycles=hc, hpm_instret=hi)
        row.update({f"hpm{k}": v for k, v in enumerate(events, 1)})
        row.update(run_cycles=total[0], run_instret=total[1], exit=0)
        rows.append(row)
    return rows


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("marks", type=Path)
    p.add_argument("console", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--workload", required=True)
    p.add_argument("--policy", choices=("base", "v0", "v1"), required=True)
    args = p.parse_args()
    try:
        rows = parse(args.marks.read_text(), args.console.read_text(),
                     args.workload, args.policy)
        if args.output.resolve() in (args.marks.resolve(), args.console.resolve()):
            raise ValueError("output must be distinct from inputs")
        with args.output.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        print(f"PASS {args.policy} {args.workload}: {len(rows)} region(s)")
    except (OSError, ValueError) as err:
        sys.exit(f"parse_marks: {err}")
