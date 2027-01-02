"""Check sampled AXI events, then export compact results and GTKWave views."""
from pathlib import Path
import csv
import re
import sys
import shutil

out = Path("build/qos/dma-integration")
stamp = Path(sys.argv[1]).stat().st_mtime_ns
paths = [p for p in Path(".").rglob("*.vcd")
         if "DmaIntegrationSpec" in p.parts and p.stat().st_mtime_ns >= stamp]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read_trace(name, pattern):
    found = [p for p in paths if pattern in str(p).lower()]
    require(len(found) == 1, f"Expected one fresh VCD for {name}, got {found}")
    stack, signals, ids, state, samples = [], {}, {}, {}, []
    scale = None
    with found[0].open() as f:
        for line in f:
            s = line.strip()
            if s.startswith("$timescale"):
                m = re.search(r"(\d+)\s*(fs|ps|ns|us)", s)
                scale = int(m[1]) * dict(fs=1e-6, ps=.001, ns=1, us=1000)[m[2]]
            elif s.startswith("$scope"):
                stack.append(s.split()[2])
            elif s.startswith("$upscope"):
                stack.pop()
            elif s.startswith("$var") and stack[-1:] == ["dut"]:
                _, _, _, ident, key, *tail = s.split()
                key = key.removeprefix("io_")
                ids[key] = ident
                signals[key] = ".".join(stack + [s.split()[4]]) + "".join(tail[:-1])
            elif s.startswith("#"):
                time = int(s[1:])
                prev = state.copy()
            elif s and s[0] in "01bBxXzZ":
                value, code = s[1:].split() if s[0] in "bB" else (s[0], s[1:])
                state[code] = value
                if (code == ids["clock"] and value == "1" and prev.get(code) == "0"
                        and prev.get(ids["reset"]) == "0"):
                    row = {k: int(prev[v], 2) for k, v in ids.items()
                           if v in prev and set(prev[v]) <= {"0", "1"}}
                    row["ns"] = round(time * scale, 6)
                    samples.append(row)
    require(samples, f"No rising edges in {name}")
    if name.startswith("v"):
        keys = ("clock start busy inWindow cpu_ar_valid cpuStart arValid awValid "
                "cpuRun forced dmaStart arFire rFire awFire wFire bFire done err")
    elif name in ("copy", "handoff"):
        keys = ("clock start busy arFire arAddr arLen rFire awFire awAddr awLen "
                "wFire bFire done irq err")
    else:
        keys = ("clock start repeatCopy stop busy arFire arAddr arLen rFire "
                "awFire wFire wStall bFire done irq err")
    with (out / f"{name}.gtkw").open("w") as f:
        for k in keys.split():
            fmt = "22" if k.endswith("Addr") else "24" if k.endswith(("Len", "Run")) else "28"
            f.write(f"@{fmt}\n{signals[k]}\n")
    shutil.copyfile(found[0], out / f"{name}.vcd")
    return samples


def check(name, pattern):
    rows = read_trace(name, pattern)
    start = [n for n, x in enumerate(rows) if x["start"]]
    require(len(start) == dict(handoff=1, copy=3, stop=2, v0=1, v1=1)[name], name + " starts")
    if name == "stop":
        invalid = rows[start[0]:start[1]]
        require(any(x["err"] for x in invalid) and not any(x["dmaStart"] for x in invalid),
                "Invalid descriptor caused traffic or no error")
    # Report one job per trace. Exclude setup, CPU readback and further jobs.
    a = start[1 if name == "stop" else 0]
    b = next(n for n in range(a+1,len(rows)) if not rows[n]["busy"])
    job = rows[a:b+1]
    count = lambda k: sum(x[k] for x in job)
    sizes = dict(handoff=[16,16,1], copy=[2,2,16,16,4], stop=[16,1,16], v0=[4], v1=[4])[name]
    for channel in ("ar","aw"):
        observed = [x[channel+"Len"]+1 for x in job if x[channel+"Fire"]]
        require(observed == sizes, f"{name} {channel} {observed}")
    require(count("rFire") == count("wFire") == sum(sizes) and count("bFire") == len(sizes),
            name + " beat count")
    require(not count("err") and any(x["done"] for x in job), name + " status")
    if name == "stop":
        require(any(x["stop"] and x["wStall"] for x in job) and not job[-1]["done"],
                "Expected stop in stalled W and no second completion")
    if name == "handoff":
        edges = lambda key: [j for j, x in enumerate(job) if x[key]]
        ar, aw, r, w, resp = map(edges, ("arFire", "awFire", "rFire", "wFire", "bFire"))
        require(aw == [r[15], r[31], r[32]] == [w[0], w[16], w[32]], "RLAST to AW/W")
        require(resp[:-1] == ar[1:], "B to AR")
        require(resp[-1] - ar[0] == 66, "Unexpected bubbles at H=0")
        print(f"PASS handoff AW/W ns {[job[j]['ns'] for j in aw]}, "
              f"B/AR ns {[job[j]['ns'] for j in ar[1:]]}, 66 cycles")
    require(count("forced") == (2 if name == "v1" else 0), name + " forced")
    if name == "v1":
        require(sum(x["cpuStart"] and x["inWindow"] and x["arValid"] for x in job) == 3,
                "Expected three competing CPU starts inside window")
        require(all(not x["inWindow"] and x["cpuRun"] == 8 for x in job if x["forced"]),
                "V1 cap/window mismatch")
    print(f"PASS {name} {job[0]['ns']:g}..{job[-1]['ns']:g} ns, beats {sizes}, "
          f"forced edges {[x['ns'] for x in job if x['forced']]}")
    return [name,b-a,count("cpuStart"),count("dmaStart"),count("forced"),
            count("rFire"),count("wFire"),count("bFire"),count("wStall")]


out.mkdir(parents=True, exist_ok=True)
results = [check(k,v) for k,v in (("handoff","handoff-on-both"),("copy","copy-rows"),("stop","reject-overlap"),
                                 ("v0","reads-in-v0"),("v1","reads-in-v1"))]
with (out/"dma-integration.csv").open("w", newline="") as f:
    writer = csv.writer(f, lineterminator="\n")
    writer.writerow("case cycles cpu_starts dma_starts forced r_beats w_beats b_responses w_stalls".split())
    writer.writerows(results)
