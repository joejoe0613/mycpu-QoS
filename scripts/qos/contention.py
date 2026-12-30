"""Shared-port model with optional WFI release anchors and RTL DMA timing."""
import csv
import json
from typing import NamedTuple

from dma_model import Fragment
from model import ROOT, SIZES, select_fragment, service_time


class Access(NamedTuple):
    valid: int
    grant: int
    response: int
    inside: bool


def simulate(config, cycles, gaps, *, h=2, w=0, period=4096, length=2048,
             limit=6, guard=0, quota=None, cap=8, gap=0, launch=0,
             releases=None, rtl_dma=False, driver=None):
    """Issue one CPU sequence. gaps[0] is first valid, then response-to-valid gaps.

    DMA repeats aligned 64 KiB copies. Strict quota is in beats per direction.
    V0 starts with CPU priority. Outside-window fairness counts consecutive
    CPU grants with eligible DMA, restarting after an in-window grant.
    """
    # A coroutine may issue a new absolute valid edge only after receiving
    # the preceding response. Hold that edge across all arbitration stalls.
    if driver is not None and (gaps or releases or not rtl_dma):
        raise ValueError("driver needs RTL timing and no static sequence")
    # A release replaces a sleep interval, never the preceding service time.
    # All other requests remain relative to their actual preceding response.
    releases = releases or {}
    if any(not 0 <= i < len(gaps) or t < 0 for i, t in releases.items()):
        raise ValueError("invalid release anchor")
    if rtl_dma and config not in ("v0", "v1"):
        raise ValueError("RTL handoffs only calibrated for whole bursts")
    strict = config == "v3" or config.startswith("v2q-")
    if config not in ("v0", "v1", "v3") and config not in {
            f"{kind}-{b}" for kind in ("v2", "v2q") for b in SIZES}:
        raise ValueError("unsupported configuration")
    if quota is not None and (quota < 0 or config.startswith("v2-")):
        raise ValueError("finite AXI-RT isolation is outside these fixtures")
    if (min(h, w, gap, launch, limit, guard, *gaps) < 0 or cap < 1 or
            cycles <= 0 or period <= 0 or not 0 <= length < period):
        raise ValueError("invalid timing")
    fixed = int(config.split("-")[1]) if "-" in config else 16
    cpu, dma = [], []
    t = run_length = offset = 0
    ready, remaining, direction = launch, 16, "R"
    last, epoch = "DMA", -1
    request = next(driver, None) if driver is not None else None
    if request is not None and request < 0:
        raise ValueError("negative request")
    while t < cycles:
        new_epoch, phase = divmod(t, period)
        if new_epoch != epoch:
            credit = dict.fromkeys("RW", quota if strict else None)
            epoch = new_epoch
        inside = phase < length
        b = 0
        if t >= ready:
            q = credit[direction]
            available = remaining if q is None else min(q, remaining)
            if config == "v3":
                slack = 0 if inside or not length else period - phase
                bound = limit if length else service_time(16, h, w)
                b = select_fragment(slack, available, remaining, h, w, bound, guard)
            else:
                b = min(fixed, remaining)
                if b > available:
                    b = 0
        valid = request
        if len(cpu) < len(gaps):
            previous = cpu[-1].response if cpu else 0
            i = len(cpu)
            valid = max(previous, releases[i]) if i in releases else previous + gaps[i]
        force_dma = last == "CPU" if config == "v0" else not inside and run_length >= cap
        if valid is not None and valid <= t and not (b and force_dma):
            end = t + service_time(1, h, w)
            cpu.append(Access(valid, t, end, valid % period < length))
            if driver is not None:
                try:
                    request = driver.send(end)
                except StopIteration:
                    request = None
                if request is not None and request < end:
                    raise ValueError("request before response")
            run_length = run_length + 1 if b and not inside else 0
            last, t = "CPU", end
        elif b:
            end = t + service_time(b, h, w)
            dma.append(Fragment(t, end, direction, offset + 16 - remaining, b))
            if credit[direction] is not None:
                credit[direction] -= b
            remaining -= b
            if remaining == 0:
                if direction == "W":
                    offset = (offset + 16) % 16384
                direction = "W" if direction == "R" else "R"
                # The registered DMA engine changes direction one edge after
                # RLAST/B. Its programmed gap applies only after B.
                pause = 1 + (gap if direction == "R" else 0) if rtl_dma else gap
                remaining, ready = 16, end + pause
            last, t, run_length = "DMA", end, 0
        else:
            if rtl_dma and t < ready:
                t = min(ready, valid if valid is not None else cycles)
            else:
                t += 1
            run_length = 0
    return cpu, dma


def run(folder):
    grid = json.loads((ROOT / "docs/qos/grid.json").read_text())
    p = grid["primary"]
    if p["WIN_START"] != 0:
        raise ValueError("fixtures assume zero window phase")
    period = p["P"]
    cycles = 2 * period
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "synthetic.csv").open("w", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow("fixture config cycles beats thr cpu_completed max_in max_out".split())
        for label, configs, quota in (
                ("unlimited", ("v0", "v1", "v2-4", "v3"), None),
                ("strict_10_beats", ("v2q-4", "v3"), 10)):
            for config in configs:
                cpu, dma = simulate(config, cycles, [1]+[7]*cycles, h=p["H"], w=p["w"],
                                    period=period, length=p["WIN_LEN"], limit=p["LAT_MAX"],
                                    guard=p["G"], cap=grid["CPU_RUN_MAX"], gap=p["GAP"],
                                    quota=quota)
                beats = sum(t < cycles for frag in dma for t in frag.payload(p["H"], p["w"]))
                done = [a for a in cpu if a.response < cycles]
                maxima = [max((a.response-a.valid for a in done if a.inside == flag),
                              default="") for flag in (True, False)]
                out.writerow([label, config, cycles, beats, f"{beats/cycles:.9f}",
                              len(done), *maxima])
    print(f"Wrote 6 synthetic cases to {folder / 'synthetic.csv'}")
