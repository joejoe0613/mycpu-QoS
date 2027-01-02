# SPDX-License-Identifier: MIT
"""Event-driven estimates for the wait1 and loop slices of the Task 3 grid."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import json

from task2_inputs import frozen
from contention import simulate
from grid import GRID, ROOT, check
from parse import N, P, write
from replay import REF, compare, profile, read
from model import service_time

# One polling iteration: pending, ended, indexed bg load, bg store.
LOOP = (3, 6, 5, 2)


def align(rows, p, polling=LOOP):
    """Fit one startup phase to V1 address edges, without job/counter targets."""
    service = service_time(1, p["H"], p["w"])
    edges = [(int(r["offset"])+4, int(r["first_ar"])-int(r["epoch"])+P)
             for r in rows if r["policy"] == "v1" and r["offset"] != "idle"]
    check(len(edges) == 4, "need all four V1 calibration edges")
    for phase in range(sum(polling)+4*service):
        t, step, hits, busy_until = phase, 0, 0, 0
        for ready, actual in sorted(edges):
            while t+polling[step] <= ready:
                t += polling[step]+service
                busy_until = t
                step = (step+1) % 4
            # Initial phase delays the first request, not DMA.
            if max(ready, busy_until) == actual:
                hits += 1
        if hits == len(edges):
            return phase
    raise ValueError("no common polling phase for measured AR edges")


@dataclass
class Timeline:
    task: bool = False
    begin: int = 0
    end: int = 0
    interrupts: int = 0
    preemptions: int = 0
    finishes: list = field(default_factory=list)


def firmware(trace, loop, log, polling=LOOP, phase=0):
    gaps, anchors, ends, prefix, to_mark, tail, _ = trace
    stride = list(anchors)[1]
    check(stride == 109 and prefix == 9, "unexpected firmware layout")
    # From one wake to the next: 21 handler accesses, 5 dispatch accesses,
    # 80 payload accesses and 3 finish/poll accesses.
    irq_size = ends[0]+1-80-5
    check(irq_size == 21 and all(e == 105+j*stride for j, e in enumerate(ends)),
          "unexpected payload layout")
    check(len(polling) == 4 and min(polling) > 0, "invalid polling gaps")
    entry = anchors[0]-P
    t = phase
    step = 0

    def irq():
        nonlocal t
        k = log.interrupts
        log.interrupts += 1
        base = k*stride
        t = yield max(t, (k+1)*P)+entry
        for delay in gaps[base+1:base+prefix]:
            t = yield t+delay
        if k == N:
            log.end = t+to_mark
            return
        if k == 0:
            log.begin = t+to_mark
        for delay in gaps[base+prefix:base+irq_size]:
            t = yield t+delay

    for job in range(N):
        if job == log.interrupts:
            if loop:
                while t+polling[step] < (job+1)*P:
                    t = yield t+polling[step]
                    step = (step+1) % 4
            yield from irq()
            if loop:
                # Finish the in-flight iteration and re-read pending.
                while step:
                    t = yield t+polling[step]
                    step = (step+1) % 4
                t = yield t+polling[0]
        base = job*stride
        for i in range(base+irq_size, ends[job]+1):
            # Dispatch masks interrupts until pending has been decremented.
            if i >= base+25 and t+gaps[i] >= (log.interrupts+1)*P:
                log.preemptions += 1
                yield from irq()
                if log.end:
                    return
            log.task = i >= base+26  # 64 table loads and 16 result stores
            t = yield t+gaps[i]
            log.task = False
        if t+tail >= (log.interrupts+1)*P:
            log.preemptions += 1
            yield from irq()
            if log.end:
                return
        log.finishes.append(t+tail)
        # Save finish, then check ended and pending. A queued job skips
        # the extra pair of polls that precedes WFI.
        t = yield t+gaps[ends[job]+1]
        if t >= (log.interrupts+1)*P:
            log.preemptions += 1
            yield from irq()
            if log.end:
                return
        if log.interrupts == job+1:
            for delay in gaps[ends[job]+2:base+stride]:
                t = yield t+delay

    if loop:
        while t+polling[step] < (N+1)*P:
            t = yield t+polling[step]
            step = (step+1) % 4
    yield from irq()


def predict(trace, p, policy, offset, cap=8, polling=LOOP, phase=0):
    log = Timeline()
    h, w = p["H"], p["w"]
    driver = firmware(trace, p["bg"] == "loop", log, polling, phase)
    cpu, dma = simulate(policy, (N+2)*P, [], h=h, w=w, period=P,
                        length=p["WIN_LEN"], gap=p["GAP"], cap=cap, launch=offset+4,
                        rtl_dma=True, driver=driver)
    check(log.interrupts == N+1 and log.end > log.begin, "missing closing MARK")
    measured = [a for a in cpu if log.begin < a.valid <= log.end]
    beats = sum(log.begin <= t < log.end for f in dma if f.direction == "W"
                for t in f.payload(h, w))
    responses = [finish-(j+1)*P for j, finish in enumerate(log.finishes)
                 if finish <= (N+1)*P]
    check(responses, "no completed job before cutoff")
    return dict(overlaps=False, cpu_wait=sum(a.grant-a.valid for a in measured),
                max_wait=max(a.grant-a.valid for a in measured),
                write_B_per_cycle=4*beats/(log.end-log.begin),
                job_p99=sorted(responses)[(99*len(responses)-1)//100],
                times=responses, first_ar=dma[0].start, preemptions=log.preemptions,
                accesses=len(measured))


def evaluate(row, cfg, pred):
    # The phase runner required N completions. An unfinished predicted job
    # counts as late but never contributes an invented latency to the P99.
    completed = len(pred["times"])
    check(0 < completed <= N, "invalid job count")
    record = compare(row, cfg, pred)
    record["status"] = "IRQ_MODEL" if row["point"] == "wait1" else "LOOP_MODEL"
    record["model_misses"] += N-completed
    record["delta_misses"] = record["model_misses"]-int(row["misses"])
    return record


def key(row):
    return row["point"], row["policy"], row["offset"]


def run():
    folder = ROOT/"build/qos/replay-extended"
    folder.mkdir(parents=True, exist_ok=True)
    output, detail = folder/"replay.csv", folder/"special.csv"
    sensitivity = folder/"sensitivity.csv"
    for target in (output, detail, sensitivity):
        target.unlink(missing_ok=True)
    grid = json.loads(GRID.read_text())
    configs = json.loads((frozen()/"calibration.json").read_text())["points"]
    baseline = list(read(ROOT/"build/qos/replay/replay.csv"))
    check(baseline == list(read(REF/"model/replay.csv")), "2E-3 replay changed")
    phase_rows = list(read(frozen()/"phase.csv"))
    check(len(baseline) == len(phase_rows) == 430, "incomplete input")
    settings = configs["loop"]["settings"]
    start = align([r for r in phase_rows if r["point"] == "loop"], settings)
    print(f"V1 loop calibration: initial phase {start} cycles")
    profiles = defaultdict(list)
    for r in read(frozen()/"cpu-profile.csv"):
        profiles[int(r["H"]), int(r["w"])].append(r)
    traces = {k: profile(v, *k) for k, v in profiles.items() if k[0] == 2}
    merged, diagnostics, variants = [], [], []
    for old, row in zip(baseline, phase_rows):
        check(key(old) == key(row), "phase order changed")
        if old["status"] in ("IDLE", "REPLAY"):
            merged.append(old)
            continue
        name = row["point"]
        check((name, old["status"]) in (("wait1", "IRQ_OVERLAP"), ("loop", "NO_LOOP_TRACE")),
              "unexpected exception")
        cfg = configs[name]
        p = cfg["settings"]
        pred = predict(traces[p["H"], p["w"]], p, row["policy"], int(row["offset"]),
                       grid["CPU_RUN_MAX"], phase=start if name == "loop" else 0)
        record = evaluate(row, cfg, pred)
        merged.append(record)
        if name == "wait1":
            # A one-cycle change can move a valid across a DMA grant.
            # Keep the original estimate and both perturbations separate.
            trace = traces[p["H"], p["w"]]
            for delta in (-1, 0, 1):
                gaps = trace[0].copy()
                for end in trace[2]:
                    gaps[end-79] += delta
                trial = predict((gaps, *trace[1:]), p, row["policy"], int(row["offset"]),
                                grid["CPU_RUN_MAX"]) if delta else pred
                variants.append(dict(policy=row["policy"], offset=row["offset"],
                                     first_load_delta=delta, completed=len(trial["times"]),
                                     job_p99=trial["job_p99"], cpu_wait=trial["cpu_wait"],
                                     write_B_per_cycle=f'{trial["write_B_per_cycle"]:.8f}'))
        diagnostics.append(dict(**record, rtl_completed=N, model_completed=len(pred["times"]),
                                model_preemptions=pred["preemptions"],
                                model_accesses=pred["accesses"]))
    counts = Counter(r["status"] for r in merged)
    check(counts == dict(IDLE=86, REPLAY=328, IRQ_MODEL=8, LOOP_MODEL=8), "bad coverage")
    for name in ("wait1", "loop"):
        group = [r for r in diagnostics if r["point"] == name]
        differing = sum(r["model_completed"] != N for r in group)
        print(f"{name}: {len(group)} estimates, completion mismatches={differing}")
        for metric in ("cpu_wait", "job_p99", "misses", "write_B_per_cycle"):
            errors = [abs(float(r["delta_"+metric])) for r in group]
            print(f"  {metric}: MAE={sum(errors)/len(errors):.8f} max_abs={max(errors):.8f}")
    write(sensitivity, variants)
    write(detail, diagnostics)
    write(output, merged)
    print("PASS coverage: 414 unchanged rows + 16 estimates. See special.csv for errors.")


if __name__ == "__main__":
    run()
