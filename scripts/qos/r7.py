# SPDX-License-Identifier: MIT
"""Refresh post-handoff measurements without refitting the Task 2 model."""
import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

import phase
from check_regression import REF, read, phase as validate_phase
from grid import GRID, ROOT, check, points
from parse import N, P, write
from task2_inputs import BASE, frozen

OUT = phase.OUT / "r7"
DEST = REF / "verify/r7"
FILES = ("calibration.json", "phase.csv", "cpu-profile.csv")
EXTRA = ("changes.csv", "timing.csv", "boundary-search.csv", "manifest.json")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source():
    # Include uncommitted source edits. A doc-only commit can reuse a run.
    paths = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others",
        "--exclude-standard", "--", "5-soc", "common", "1-single-cycle", "2-rv32im", "3-csr-trap",
        "4-pipeline", "sim", "software",
        "build.sbt", "project", "scripts", "tools/qos/run_r7.sh", "docs/qos/grid.json"], cwd=ROOT)
    h = hashlib.sha256()
    for path in sorted(filter(None, paths.decode().split("\0"))):
        h.update((path+"\0"+digest(ROOT/path)).encode())
    return h.hexdigest()


def measure(resume):
    gcc = subprocess.check_output(["make", "-s", "--no-print-directory", "-C", "software",
        "PLATFORM=mycpu", "ARCH=rv32im_zicsr",
        "--eval=r7-cc: ; @$(CC) --version", "r7-cc"], text=True).splitlines()[0]
    key = dict(source=source(), compiler=gcc,
               verilator=subprocess.check_output(["verilator", "--version"], text=True).strip())
    (OUT/"manifest.json").unlink(missing_ok=True)

    def sample(folder, p, g, collect):
        cache = folder/"point.json"
        if resume and cache.exists():
            data = json.loads(cache.read_text())
            if (data["key"] == key and data["collect"] == collect and
                    all((folder/k).is_file() and digest(folder/k) == v
                        for k, v in data["files"].items())):
                print("REUSE", folder.name, flush=True)
                return data["rows"], data["info"]
        cache.unlink(missing_ok=True)
        rows, info = phase.calibrate(folder, p, g, collect)
        files = ["search.csv"] + (["v1-idle-wfi.access.csv", "v1-idle-wfi.marks"] if collect else [])
        for r in rows:
            suffix = "idle-wfi" if r["offset"] == "idle" else f'stream-{r["offset"]}'
            files.append(f'{r["policy"]}-{suffix}.isr.csv')
        tmp = cache.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(key=key, collect=collect, rows=rows, info=info,
            files={k: digest(folder/k) for k in files})))
        tmp.replace(cache)
        return rows, info

    phase.run(True, sample=sample, destination=OUT)
    check(source() == key["source"], "sources changed during calibration")
    validate_phase(OUT)
    validate_profile(OUT)
    compare(OUT)
    log = []
    for name, cfg in json.loads((OUT/"calibration.json").read_text())["points"].items():
        trials = list(read(OUT/name/"search.csv"))
        expected = list(phase.candidates(cfg["offsets"][:3]))[:cfg["trials"]]
        check([int(r["offset"]) for r in trials] == expected and
              not any(r["boundary"] for r in trials[:-1]) and
              trials[-1] == {k: str(v) for k,v in cfg["boundary"].items()}, name+" search")
        log.extend(trials)
    write(OUT/"boundary-search.csv", log)
    for r in read(OUT/"phase.csv"):
        suffix = "idle-wfi" if r["offset"] == "idle" else "stream-"+r["offset"]
        samples = list(read(OUT/r["point"]/(r["policy"]+"-"+suffix+".isr.csv")))
        validate_isr(r, samples)
    key.update(commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
               baseline=BASE, samples=N*430,
               files={k: digest(OUT/k) for k in FILES+EXTRA[:-1]})
    (OUT/"manifest.json").write_text(json.dumps(key, indent=2)+"\n")
    print("PASS 430 MARK pairs, 86000 interrupt samples and 43 boundary searches")


def validate_isr(row, samples):
    check(len(samples) == N, "ISR sample count")
    for j, r in enumerate(samples):
        irq = int(row["epoch"])+j*P
        check(int(r["job"]) == j and int(r["irq"]) == irq and
              0 <= int(r["store"])-irq == int(r["latency"]) < P, "ISR timing")
    check(max(int(r["latency"]) for r in samples) == int(row["isr_max"]), "ISR maximum")


