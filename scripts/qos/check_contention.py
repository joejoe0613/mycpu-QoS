"""Recheck the 3G-3B smoke matrix from raw logs before joining its summaries."""
import csv
import sys
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from parse import parse, write


def chart(path, rows):
    """Job P99 only. A separate marker on each bar shows that row's D."""
    import math
    values = [int(r["response_p99"] or 0) for r in rows]
    top = math.ceil(max(values + [int(r["D"]) for r in rows]) / 500) * 500
    scale = 530 / top
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1040" height="678" viewBox="0 0 1040 678">',
           '<rect width="1040" height="678" fill="#fafcfe"/>',
           '<g font-family="Arial,sans-serif" font-size="15" fill="#1a3048">',
           '<text x="32" y="43" font-size="25" font-weight="bold">Periodic jobs under DMA contention</text>',
           '<text x="32" y="72">200 releases per run   /   P = 4096 cycles   /   w = 0   /   whole bursts</text>',
           '<text x="32" y="113">Policy</text><text x="104" y="113">DMA / CPU</text>',
           '<text x="250" y="113">P99 response of completed jobs (cycles)</text>',
           '<text x="916" y="113">Misses</text>']
    for j, (r, v) in enumerate(zip(rows, values)):
        y = 156 + 36*j + 48*(j//6)
        if j % 6 == 0:
            svg.append(f'<text x="32" y="{y-18}" font-weight="bold">H = {r["H"]}    /    D = {r["D"]}</text>')
        color = "#197478" if r["policy"] == "v0" else "#3657a8"
        x = 250 + scale*int(r["D"])
        svg.extend([f'<text x="32" y="{y+5}">{r["policy"].upper()}</text>',
                    f'<text x="104" y="{y+5}">{r["dma"]} / {r["bg"]}</text>',
                    f'<rect x="250" y="{y-9}" width="530" height="18" fill="#e5ebf2"/>',
                    f'<rect x="250" y="{y-9}" width="{v*scale:.2f}" height="18" fill="{color}"/>',
                    f'<path d="M{x:.2f} {y-13}v26" stroke="#d25416" stroke-width="3"/>',
                    f'<text x="800" y="{y+5}">{v or "N/A"}</text>',
                    f'<text x="916" y="{y+5}">{r["misses"]} / 200</text>'])
    svg.append(f'<text x="32" y="651">All bars use 0 to {top} cycles. Orange marks the deadline. Unfinished jobs count as misses.</text></g></svg>')
    path.write_text("\n".join(svg) + "\n")


def compare(out):
    data = []
    for h in (0, 2):
        ref = None
        for policy in ("v0", "v1"):
            base = f"{policy}-h{h}-w0"
            cal = None
            for mode in ("idle-wfi", "stream-wfi", "stream-loop"):
                stem = out / f"{base}-{mode}"
                bg = mode.split("-")[1]
                with redirect_stdout(StringIO()):
                    parse(stem, policy, h, bg, cal)
                path = stem.with_suffix(".summary.csv")
                with path.open() as f:
                    row, = csv.DictReader(f)
                if cal is None:
                    if int(row["completed"]) != 200:
                        raise ValueError(f"{base}: incomplete calibration")
                    ref = ref or row
                    if (ref["idle_max"], ref["D"]) != (row["idle_max"], row["D"]):
                        raise ValueError(f"H={h}: V0 and V1 idle calibrations disagree")
                    cal = path
                data.append(row)
    write(out / "comparison.csv", data)
    chart(out / "comparison.svg", data)
    print("PASS 12 cases, 2400 scheduled jobs, common deadlines within each H")
    print("H policy dma    bg    completed misses slack   p99   max")
    for r in data:
        print("{H} {policy:6} {dma:6} {bg:5} {completed:>9} {misses:>6} "
              "{worst_slack:>5} {response_p99:>5} {response_max:>5}".format(**r))


if __name__ == "__main__":
    try:
        compare(Path(sys.argv[1]))
    except (OSError, ValueError, csv.Error) as e:
        sys.exit(f"FAIL {e}")
