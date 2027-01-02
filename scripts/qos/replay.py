# SPDX-License-Identifier: MIT
"""Replay measured WFI CPU gaps against whole-burst V0/V1. No RTL build."""
import json
from collections import Counter, defaultdict
from math import isfinite

from task2_inputs import frozen
from check_regression import REF, phase, read
from contention import simulate
from grid import GRID, ROOT, check
from model import service_time
from parse import N, P, write


def profile(rows, h, w):
    """Recover an opening interrupt prefix from the next WFI wake-up."""
    latency = service_time(1, h, w)
    wake = []
    gaps = []
    ends = []
    ops = []
    previous = None
    for i, r in enumerate(rows):
        issue = int(r["issue_from_mark"])
        gap = issue if i == 0 else issue-previous
        check(int(r["index"]) == i and int(r["latency"]) == latency and
              r["gap"] == (str(gap) if i else "") and gap > 0, f"bad access {i}")
        if gap > P//2:
            wake.append(i)
        gaps.append(gap)
        previous = issue + latency
        op = (r["kind"], r["op"])
        if r["job"]:
            check(int(r["job"]) == len(ops)//80, f"bad job order {i}")
            ops.append(op)
            if len(ops) % 80 == 0:
                ends.append(i)
        else:
            check(op in (("other", "R"), ("other", "W")), f"bad non-job access {i}")
    check(ops == ([("table", "R")]*4 + [("result", "W")]) * (16*N), "payload order")
    check(len(wake) == N and all(ends[j] < i and (j == N-1 or i < ends[j+1])
                                 for j, i in enumerate(wake)), "missing WFI wake")
    # Opening MARK cuts off the initial prologue. The last wake is the
    # closing IRQ. Check all complete prologues before using its prefix.
    prefix = len(rows)-wake[-1]
    check(prefix == 9 and all(i == wake[0]+j*(wake[0]+prefix)
                              for j, i in enumerate(wake)), "unexpected IRQ layout")
    check(all([r["op"] for r in rows[i:i+prefix]] == list("W"*7+"RR") for i in wake),
          "unexpected prologue")
    check(all(int(rows[i]["issue_from_mark"]) == int(rows[wake[0]]["issue_from_mark"])+j*P
              for j, i in enumerate(wake)), "non-periodic WFI trace")
    initial = [0] + gaps[wake[0]+1:wake[0]+prefix]
    # Time from the last R response in a regular prologue to the opening
    # MARK, plus the measured delay from MARK to the first CPU request.
    to_mark = P-int(rows[wake[0]+prefix-1]["issue_from_mark"])-latency
    check(to_mark > 0, "invalid MARK origin")
    gaps[0] += to_mark
    # Idle alignment estimates for this firmware, in cycles. Only their
    # sum is observable from the profile and the idle job P99.
    lead = tail = 9 + 2*w
    anchors = {j*(wake[0]+prefix): (j+1)*P+lead for j in range(N+1)}
    issues = [int(r["issue_from_mark"]) for r in rows]
    return initial+gaps, anchors, [i+prefix for i in ends], prefix, to_mark, tail, issues


def replay(trace, policy, h, w, length, gap, offset, cap=8):
    gaps, anchors, ends, prefix, to_mark, tail, issues = trace
    # Local origin E-P. A trigger goes through four setup cycles before AR.
    stop = (N+2)*P
    launch = stop if offset == "idle" else int(offset)+4
    cpu, dma = simulate(policy, stop, gaps, h=h, w=w, period=P, length=length,
                        gap=gap, launch=launch, cap=cap, releases=anchors, rtl_dma=True)
    # The next ISR can interrupt a running job. An idle trace cannot
    # describe the reordering. Do not score a serialized approximation.
    if any(cpu[i-1].response >= anchor for i, anchor in anchors.items()
           if i and i <= len(cpu)):
        return dict(overlaps=True, first_ar=dma[0].start)
    check(len(cpu) == len(gaps), "incomplete replay")
    begin = cpu[prefix-1].response+to_mark
    end = cpu[-1].response+to_mark
    times = [cpu[i].response+tail-(j+1)*P for j, i in enumerate(ends)]
    wait = sum(a.grant-a.valid for a in cpu[prefix:])
    beats = sum(begin <= t < end for frag in dma if frag.direction == "W"
                for t in frag.payload(h, w))
    if offset == "idle":
        check(all(a.valid == a.grant for a in cpu), "idle blocking")
        check([a.valid-begin for a in cpu[prefix:]] == issues, "idle issue drift")
    return dict(max_wait=max(a.grant-a.valid for a in cpu[prefix:]), cpu_wait=wait,
                write_B_per_cycle=4*beats/(end-begin),
                job_p99=sorted(times)[(99*N-1)//100], times=times, overlaps=False,
                first_ar=dma[0].start if dma else None)


def compare(row, cfg, result):
    p = cfg["settings"]
    off = row["offset"]
    idle = off == "idle"
    deadline = 3*cfg["idle_job_cycles"]//2
    check(int(row["deadline"]) == deadline, "wrong deadline")
    ar = ""
    if not idle:
        epoch = int(row["epoch"])
        check(epoch % P == 0 and int(row["start"]) == epoch-P+int(off), "launch phase")
        if result is not None:
            ar = result["first_ar"]-P
            check(ar == int(row["first_ar"])-epoch, "first AR mismatch")
            if row["policy"] == "v1" and int(off) == cfg["offsets"][-1]:
                check(ar == -1 and row["boundary"] == "AR", "missed E-1")
    status = ("NO_LOOP_TRACE" if result is None else "IRQ_OVERLAP" if result["overlaps"]
              else "IDLE" if idle else "REPLAY")
    usable = status in ("IDLE", "REPLAY")
    record = dict(point=row["point"], policy=row["policy"], H=p["H"], w=p["w"],
                  bg=row["bg"], offset=off, first_ar_minus_E=ar, status=status,
                  deadline=deadline, window_fit="INFEASIBLE_CPU" if deadline > p["WIN_LEN"] else "FIT",
                  model_max_wait=result["max_wait"] if usable else "")
    for name in ("cpu_wait", "job_p99", "misses", "write_B_per_cycle"):
        actual = float(row[name]) if name == "write_B_per_cycle" else int(row[name])
        check(isfinite(actual) and actual >= 0, f"invalid RTL {name}")
        pred = diff = ""
        if usable:
            pred = (sum(t > deadline for t in result["times"]) if name == "misses"
                    else result[name])
            diff = pred-actual
            if idle:
                check(diff == 0, f"idle {name} mismatch")
            if name == "write_B_per_cycle":
                pred, diff = f"{pred:.8f}", f"{diff:.8f}"
        record["rtl_"+name] = row[name]
        record["model_"+name] = pred
        record["delta_"+name] = diff
    return record


def run():
    folder = ROOT/"build/qos/replay"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder/"replay.csv"
    target.unlink(missing_ok=True)
    phase(frozen())
    grid = json.loads(GRID.read_text())
    configs = json.loads((frozen()/"calibration.json").read_text())["points"]
    source = defaultdict(list)
    for row in read(frozen()/"cpu-profile.csv"):
        source[int(row["H"]), int(row["w"])].append(row)
    traces = {k: profile(v, *k) for k, v in source.items()}
    cache, records = {}, []
    for row in read(frozen()/"phase.csv"):
        cfg = configs[row["point"]]
        p = cfg["settings"]
        check(p["P"] == P and p["WIN_START"] == 0, "unsupported phase origin")
        h, w = p["H"], p["w"]
        # Whole bursts ignore the quota, guard and fragment limit registers.
        key = row["policy"], h, w, p["WIN_LEN"], p["GAP"], row["offset"], grid["CPU_RUN_MAX"]
        if row["bg"] == "wfi" and key not in cache:
            cache[key] = replay(traces[h, w], *key)
        result = None if row["bg"] == "loop" else cache[key]
        records.append(compare(row, cfg, result))
    counts = Counter(r["status"] for r in records)
    for state, n in counts.items():
        print(state, n)
    check(counts == dict(IDLE=86, REPLAY=328, IRQ_OVERLAP=8, NO_LOOP_TRACE=8),
          "coverage changed for the committed Task 3 grid")
    scored = [r for r in records if r["status"] == "REPLAY"]
    check(scored, "no streaming predictions")
    for name in ("cpu_wait", "job_p99", "misses", "write_B_per_cycle"):
        errors = [abs(float(r["delta_"+name])) for r in scored]
        print(f"{name}: MAE={sum(errors)/len(errors):.8f} max_abs={max(errors):.8f}")
    write(target, records)
    print(f"Wrote {len(records)} rows to {target}")


if __name__ == "__main__":
    run()
