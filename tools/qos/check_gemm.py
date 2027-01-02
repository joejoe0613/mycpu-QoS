# SPDX-License-Identifier: MIT
"""Verify two ordered GEMM regions on each real T5 policy."""
import re
import sys
from pathlib import Path
from parse_marks import parse

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/qos"))
from counters import FIELDS
from parse import write

OUT = ROOT / "build/qos/gemm"
COUNTS = re.compile("QOS_COUNTS " + " ".join(k + r"= *(\d+)" for k in FIELDS))


N, T = 64, 16
MASK = (1 << 32) - 1
# Two inputs per (i,j,k), one output per (i,j). Each row is 64-byte aligned.
TILES = (N//T)**2 * (2*(N//T) + 1)
BURSTS = TILES * T
BEATS = BURSTS * T


def oracle():
    x = 1
    values = []
    for _ in range(2*N*N):
        x = (1664525*x + 1013904223) & MASK
        values.append(x)
    a, b = values[:N*N], values[N*N:]
    return [sum(a[i*N+k] * b[k*N+j] for k in range(N)) & MASK
            for i in range(N) for j in range(N)]


CELLS = oracle()
CHECKSUM = sum(CELLS) & MASK


def verify(policy, marks, stdout, stderr):
    rows = parse(marks, stdout, "qos-gemm", policy)
    counts = [s for s in stdout.splitlines() + stderr.splitlines() if "QOS_COUNTS" in s]
    if len(rows) != 2 or len(counts) != 2:
        raise ValueError("expected two MARK pairs and two counter snapshots")
    lines = [s for s in stdout.splitlines() if not s.startswith("QOS_COUNTS ")]
    expected = (ROOT / "software/programs/qos-gemm/expected.txt").read_text().splitlines()
    for mode, (row, line) in enumerate(zip(rows, counts)):
        match = COUNTS.fullmatch(line)
        if not match or not lines or not lines.pop(0).startswith("perf: hpm "):
            raise ValueError(f"bad report for {policy} mode {mode}")
        hw = dict(zip(FIELDS, map(int, match.groups())))
        targets = dict(cycles=row["mark_cycles"], dma_starts=2*BURSTS, r_beats=BEATS,
                       w_beats=BEATS, w_bytes=4*BEATS, b=BURSTS)
        if policy == "v0":
            targets["forced"] = 0
        if not hw["cpu_starts"] or any(hw[k] != v for k, v in targets.items()):
            raise ValueError(f"{policy} mode {mode}: inconsistent counters {hw}")
        for i in range(N):
            for j in range(N):
                want = f"perf: cell {mode} {i} {j} {CELLS[i*N+j]}"
                if not lines or lines.pop(0) != want:
                    raise ValueError(f"{policy}: missing or incorrect {want}")
        if not lines or lines.pop(0) != f"perf: gemm mode={mode} checksum={CHECKSUM}":
            raise ValueError(f"{policy}: checksum mismatch in mode {mode}")
        row.update(checksum=CHECKSUM, cells=N*N, mode=("serial", "prefetch")[mode], **hw)
    if lines != expected or expected != [f"checksum={CHECKSUM}"]:
        raise ValueError(f"{policy}: guard check or console mismatch")
    return rows


if __name__ == "__main__":
    target = OUT / "gemm.csv"
    target.unlink(missing_ok=True)
    results = []
    for p in ("v0", "v1"):
        data = [(OUT / f"{p}.{ext}").read_text() for ext in ("marks", "stdout", "stderr")]
        for result in verify(p, *data):
            results.append(result)
            print(f"PASS {p} {result['mode']} cells={N*N} checksum={CHECKSUM} cycles={result['cycles']} "
                  f"cpu_wait={result['cpu_wait']} dma_wait={result['dma_wait']}")
    write(target, results)