def validate_profile(folder):
    jobs = {}
    for r in read(folder/"phase.csv"):
        if r["offset"] == "idle":
            k = int(r["H"]), int(r["w"])
            check(jobs.setdefault(k, r["idle_max"]) == r["idle_max"], "idle job time drift")
    for r in read(folder/"cpu-profile.csv"):
        k = int(r["H"]), int(r["w"])
        d = int(jobs[k])
        check(int(r["idle_job_cycles"]) == d and int(r["D"]) == 3*d//2, "profile deadline")
        check(int(r["latency"]) == 1+sum(k), "idle service latency")


def compare(folder):
    grid = json.loads(GRID.read_text())
    def index(path):
        cfg = json.loads((path/"calibration.json").read_text())["points"]
        records = {}
        for r in read(path/"phase.csv"):
            name = r["point"]
            idle = r["offset"] == "idle"
            slot = "idle" if idle else str(cfg[name]["offsets"].index(int(r["offset"])))
            check(int(r["deadline"]) == 3*int(r["idle_max"])//2 and
                  0 <= int(r["misses"]) <= N and 0 <= int(r["isr_max"]) < P, name+" metrics")
            if idle:
                check(float(r["write_B_per_cycle"]) == 0 and int(r["cpu_wait"]) == 0,
                      name+" idle traffic")
            else:
                check(int(r["start"]) == int(r["epoch"])-P+int(r["offset"]) and
                      int(r["first_ar"]) > int(r["start"]) and
                      0 < float(r["write_B_per_cycle"]) <= 4, name+" launch")
            records[name, r["policy"], slot] = r
        return cfg, records

    old, before = index(frozen())
    new, after = index(folder)
    check(before.keys() == after.keys() and len(after) == 430, "unpaired rows")
    timing, changes = [], []
    for name, p in points(grid):
        a, b = old[name], new[name]
        row = dict(point=name, H=p["H"], w=p["w"], boundary=b["offsets"][-1],
                   D=3*b["idle_job_cycles"]//2)
        for k in ("idle_job_cycles", "idle_L_isr", "L_isr", "A"):
            row["old_"+k], row[k] = a[k], b[k]
        timing.append(row)
    for (name, policy, slot), r in after.items():
        base = before[name,policy,slot]
        same = base["offset"] == r["offset"]
        row = dict(point=name, policy=policy, slot=slot, old_offset=base["offset"],
                   offset=r["offset"], same_offset=int(same))
        for k in ("cpu_wait","job_p99","misses","isr_max","write_B_per_cycle"):
            row["old_"+k], row[k] = base[k], r[k]
            row["delta_"+k] = (round(float(r[k])-float(base[k]), 8) if same else "")
        changes.append(row)
    write(folder/"timing.csv", timing)
    write(folder/"changes.csv", changes)
    print("PASS 43 timing rows and 430 comparisons. Unmatched launch offsets:",
          sum(not r["same_offset"] for r in changes))


def publish():
    manifest = json.loads((OUT/"manifest.json").read_text())
    check(manifest["source"] == source() and manifest["baseline"] == BASE and
          manifest["files"] == {k: digest(OUT/k) for k in FILES+EXTRA[:-1]},
          "stale measurements or altered output")
    validate_phase(OUT)
    pairs = [(OUT/k, (GRID.parent if k.endswith(".json") else REF)/k) for k in FILES]
    pairs += [(OUT/k, DEST/k) for k in EXTRA]
    for src, dst in pairs:
        if dst.exists() and digest(src) != digest(dst):
            check(subprocess.run(["git","diff","--quiet","HEAD","--",str(dst)]).returncode == 0
                  and subprocess.run(["git","ls-files","--error-unmatch",str(dst)],
                                     stdout=subprocess.DEVNULL).returncode == 0,
                  f"pending changes in {dst}")
    for src, dst in pairs:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=dst.parent, delete=False) as f:
            f.write(src.read_bytes())
        os.chmod(f.name, 0o644)
        os.replace(f.name, dst)
    validate_phase()
    print("PASS published calibration, profiles and R7 evidence. Review git diff before committing.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("measure", "resume", "publish"))
    action = parser.parse_args().action
    if action == "publish":
        publish()
    else:
        measure(action == "resume")
