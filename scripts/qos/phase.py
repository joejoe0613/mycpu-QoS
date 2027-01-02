# SPDX-License-Identifier: MIT
"""Phase calibration for the current whole-burst V0/V1 implementations."""
import argparse
import csv
import json
import subprocess as sp
import tempfile
from contextlib import redirect_stdout
from functools import lru_cache
from io import StringIO
from pathlib import Path

from access import profile
from counters import decode
from cross_validate import check_dma
from grid import GRID, ROOT, points, validate
from parse import N, P, parse, snapshots, write

OUT = ROOT/"build/qos/phase"


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def events(lines, epoch, offset):
    irq, stores, starts, addr = [], [], [], []
    for line in lines:
        if not line.startswith("PHASE "):
            continue
        _, kind, *fields = line.split()
        nums = list(map(int, fields))
        if kind == "addr":
            t, read, address, length = nums
            require(read in (0, 1) and length == 15, "unexpected address event")
            addr.append((t, "AR" if read else "AW", address, length))
        elif kind == "store":
            t, value = nums
            require(value == 1, "unexpected LEN_LIMIT")
            stores.append(t)
        elif kind in ("start", "irq"):
            t, = nums
            (starts if kind == "start" else irq).append(t)
        else:
            raise ValueError("unknown phase event")
    require(irq == [epoch+i*P for i in range(N+1)], "MTIP schedule mismatch")
    require(len(stores) == len(irq), "missing or extra LEN_LIMIT store")
    samples = []
    for i, (a, b) in enumerate(zip(irq, stores)):
        require(0 <= b-a < P, "store outside timer interval")
        if i < N:  # closing interrupt stops DMA and releases no job
            samples.append(dict(job=i, irq=a, store=b, latency=b-a))
    if offset is None:
        require(not starts and not addr, "DMA events in idle run")
    else:
        require(starts == [epoch-P+offset], "scheduled START mismatch")
        require(addr and addr[0][0] > starts[0] and addr[0][1] == "AR", "missing first AR")
        require(all(x[0] < y[0] for x, y in zip(addr, addr[1:])), "address order")
    hit = next((x for x in addr if x[0] == epoch-1), None)
    return samples, addr, hit


def candidates(fixed):
    return (k for k in range(P-1, -1, -1) if k not in fixed)


@lru_cache(None)
def model(policy, h, w):
    args = ["make", "-C", "5-soc", f"BUILD={ROOT}/build", "VARIANT=Forward",
            "ARCH=rv32im_zicsr", f"QOS={policy}", f"TXN_OVERHEAD={h}", "QOS_LOG=3",
            f"RAM_WAIT={w}", "SYNC_READ=1", "TICK_DIVISOR=1"]
    sp.run(args+["verilator"], check=True)
    return sp.check_output(args+["-s","--no-print-directory",
        "--eval=phase-model: ; @echo $(OUT)/Vsim", "phase-model"], text=True).strip()


def firmware(p, offset, idle):
    pct = p["budget_pct"]
    flags = dict(PHASE_OFFSET=offset or 0, PHASE_LEN=p["WIN_LEN"], PHASE_LAT=p["LAT_MAX"],
                 PHASE_GAP=p["GAP"], PHASE_GUARD=p["G"], PHASE_BUDGET=P*4*(pct or 0)//100,
                 IDLE_TICKS=idle, LOOP_BG=int(bool(idle) and p["bg"] == "loop"))
    build = OUT/"sw-build"
    args = ["make","-s","--no-print-directory","-C","software",f"BUILD={build}",
            "PLATFORM=mycpu","ARCH=rv32im_zicsr",
            "CFLAGS_qos-periodic="+" ".join(f"-D{k}={v}" for k,v in flags.items())]
    sp.run(args+["qos-periodic"], check=True)
    return build/"sw/mycpu/rv32im_zicsr/qos-periodic.elf", args


