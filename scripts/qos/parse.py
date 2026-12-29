"""Validate the DMA-idle periodic trace and export one row per release."""
import argparse
import csv
from pathlib import Path
import re

P, N = 4096, 200


def match(pattern, line):
    m = re.fullmatch(pattern, line)
    if not m:
        raise ValueError(f"unexpected record {line!r}")
    return tuple(map(int, m.groups()))


def write(path, rows):
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def parse(stem, policy):
    def file(ext):
        return Path(str(stem) + ext)
    lines = file(".stdout").read_text().splitlines()
    expected = Path(__file__).resolve().parents[2] / "software/programs/qos-periodic/expected.txt"
    if [s for s in lines if not s.startswith("perf:")] != expected.read_text().splitlines():
        raise ValueError("expected.txt mismatch")
    perf = [s for s in lines if s.startswith("perf:")]
    if len(perf) != N + 2:
        raise ValueError("expected setup, 200 job records and totals")
    setup, epoch, idle, d = match(r"perf: setup=(\d+) epoch=(\d+) idle=(\d+) D=(\d+)", perf[0])
    if epoch != (setup + 3*P - 1)//P*P or d != 3*idle//2 or not idle:
        raise ValueError("epoch or idle deadline mismatch")
    end = epoch + N*P
    rows = []
    last = 0
    for k, line in enumerate(perf[1:-1]):
        idx, isr, begin, finish = match(r"perf: job=(\d+) isr=(\d+) begin=(\d+) finish=(\d+)", line)
        release = epoch + k*P
        if idx != k or isr < release or (k and isr <= rows[-1]["isr_sample"]):
            raise ValueError(f"release order at {k}")
        if finish and not (max(last, isr) <= begin < finish <= end):
            raise ValueError(f"invalid timestamps at {k}")
        if not finish and begin and begin < isr:
            raise ValueError(f"invalid unfinished job {k}")
        last = finish or end
        slack = release + d - (finish or end)
        rows.append(dict(job=k, release=release, isr_sample=isr, begin=begin or "",
                         finish=finish or "", deadline=release+d, slack=slack,
                         miss=int(not finish or slack < 0)))
    measured = max((r["finish"]-r["begin"] for r in rows if r["finish"]), default=0)
    misses = sum(r["miss"] for r in rows)
    worst = min(r["slack"] for r in rows)
    totals = match(r"perf: periods=(\d+) misses=(\d+) worst_slack=(-?\d+)", perf[-1])
    if totals != (N, misses, worst) or measured != idle:
        raise ValueError("firmware and host disagree on timing")
    a, b, final = file(".marks").read_text().splitlines()
    start, i = match(r"mark cycle=(\d+) instret=(\d+)", a)
    stop, j = match(r"mark cycle=(\d+) instret=(\d+)", b)
    cycles, inst = match(r"end cycles=(\d+) instret=(\d+) exit=0", final)
    if not (0 < start < stop < cycles and 0 <= i < j <= inst and j-i <= stop-start):
        raise ValueError("invalid MARK counters")
    c = stop-start
    write(file(".jobs.csv"), rows)
    write(file(".summary.csv"), [dict(policy=policy, dma="idle", H=0, w=0, bg="wfi",
          periods=N, P=P, C=c, delta=c-N*P, idle_max=idle, D=d, misses=misses,
          worst_slack=worst, exit=0)])
    print(f"PASS {policy} idle jobs={N} C={c} delta={c-N*P} idle_max={idle} "
          f"D={d} misses={misses} worst_slack={worst}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stem", type=Path)
    p.add_argument("--policy", required=True, choices=("v0", "v1"))
    args = p.parse_args()
    try:
        parse(args.stem, args.policy)
    except (OSError, ValueError) as e:
        p.exit(1, f"FAIL {e}\n")
