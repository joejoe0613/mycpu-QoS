# SPDX-License-Identifier: MIT
"""Create a dependency-free SVG from the primary sweep and sensitivity CSVs."""
import argparse
from statistics import mean

from check_sweep import PRIMARY
from check_regression import read
from grid import ROOT, check


def plot(folder):
    rows = [r for r in read(folder/"summary.csv") if r["point"] == PRIMARY]
    sensitivity = list(read(folder/"sensitivity.csv"))
    check(len(rows) == 11 and len(sensitivity) == 16, "missing primary cases")
    data = []
    for r in rows:
        name = r["config"].upper()
        if name == "V2S":
            name += "   lead " + r["lead"]
        if name == "V3":
            name += "   limit 6"
        data.append((name, float(r["mean_write_B_per_cycle"]),
                     int(r["worst_job_max"]), int(r["worst_misses"])))
    for limit in ("3", "4", "5"):
        group = [r for r in sensitivity if r["limit"] == limit]
        data.append(("V3   limit "+limit, mean(float(r["write_B_per_cycle"]) for r in group),
                     max(int(r["job_max"]) for r in group), max(int(r["misses"]) for r in group)))
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="960" height="740" viewBox="0 0 960 740">',
           '<rect width="960" height="740" fill="#f7fafc"/>',
           '<g font-family="Arial, sans-serif" fill="#172c43">']

    def label(x, y, text, size=15, bold=400, color="#172c43", anchor="start"):
        svg.append(f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
                   f'font-weight="{bold}" fill="{color}">{text}</text>')

    label(32, 41, "DMA throughput and CPU deadlines", 26, 700)
    label(32, 70, "Model estimates   /   H = 2   /   w = 0   /   Window = 2,048 cycles   /   Deadline = 1,090 cycles", 16)
    for x, text in [(32, "POLICY"), (216, "MEAN WRITE RATE (B/CYCLE)"), (678, "MAX JOB (CYCLES)"), (838, "MISSES / 200")]:
        label(x, 108, text, 13, 700)
    for j, (name, rate, worst, misses) in enumerate(data):
        y = 141 + j*36 + (50 if j >= 11 else 0)
        if j == 11:
            label(32, y-38, "EXPLORATORY LIMITS    /    Same four launch offsets", 14, 700)
        color = "#087669" if not misses else "#af492e"
        label(32, y, name, 16)
        svg.append(f'<rect x="216" y="{y-14}" width="{rate*228:.2f}" height="16" rx="3" fill="{color}"/>')
        label(664, y, f"{rate:.4f}", 16, 600, anchor="end")
        label(785, y, f"{worst:,}", 16, 400, anchor="end")
        label(900, y, str(misses), 16, 700, color, "end")
    label(32, 704, "Green: all four offsets met the deadline. Rust: at least one miss. Job maxima and misses use the worst offset.", 15)
    svg.append("</g></svg>")
    (folder/"primary.svg").write_text("\n".join(svg)+"\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--primary", action="store_true")
    args = parser.parse_args()
    plot(ROOT/"build/qos/sweep"/("primary" if args.primary else "all"))