def capture(stem, cmd, elf, args):
    # Reuse the idle ELF for the CPU gap profile. Keep only decoded records.
    marks = stem.with_suffix(".marks").read_bytes()
    start, stop = [int(s.split()[1].split("=")[1]) for s in marks.decode().splitlines()[:2]]
    nm = sp.check_output(args+["--eval=phase-nm: ; @echo $(NM)", "phase-nm"], text=True).strip()
    stem.with_suffix(".nm").write_bytes(sp.check_output([nm,"-S",elf]))
    with tempfile.TemporaryDirectory(dir=OUT) as work:
        obs, replay = Path(work)/"idle.obs", Path(work)/"replay.marks"
        result = sp.run(cmd+[f"+mark-log={replay}", f"+obs-trace={obs}", "+obs-task=T5",
                       "+obs-variant=Forward-phase", f"+obs-start={start-2}",
                       f"+obs-cycles={stop-start+3}"], capture_output=True, check=True)
        require(replay.read_bytes() == marks and result.stdout == stem.with_suffix(".raw").read_bytes(),
                "idle observation changed replay")
        profile(stem, obs, elf)


def check_marks(stem, hw):
    snapshot, = snapshots(stem)
    for key in snapshot.keys() - {"begin", "end"}:
        field = "cycles" if key == "cycle" else key
        require(snapshot[key] == hw[field], f"{stem}: MARK mismatch {field}")


def measure(folder, p, policy, offset=None, idle=0, collect=False):
    h, w = p["H"], p["w"]
    stem = folder/(policy+"-idle-wfi" if offset is None else f"{policy}-stream-{offset}")
    print("Running", stem.relative_to(OUT), flush=True)
    exe = model(policy, h, w)
    elf, args = firmware(p, offset, idle)
    cmd = [exe, f"+elf={elf}", "+max-cycles=8192000"]
    marks = stem.with_suffix(".marks")
    counters = stem.with_suffix(".counters")
    for path in (marks, counters):
        path.unlink(missing_ok=True)
    result = sp.run(cmd+[f"+mark-log={marks}", f"+qos-counters={counters}"], stdin=sp.DEVNULL, capture_output=True)
    stem.with_suffix(".raw").write_bytes(result.stdout)
    stem.with_suffix(".stderr").write_bytes(result.stderr)
    require(result.returncode == 0, f"{stem}: simulator exit {result.returncode}, inspect .raw/.stderr")
    raw = result.stdout.splitlines(keepends=True)
    lines = raw + result.stderr.splitlines(keepends=True)
    tags = (b"PHASE ", b"QOS_COUNTS ")
    stem.with_suffix(".stdout").write_bytes(b"".join(s for s in raw if not s.startswith(tags)))
    reports = [s for s in lines if s.startswith(tags[1])]
    require(len(reports) == 1, f"{stem}: expected one hardware report")
    cal = folder/f"{policy}-idle-wfi.summary.csv" if idle else None
    with redirect_stdout(StringIO()):
        parse(stem, policy, h, p["bg"] if idle else "wfi", cal, phase=True, w=w)
        hw = decode(stem, marks.read_bytes(), reports[0])
    check_marks(stem, hw)
    check_dma(hw)
    with stem.with_suffix(".summary.csv").open() as f:
        s, = csv.DictReader(f)
    require(int(s["completed"]) == N and int(s["C"]) == hw["cycles"], "incomplete run")
    if idle:
        require(int(s["target_offset"]) == offset, "wrong firmware offset")
    with stem.with_suffix(".jobs.csv").open() as f:
        epoch = int(next(csv.DictReader(f))["release"])
    samples, addr, hit = events([x.decode() for x in lines if x.startswith(tags[0])], epoch, offset)
    write(stem.with_suffix(".isr.csv"), samples)
    if collect:
        capture(stem, cmd, elf, args)
    return dict(point=folder.name, policy=policy, H=h, w=w, bg=s["bg"], epoch=epoch,
                offset=offset if idle else "idle", start=epoch-P+offset if idle else "",
                first_ar=addr[0][0] if addr else "", boundary=hit[1] if hit else "",
                address=hex(hit[2]) if hit else "", edge=hit[0] if hit else "",
                beats=hit[3]+1 if hit else "", isr_max=max(x["latency"] for x in samples),
                idle_max=int(s["idle_max"]), deadline=int(s["D"]), misses=int(s["misses"]),
                job_p99=int(s["response_p99"]), cpu_wait=hw["cpu_wait"],
                write_B_per_cycle=hw["write_B_per_cycle"])


