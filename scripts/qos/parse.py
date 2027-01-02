"""Parse periodic firmware output, hardware snapshots and QoS transaction logs."""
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


# Cumulative hardware snapshots. Each interval excludes its opening edge.
FIELDS = "cycle cpu_starts dma_starts forced cpu_wait dma_wait r_beats w_beats w_bytes b".split()


def snapshots(stem, retire=None):
    from copy_oracle import require
    raw = Path(str(stem)+".counters").read_text().splitlines()
    fmt = "mark " + " ".join(k+r"=(\d+)" for k in FIELDS)
    values = [match(fmt, line) for line in raw]
    marks = Path(str(stem)+".marks").read_text().splitlines()
    require(len(values) > 0 and len(values) % 2 == 0 and len(marks) == len(values)+1,
            "need exactly two snapshots per region")
    end, _ = match(r"end cycles=(\d+) instret=(\d+) exit=0", marks.pop())
    cycles = [match(r"mark cycle=(\d+) instret=(\d+)", m)[0] for m in marks]
    require(cycles == [r[0] for r in values] and end > cycles[-1], "MARK timestamp mismatch")
    if retire:
        with Path(retire).open() as f:
            require([s.rstrip() for s in f if s.startswith("mark ")] == marks, "retire MARK mismatch")
    for a, b in zip(values, values[1:]):
        require(a[0] < b[0] and all(x <= y for x, y in zip(a, b)), "counter regression")
    return [dict(begin=a[0], end=b[0], **dict(zip(FIELDS, (y-x for x, y in zip(a, b)))))
            for a, b in zip(values[::2], values[1::2])]


def audit(stem, workload, retire=None):
    from copy_oracle import Oracle, require, BASE, END
    target = Path(str(stem)+".audit.csv")
    target.unlink(missing_ok=True)
    rows = snapshots(stem, retire)
    oracle = Oracle()
    observed = [dict.fromkeys(FIELDS[1:], 0) for _ in rows]
    window = edges = events = last = edge = 0
    for line in trace_lines(stem):
        words = line.split()
        if words[1] == "edge":
            _, _, stamp, tick, state = words
            require(int(state) == 1-window and int(stamp) >= last, "bad edge")
            window, last = int(state), int(stamp)
            edge = last
            edges += 1
            continue
        _, kind, first, accepted, response, op, address, *parts = words
        issue, grant, done, addr = map(int, (first, accepted, response, address))
        require(kind in ("cpu", "dma") and op in ("R", "W") and
                0 < issue <= grant <= done and done >= last, "bad transaction")
        last = done
        events += 1
        if kind == "cpu":
            data, mask, inside, busy = map(int, parts)
            require(issue < edge or inside == window, "CPU window mismatch")
            oracle.cpu(op, addr, data, mask, busy, grant)
            if not BASE <= addr < END:
                continue
        else:
            require(len(parts) == 4, "malformed DMA record")
            count, inside, forced = map(int, parts[:3])
            require(issue < edge or inside == window, "DMA window mismatch")
            payload = [tuple(map(int, p.split(":"))) for p in parts[3].split(",")]
            times = [t for t, _, _ in payload]
            require(len(times) == count and times == sorted(set(times))
                    and grant <= times[0] <= times[-1] <= done
                    and (times[-1] == done if op == "R" else times[0] == grant),
                    "bad beat timing")
            oracle.fragment(op, addr, payload, issue)
        for r, sums in zip(rows, observed):
            lo, hi = r["begin"], r["end"]
            if issue > hi or done <= lo:
                continue
            # Both masters hold VALID until accepted. Intersect [issue, grant)
            # with the snapshot interval, even when a request spans a MARK.
            sums[kind+"_wait"] += max(0, min(grant, hi+1)-max(issue, lo+1))
            sums[kind+"_starts"] += int(lo < grant <= hi)
            if kind == "dma":
                sums["forced"] += forced * int(lo < grant <= hi)
                sums["b"] += int(op == "W" and lo < done <= hi)
                for t, _, mask in payload:
                    if lo < t <= hi:
                        sums[op.lower()+"_beats"] += 1
                        if op == "W":
                            sums["w_bytes"] += bin(mask).count("1")
    oracle.finish()
    require(not oracle.unread, f"{len(oracle.unread)} DMA words without readback")
    require(events > 0, "no transaction log")
    require(len(rows) == (2 if workload == "gemm" else 1), "unexpected region count")
    if workload == "directed":
        require(oracle.rejected == 14 and oracle.jobs == 3 and oracle.copies >= 4
                and edges >= 2 and oracle.readbacks >= 80, "incomplete directed coverage")
    if workload == "gemm":
        require(oracle.jobs == 288 and oracle.readbacks >= 8192, "incomplete GEMM")
    if workload == "stream":
        require(oracle.jobs == 1 and oracle.readbacks >= 16384 and edges, "incomplete stream")
    if workload == "idle":
        require(not oracle.jobs and not edges, "unexpected idle DMA or window")
    for r, sums in zip(rows, observed):
        for field, n in sums.items():
            require(r[field] == n, f"{field}: hardware={r[field]} trace={n}")
        r["thr"] = (r["r_beats"]+r["w_beats"])/r["cycle"]
    write(target, rows)
    print(f"PASS {stem.name} regions={len(rows)} jobs={oracle.jobs} rejects={oracle.rejected} "
          f"copies={oracle.copies} readbacks={oracle.readbacks} edges={edges} counters=match")


def trace_lines(stem):
    with Path(str(stem)+".stderr").open() as f:
        for line in f:
            if line.startswith("qos "):
                yield line


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stem", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--snapshots", action="store_true", help="check MARKs without a detailed trace")
    mode.add_argument("--audit", choices=("directed", "idle", "stream", "gemm"))
    p.add_argument("--retire", type=Path)
    p.add_argument("--policy", choices=("v0", "v1"))
    p.add_argument("--h", type=int, choices=(0, 2), default=0)
    p.add_argument("--bg", choices=("wfi", "loop"), default="wfi")
    p.add_argument("--calibration", type=Path, help="idle summary for the same model")
    args = p.parse_args()
    try:
        if args.snapshots:
            out = Path(str(args.stem)+".delta.csv")
            out.unlink(missing_ok=True)
            regions = snapshots(args.stem, args.retire)
            write(out, regions)
            print(f"PASS {args.stem.name} snapshots={2*len(regions)}")
        elif args.audit:
            audit(args.stem, args.audit, args.retire)
        elif args.policy:
            parse(args.stem, args.policy, args.h, args.bg, args.calibration)
        else:
            p.error("supply --policy, --snapshots or --audit")
    except (OSError, ValueError, IndexError) as e:
        p.exit(1, f"FAIL {e}\n")
