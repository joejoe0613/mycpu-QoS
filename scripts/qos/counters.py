# SPDX-License-Identifier: MIT
"""Decode one MARK pair. Compare replay output to the local 3G-3B run."""
import argparse
from pathlib import Path
from parse import match, write

FIELDS = "cycles cpu_starts dma_starts forced cpu_wait dma_wait r_beats w_beats w_bytes b".split()


def check(stem, ref):
    def read(root, suffix):
        return (root / (stem.name + suffix)).read_bytes()

    raw = read(stem.parent, ".stdout")
    lines = raw.splitlines(keepends=True)
    # CIRCT emits $fwrite to stderr. Accept a stdout report from older
    # backends too, but never accept two reports across the two streams.
    err = read(stem.parent, ".stderr").splitlines(keepends=True)
    logs = [s for s in lines + err if s.startswith(b"QOS_COUNTS ")]
    if len(logs) != 1:
        raise ValueError(f"{stem}: expected one counter report, got {len(logs)}")
    if logs[0] in lines:
        lines.remove(logs[0])
    marks = read(stem.parent, ".marks")
    if marks != read(ref, ".marks") or b"".join(lines) != read(ref, ".stdout"):
        raise ValueError(f"{stem}: replay differs from contention run")
    return decode(stem, marks, logs[0])


def decode(stem, marks, report):
    a, b, end = marks.decode().splitlines()
    start, _ = match(r"mark cycle=(\d+) instret=(\d+)", a)
    stop, _ = match(r"mark cycle=(\d+) instret=(\d+)", b)
    total, _ = match(r"end cycles=(\d+) instret=(\d+) exit=0", end)
    pattern = "QOS_COUNTS " + " ".join(k + r"= *(\d+)" for k in FIELDS)
    vals = match(pattern, report.decode().strip())
    n, cpu, dma, forced, cw, dw, r, w, wb, resp = vals
    if not (0 < start < stop < total and stop-start == n and 0 < cpu <= n
            and cpu+dma <= n and forced <= dma and max(cw, dw, r, w, resp) <= n):
        raise ValueError("invalid MARK duration or event bounds")
    if stem.name.startswith("v0-") and forced:
        raise ValueError("unexpected V0 forced grant")
    if "-idle-" in stem.name:
        if any((dma, forced, dw, r, w, wb, resp)):
            raise ValueError("DMA traffic while idle")
    elif min(dma, r, w, resp) == 0 or wb != 4*w:
        raise ValueError("expected full-word streaming DMA")
    print(f"PASS {stem.name} cycles={n} cpu_wait={cw} dma_wait={dw} w_bytes={wb}")
    return dict(case=stem.name, **dict(zip(FIELDS, vals)),
                read_bytes=4*r, write_B_per_cycle=f"{wb/n:.8f}",
                traffic_B_per_cycle=f"{(4*r+wb)/n:.8f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ref", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("cases", nargs="+")
    args = parser.parse_args()
    rows = [check(args.out / case, args.ref) for case in args.cases]
    write(args.out / "counters.csv", rows)