def calibrate(folder, p, g, collect):
    folder.mkdir(exist_ok=True)
    fixed = g["offsets"]["fixed_cycles"]
    idle = {v: measure(folder, p, v, collect=collect and v == "v1") for v in ("v1","v0")}
    baseline = idle["v1"]["idle_max"]
    require(idle["v0"]["idle_max"] == baseline, "idle durations disagree")
    attempts = []
    for off in candidates(fixed):
        boundary = measure(folder, p, "v1", off, baseline)
        attempts.append(boundary)
        write(folder/"search.csv", attempts)
        if boundary["boundary"]:
            break
    else:
        raise ValueError(f"{folder.name}: no 16-beat address accepted at E-1")
    offsets = fixed + [off]
    streams = [measure(folder, p, "v1", k, baseline) for k in fixed] + [boundary]
    other = [measure(folder, p, "v0", k, baseline) for k in offsets]
    worst = max(x["isr_max"] for x in streams)
    lead = p["H"] + 16*(1+p["w"]) + p["G"] + worst
    info = dict(settings=p, offsets=offsets, idle_job_cycles=baseline,
                idle_L_isr=idle["v1"]["isr_max"], L_isr=worst, A=lead,
                leads=[lead+x for x in g["v2s"]["lead_delta_cycles"]],
                boundary=boundary, trials=len(attempts))
    print(f"PASS {folder.name} offsets={offsets} E-1={boundary['edge']} "
          f"{boundary['boundary']} L_isr={worst} A={lead}", flush=True)
    return list(idle.values()) + streams + other, info


def run(full, *, sample=calibrate, destination=None):
    g = json.loads(GRID.read_text())
    validate(g)
    work = [(k,p) for k,p in points(g) if full or p == g["primary"]]
    require(len(work) == (43 if full else 1), "grid changed")
    output = destination or OUT/("all" if full else "primary")
    output.mkdir(parents=True, exist_ok=True)
    target = output/"calibration.json"
    summary = output/"phase.csv"
    cpu = output/"cpu-profile.csv"
    for path in (target, summary, cpu):
        path.unlink(missing_ok=True)
    data, rows, profiles = {}, [], set()
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        with (Path(tmp)/cpu.name).open("w", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(["H","w","index","job","kind","op","issue_from_mark","gap","latency",
                             "idle_job_cycles","D"])
            for name,p in work:
                key = p["H"],p["w"]
                folder = output/name
                result, data[name] = sample(folder, p, g, key not in profiles)
                rows.extend(result)
                if key not in profiles:
                    profiles.add(key)
                    start = int((folder/"v1-idle-wfi.marks").read_text().split()[1].split("=")[1])
                    with (folder/"v1-idle-wfi.access.csv").open() as src:
                        for j,r in enumerate(csv.DictReader(src)):
                            writer.writerow([*key,j,r["job"],r["kind"],r["op"],int(r["issue"])-start,
                                             r["gap"],r["latency"],data[name]["idle_job_cycles"],
                                             3*data[name]["idle_job_cycles"]//2])
        (Path(tmp)/cpu.name).replace(cpu)
    write(summary, rows)
    target.write_text(json.dumps(dict(schema=1, full=full, points=data), indent=2)+"\n")
    print(f"PASS {len(work)} points, {len(rows)} retained runs, {len(profiles)} idle profiles")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="run all 43 grid points")
    run(parser.parse_args().all)
