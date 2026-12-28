"""Task 3C. Cross-check all RAM/port timing keys and prepare GTKWave views."""
import argparse
import csv
from itertools import product
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/qos/port"
RESULTS = ROOT / "results/qos/verify"
HEADER = "H,w,pair,B,expected_cycle,observed_cycle,idle_cycles".split(",")


def timing(path):
    needed = set(product((0, 1, 2, 4, 15), (0, 1), ("WW", "WR", "RR", "RW"), range(1, 17)))
    rows = {}
    with path.open(newline="") as f:
        reader = csv.reader(f)
        if next(reader) != HEADER:
            raise ValueError(f"{path}: wrong header")
        for line, row in enumerate(reader, 2):
            h, w, pair, b, exp, obs, idle = row
            key = (int(h), int(w), pair, int(b))
            target = int(h) + int(b) * (1 + int(w))
            if key not in needed or list(map(int, (exp, obs, idle))) != [target, target, 0]:
                raise ValueError(f"{path}:{line}: unexpected timing or duplicate {row}")
            rows[key] = int(obs)
            needed.remove(key)
    if needed:
        raise ValueError(f"{path}: missing {len(needed)} cases")
    return rows


def view(name, path):
    common = "clock io_inWindow io_cpuStart io_dmaStart io_cpuRun io_forced"
    reads = ("io_cpu_ar_valid io_cpu_ar_ready io_dma_ar_valid io_dma_ar_ready "
             "io_cpu_r_valid io_cpu_r_bits_data io_dma_r_valid io_dma_r_bits_data")
    stall = ("io_dma_r_valid io_dma_r_ready io_dma_r_bits_last io_dma_r_bits_data "
             "io_cpu_aw_valid io_cpu_aw_ready io_cpu_w_valid io_cpu_w_ready "
             "io_cpu_b_valid io_cpu_b_ready io_dma_ar_valid io_dma_ar_ready")
    keys = (("clock io_inWindow io_cpuStart io_dmaStart " + stall)
            if name == "stall" else (common + " " + reads)).split()
    stack, wires, samples, state = [], {}, [], {}
    scope = None
    with path.open() as f:
        for line in f:
            s = line.strip()
            if s.startswith("$timescale"):
                m = re.search(r"(\d+)\s*(fs|ps|ns|us)", s)
                scale = int(m[1]) * dict(fs=1e-6, ps=.001, ns=1, us=1000)[m[2]]
            elif s.startswith("$scope"):
                stack.append(s.split()[2])
            elif s.startswith("$upscope"):
                stack.pop()
            elif s.startswith("$var") and stack[-1] == "dut":
                _, _, width, code, key, *tail = s.split()
                if key in keys or key == "reset":
                    scope = ".".join(stack)
                    wires[key] = (code, key + "".join(tail[:-1]))
            elif s.startswith("#"):
                time = int(s[1:])
                before = state.copy()
            elif s and s[0] in "01bBxXzZ":
                val, code = s[1:].split() if s[0] in "bB" else (s[0], s[1:])
                state[code] = val
                if code == wires["clock"][0] and val == "1" and before.get(wires["reset"][0]) == "0":
                    samples.append([f"{time*scale:g}"] + [before.get(wires[k][0], "x") for k in keys[1:]])
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, OUT / f"{name}.vcd")
    with (OUT / f"{name}.gtkw").open("w") as f:
        for key in keys:
            flag = "24" if key == "io_cpuRun" else ("22" if key.endswith("data") else "28")
            f.write(f"@{flag}\n{scope}.{wires[key][1]}\n")
    with (OUT / f"{name}.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["time_ns"] + keys[1:])
        for row in samples:
            readable = list(row)
            for i, k in enumerate(keys[1:], 1):
                if set(row[i]) <= {"0", "1"}:
                    if k == "io_cpuRun":
                        readable[i] = str(int(row[i], 2))
                    elif k.endswith("data"):
                        readable[i] = f"0x{int(row[i], 2):08X}"
            writer.writerow(readable)
    if name != "stall":
        ties = [row for row in samples if row[6] == row[8] == "1"]
        grants = "".join({("1","0"): "C", ("0","1"): "D"}.get(tuple(row[2:4]), "?") for row in ties)
        expected = "CD"*15 if name == "v0" else "C"*8+"D"+"C"*20+"D"
        if grants != expected:
            raise ValueError(f"{name}: unexpected contested grants {grants}")
        forced = [row[0] for row in ties if row[5] == "1"]
        print(f"{name}: {grants} at {ties[0][0]}..{ties[-1][0]} ns, forced edges {forced}")
    else:
        trace = [dict(zip(keys[1:], row[1:]), ns=row[0]) for row in samples]
        for channel, new_owner in (("dma_r", "cpu"), ("cpu_b", "dma")):
            waiting = [i for i, row in enumerate(trace) if
                       row[f"io_{channel}_valid"] == "1" and row[f"io_{channel}_ready"] == "0"]
            if len(waiting) != 3 or waiting[-1] - waiting[0] != 2:
                raise ValueError(f"{channel}: expected three stalled edges")
            end = trace[waiting[-1] + 1]
            if any(trace[i][f"io_{new_owner}Start"] != "0" for i in waiting) or not (
                    end[f"io_{new_owner}Start"] == end[f"io_{channel}_valid"] ==
                    end[f"io_{channel}_ready"] == "1"):
                raise ValueError(f"{channel}: wrong handoff")
            print(f"{channel}: three stalls, handoff at {end['ns']} ns")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--waves", nargs=3, type=Path, metavar=("V0", "V1", "STALL"))
    args = parser.parse_args()
    ref = timing(RESULTS / "timing-ram.csv")
    got = timing(RESULTS / "timing-port.csv")
    if got != ref:
        raise ValueError("port / RAM mismatch")
    print("PASS 640/640 matching RAM and V1 port timing cases, zero idle cycles")
    if args.waves:
        for name, path in zip(("v0", "v1", "stall"), args.waves):
            view(name, path)
