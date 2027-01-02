# SPDX-License-Identifier: MIT
"""Task 2F. Stream fragment decisions without retaining millions of objects."""
import argparse
import json
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache

from task2_inputs import frozen
from check_regression import REF, phase, read
from grid import GRID, ROOT, check, validate
from model import select_fragment, service_time
from parse import N, P, write
from replay import profile
from special import Timeline, align, firmware

OUT = ROOT/"build/qos/sweep"
select = lru_cache(maxsize=65536)(select_fragment)


def timer_limit(t, length, lead, latency, protected):
    # Earlier timer --> reduced limit, restore after the window. Both
    # stores experience the calibrated delay. Sample at original AR/AW.
    return protected if (t-latency) % P >= P-lead or (t-latency) % P < length else 16


def in_range(start, beats, h, lo, hi):
    """W beat zero at AW, then consecutive beats starting at AW+H+1."""
    return int(lo <= start < hi) + max(0, min(hi, start+h+beats)-max(lo, start+h+1))


def read_in_range(start, beats, h, w, lo, hi):
    """Count R transfers at start + H + k*(1+w), k=1..beats."""
    def before(edge):
        return max(0, min(beats, (edge-1-start-h)//(1+w)))
    return before(hi)-before(lo)


def engine(trace, policy, h, w, length, limit, guard, gap, offset, cap,
           quota, lead, latency, loop, initial):
    """Return one MARK measurement. Times relative to E-P, credits in beats."""
    log = Timeline()
    driver = firmware(trace, loop, log, phase=initial)
    valid = next(driver)
    cpu_time = service_time(1, h, w)
    cost = [service_time(i, h, w) for i in range(17)]
    fixed = int(policy.split("-")[1]) if "-" in policy else 16
    adaptive, timer = policy == "v3", policy == "v2s"
    protected = select(0, 16, 16, h, w, limit, 0) if timer else 0
    strict = adaptive or policy.startswith("v2q-")
    rr = policy == "v0"
    ready = offset+4
    stop = (N+2)*P
    t = direction = streak = 0
    left = 16
    bound = fixed
    reload_at = 0
    wait = worst = max_in = written = fragments = 0
    reads = 0
    counts, maxima = [0, 0], [0, 0]
    ram = []
    first = None
    hist = [0]*17
    while t < stop:
        if t >= reload_at:
            reload_at = t-t % P+P
            credits = [quota, quota]
        phase_now = t % P
        inside = phase_now < length
        b = 0
        if t >= ready:
            credit = credits[direction]
            if credit <= 0:
                ready = reload_at
            elif adaptive:
                slack = 0 if inside else P-phase_now
                b = select(slack, min(left, credit), left, h, w, limit, guard)
                if not b:
                    ready = t+length-phase_now if inside else reload_at
            else:
                if timer and left == 16:
                    bound = timer_limit(t, length, lead, latency, protected)
                b = min(bound, left)
                if strict and credit < b:
                    b = 0
                    ready = reload_at
        force = streak > 0 if rr else not inside and streak >= cap
        if valid <= t and not (b and force):
            if log.begin and valid > log.begin:
                delay = t-valid
                ram.append(delay+cpu_time)
                if log.task:
                    side = int(valid % P >= length)
                    counts[side] += 1
                    maxima[side] = max(maxima[side], delay+cpu_time)
                wait += delay
                worst = max(worst, delay)
                if valid % P < length:
                    max_in = max(max_in, delay+cpu_time)
            streak = streak+1 if rr or (b and not inside) else 0
            t += cpu_time
            try:
                valid = driver.send(t)
            except StopIteration:
                check(log.end > log.begin, "no closing MARK")
                stop = log.end
                valid = stop
            continue
        if not b:
            t = min(ready, valid)
            if not rr:
                streak = 0
            continue
        if first is None:
            first = t
        end = t+cost[b]
        if log.begin and end >= log.begin:
            if t >= log.begin:
                fragments += 1
                hist[b] += 1
            if direction:
                written += b if t >= log.begin and end < stop else in_range(t, b, h, log.begin, stop)
            else:
                reads += b if t >= log.begin and end < stop else read_in_range(
                    t, b, h, w, log.begin, stop)
        if quota < 10**9:
            credits[direction] -= b
        left -= b
        if left == 0:
            # Only the registered engine changes direction. Fragments
            # within the same original burst allow same-edge handoff.
            ready = end+1+(gap if direction else 0)
            left = 16
            direction ^= 1
        t = end
        streak = 0
    check(log.interrupts == N+1 and log.end > log.begin, "incomplete driver")
    times = sorted(finish-(j+1)*P for j, finish in enumerate(log.finishes)
                   if finish <= (N+1)*P)
    check(times and min(times) >= 0 and first is not None, "no job or DMA progress")
    return dict(first_ar_minus_E=first-P, cycles=log.end-log.begin,
                completed=len(times), job_p99=times[(99*len(times)-1)//100],
                job_max=times[-1], cpu_wait=wait, max_wait=worst, max_in_latency=max_in,
                r_beats=reads, w_beats=written,
                thr=f"{(reads+written)/(log.end-log.begin):.10f}",
                task_in=counts[0], task_out=counts[1],
                task_max_in=maxima[0] or "NA", task_max_out=maxima[1] or "NA",
                ram_p99=sorted(ram)[(99*len(ram)-1)//100],
                w_bytes=4*written, write_B_per_cycle=f"{4*written/(log.end-log.begin):.8f}",
                fragments=fragments, **{f"b{n}": hist[n] for n in (1, 2, 4, 8, 16)},
                times=times)


def inputs():
    grid = json.loads(GRID.read_text())
    planned = validate(grid)
    cfg = json.loads((frozen()/"calibration.json").read_text())["points"]
    loop_rows = [r for r in read(frozen()/"phase.csv") if r["point"] == "loop"]
    initial = align(loop_rows, cfg["loop"]["settings"])
    data = defaultdict(list)
    for r in read(frozen()/"cpu-profile.csv"):
        data[int(r["H"]), int(r["w"])].append(r)
    traces = {key: profile(rows, *key) for key, rows in data.items()}
    return planned, cfg, initial, traces


def key(r, c, initial):
    policy = r["config"]
    offset = r["offset_slot"]
    if offset == "v1_boundary":
        offset = c["offsets"][-1]
    lead = c["A"]+r["lead_delta"] if policy == "v2s" else 0
    q = r["budget_r"]
    check(q == r["budget_w"] and r["P"] == P and r["WIN_START"] == 0, "unsupported grid")
    quota = 10**9 if q is None or policy in ("v0", "v1") else q//4
    loop = r["bg"] == "loop"
    return (policy, r["H"], r["w"], r["WIN_LEN"], r["LAT_MAX"] if policy in ("v3", "v2s") else 0,
            r["G"] if policy == "v3" else 0, r["GAP"], offset, r["cpu_run_max"], quota,
            lead, c["L_isr"] if lead else 0, loop, initial if loop else 0)


def init_worker(traces):
    global profiles
    profiles = traces


def worker(k):
    return engine(profiles[k[1], k[2]], *k)


def sweep(jobs, primary=False):
    planned, cfg, initial, traces = inputs()
    if primary:
        planned = [r for r in planned if r["point"] == "h2-win2048-lat6"]
    keys = [key(r, cfg[r["point"]], initial) for r in planned]
    unique = list(dict.fromkeys(keys))
    print(f"{len(keys)} runs, {len(unique)} distinct schedules", flush=True)
    cache = {}
    with ProcessPoolExecutor(jobs, initializer=init_worker, initargs=(traces,)) as pool:
        for i, (k, result) in enumerate(zip(unique, pool.map(worker, unique)), 1):
            cache[k] = result
            if i % 100 == 0:
                print(f"Simulated {i}/{len(unique)} schedules", flush=True)
    rows = []
    for r, k in zip(planned, keys):
        result = cache[k].copy()
        times = result.pop("times")
        d = 3*cfg[r["point"]]["idle_job_cycles"]//2
        misses = N-sum(t <= d for t in times)
        rows.append(dict(**r, offset=k[7], lead=k[10] or "", deadline=d, misses=misses,
                         fit="FIT" if d <= r["WIN_LEN"] else "INFEASIBLE_CPU", **result))
    return rows


def explore(rows, folder):
    """Post-hoc primary-point sensitivity. Never mix these with the grid."""
    cases = [r for r in rows if r["point"] == "h2-win2048-lat6" and r["config"] == "v3"]
    check(len(cases) == 4, "need four primary phases")
    _, cfg, initial, traces = inputs()
    data = []
    for limit in (3, 4, 5, 6):
        for r in cases:
            alt = dict(r, LAT_MAX=limit)
            k = key(alt, cfg[r["point"]], initial)
            stats = engine(traces[2, 0], *k)
            misses = N-sum(t <= r["deadline"] for t in stats.pop("times"))
            if limit == 6:
                check(all(stats[x] == r[x] for x in stats), "primary control drift")
            data.append(dict(limit=limit, offset=r["offset"], deadline=r["deadline"],
                             misses=misses, **stats))
        sample = data[-4:]
        rate = sum(float(x["write_B_per_cycle"]) for x in sample)/4
        print(f'Exploratory LAT_MAX={limit} worst_misses={max(x["misses"] for x in sample)} '
              f'worst_job={max(x["job_max"] for x in sample)} write_B_per_cycle={rate:.8f}')
    write(folder/"sensitivity.csv", data)


if __name__ == "__main__":
    from check_sweep import check_folder
    from dma_model import run as negative_control

    parser = argparse.ArgumentParser()
    parser.add_argument("--primary", action="store_true")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    check(args.jobs > 0, "jobs must be positive")
    folder = OUT/("primary" if args.primary else "all")
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("runs", "summary", "comparison", "sensitivity", "dma-only"):
        (folder/(name+".csv")).unlink(missing_ok=True)
    phase(frozen())
    negative_control(folder)
    check(list(read(folder/"dma-only.csv")) == list(read(REF/"model/dma-only.csv")),
          "DMA-only controls changed")
    rows = sweep(args.jobs, args.primary)
    write(folder/"runs.csv", rows)
    check_folder(folder, args.primary)
    explore(rows, folder)
