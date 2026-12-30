"""Validate idle or DMA-loaded periodic traces and export one row per release."""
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


def parse(stem, policy, h=0, bg="wfi", calibration=None, *, phase=False, w=0):
    def file(ext):
        return Path(str(stem) + ext)
    lines = file(".stdout").read_text().splitlines()
    expected = Path(__file__).resolve().parents[2] / "software/programs/qos-periodic/expected.txt"
    if [s for s in lines if not s.startswith("perf:")] != expected.read_text().splitlines():
        raise ValueError("expected.txt mismatch")
    perf = [s for s in lines if s.startswith("perf:")]
    steps = launch = verified = 0
    if calibration is not None:
        if not perf:
            raise ValueError("missing DMA report")
        tag = "start_target" if phase else "launch_sample"
        verified, loop, steps, launch = match(
            rf"perf: verified_bytes=(\d+) loop=(\d+) steps=(\d+) {tag}=(\d+)", perf.pop(0))
        if verified != 65536 or loop != int(bg == "loop") or bool(steps) != bool(loop):
            raise ValueError("DMA validation or background mismatch")
    elif bg != "wfi":
        raise ValueError("loop requires DMA calibration")
    if len(perf) != N + 2:
        raise ValueError("expected setup, 200 job records and totals")
    setup, epoch, idle, d = match(r"perf: setup=(\d+) epoch=(\d+) idle=(\d+) D=(\d+)", perf[0])
    if epoch != (setup + 3*P - 1)//P*P or d != 3*idle//2 or not idle:
        raise ValueError("epoch or idle deadline mismatch")
    if calibration is not None:
        with calibration.open() as f:
            ref, = csv.DictReader(f)
        if any(ref.get(k) != str(v) for k, v in dict(
                policy=policy, dma="idle", H=h, w=w, bg="wfi", periods=N, P=P,
                idle_max=idle, D=d, exit=0).items()):
            raise ValueError("incorrect idle baseline")
        if not epoch-P <= launch < epoch:
            raise ValueError("DMA launch sample outside warmup period")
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
                         miss=int(not finish or slack < 0),
                         response=finish-release if finish else "",
                         duration=finish-begin if finish else ""))
    measured = max((r["finish"]-r["begin"] for r in rows if r["finish"]), default=0)
    misses = sum(r["miss"] for r in rows)
    worst = min(r["slack"] for r in rows)
    totals = match(r"perf: periods=(\d+) misses=(\d+) worst_slack=(-?\d+)", perf[-1])
    if totals != (N, misses, worst) or (calibration is None and measured != idle):
        raise ValueError("firmware and host disagree on timing")
    a, b, final = file(".marks").read_text().splitlines()
    start, i = match(r"mark cycle=(\d+) instret=(\d+)", a)
    stop, j = match(r"mark cycle=(\d+) instret=(\d+)", b)
    cycles, inst = match(r"end cycles=(\d+) instret=(\d+) exit=0", final)
    if not (0 < start < stop < cycles and 0 <= i < j <= inst and j-i <= stop-start):
        raise ValueError("invalid MARK counters")
    c = stop-start
    responses = sorted(r["response"] for r in rows if r["finish"])
    completed = len(responses)
    # Nearest-rank P99 among finished jobs. Missing jobs always count as misses.
    p99 = responses[(99*completed-1)//100] if completed else ""
    maximum = responses[-1] if completed else ""
    dma = "stream" if calibration else "idle"
    write(file(".jobs.csv"), rows)
    write(file(".summary.csv"), [dict(policy=policy, dma=dma, H=h, w=w, bg=bg,
          periods=N, P=P, C=c, delta=c-N*P, idle_max=idle, D=d, misses=misses,
          worst_slack=worst, exit=0, completed=completed, response_p99=p99,
          response_max=maximum, bg_steps=steps, verified_bytes=verified,
          **{("target_offset" if phase else "launch_sample_offset"): launch-(epoch-P) if calibration else ""})])
    print(f"PASS {policy} H={h} {dma}/{bg} jobs={N} C={c} delta={c-N*P} idle_max={idle} "
          f"D={d} misses={misses} worst_slack={worst} response_p99={p99} max={maximum}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stem", type=Path)
    p.add_argument("--policy", required=True, choices=("v0", "v1"))
    p.add_argument("--h", type=int, choices=(0, 2), default=0)
    p.add_argument("--bg", choices=("wfi", "loop"), default="wfi")
    p.add_argument("--calibration", type=Path, help="idle summary for the same model")
    args = p.parse_args()
    try:
        parse(args.stem, args.policy, args.h, args.bg, args.calibration)
    except (OSError, ValueError) as e:
        p.exit(1, f"FAIL {e}\n")
