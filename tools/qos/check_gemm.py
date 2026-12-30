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


def oracle(i, j):
    return sum(((7*i + 3*k + 1) % 17) * ((5*k + 11*j + 2) % 19) for k in range(16))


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
        targets = dict(cycles=row["mark_cycles"], dma_starts=256, r_beats=1280,
                       w_beats=1280, w_bytes=5120, b=128)
        if policy == "v0":
            targets["forced"] = 0
        if not hw["cpu_starts"] or any(hw[k] != v for k, v in targets.items()):
            raise ValueError(f"{policy} mode {mode}: inconsistent counters {hw}")
        for i in range(16):
            for j in range(16):
                want = f"perf: cell {mode} {i} {j} {oracle(i,j)}"
                if not lines or lines.pop(0) != want:
                    raise ValueError(f"{policy}: missing or incorrect {want}")
        row.update(mode=("serial", "prefetch")[mode], **hw)
    if lines != expected:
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
            print(f"PASS {p} {result['mode']} cells=256 cycles={result['cycles']} "
                  f"cpu_wait={result['cpu_wait']} dma_wait={result['dma_wait']}")
    write(target, results)
