"""Inspect a QosRamWaveSpec Verilator VCD. No dependencies unless --png."""
import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path

VIEWS = [
    ("write", 5, 14, "Four-beat write", "W2 waits two cycles  /  B transfers at +6",
     "clock awvalid awready awaddr awlen wvalid wready wdata wlast bvalid bready bresp",
     [(0,"AW + W1"), (3,"W2"), (4,"W3"), (5,"W4"), (6,"B")]),
    ("read", 11, 20, "Four-beat read", "First data at +3  /  RLAST transfers at +6",
     "clock arvalid arready araddr arlen rvalid rready rdata rlast rresp",
     [(6,"AR"), (9,"R1"), (10,"R2"), (11,"R3"), (12,"R4")]),
    ("handoff", 10, 21, "Zero-idle handoffs", "Retire the previous request and accept the next on one edge",
     "clock bvalid bready arvalid arready rvalid rready rlast awvalid awready wvalid wready wlast",
     [(6,"B + AR"), (12,"R4 + AW + W")]),
    ("stall", 20, 34, "Response backpressure", "B and final R each wait three rising edges before acceptance",
     "clock bvalid bready bresp arvalid arready araddr rvalid rready rdata rlast rresp",
     [(15,"B waits"), (18,"B fire"), (19,"AR"), (22,"R waits"), (25,"R fire")])
]


def read_vcd(path):
    stack, scopes, changes = [], defaultdict(dict), defaultdict(list)
    now, scale = 0, None
    for line in path.read_text().splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("$timescale"):
            m = re.search(r"(\d+)\s*(fs|ps|ns|us)", s)
            scale = int(m[1]) * dict(fs=1e-6, ps=.001, ns=1, us=1000)[m[2]]
        elif s.startswith("$scope"):
            stack.append(s.split()[2])
        elif s.startswith("$upscope"):
            stack.pop()
        elif s.startswith("$var"):
            _, _, width, code, name, *tail = s.split()
            if name not in ("clock", "reset") and not name.startswith("io_d_"):
                continue
            key = name.replace("io_d_", "").replace("_bits_", "").replace("_", "")
            scopes[".".join(stack)][key] = (code, int(width), name + "".join(tail[:-1]))
        elif s.startswith("#"):
            now = int(s[1:])
        elif s[0] in "01xzXZbB":
            val, code = s[1:].split() if s[0] in "bB" else (s[0], s[1:])
            changes[code].append((now, val))
    scope = next(k for k in scopes if k.split(".")[-1] == "dut" and "awvalid" in scopes[k])
    signals = scopes[scope]
    return signals, scope, {k: changes[v[0]] for k, v in signals.items()}, scale


def sample(seq, t):
    return next((v for u, v in reversed(seq) if u < t), "x")


def inspect(path, png):
    signals, scope, waves, scale = read_vcd(path)
    edges = [t for t, v in waves["clock"] if v == "1"]
    def fire(ch, t):
        return all(sample(waves[ch + k], t) == "1" for k in ("valid", "ready"))
    first = next(t for t in edges if fire("aw", t) and sample(waves["reset"], t) == "0")
    edges = [t for t in edges if t >= first]
    period = edges[1] - first
    expected = dict(aw=[0,12], w=[0,3,4,5,12], b=[6,18], ar=[6,19], r=[9,10,11,12,25])
    for ch, want in expected.items():
        got = [i for i, t in enumerate(edges) if fire(ch, t)]
        if got != want:
            raise ValueError(f"{ch}: got {got}, expected {want}")
    for i in (1,2,3,15,16,17,18,22,23,24,25):
        ch = "w" if i <= 3 else "b" if i <= 18 else "r"
        keys = dict(w=["wdata","wlast"], b=["bresp"], r=["rdata","rlast","rresp"])[ch]
        end = dict(w=3, b=18, r=25)[ch]
        if sample(waves[ch+"valid"], edges[i]) != "1" or any(
                sample(waves[k], edges[i]) != sample(waves[k], edges[end]) for k in keys):
            raise ValueError(f"unstable {ch} at cycle {i}")
    with path.with_name("events.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["cycle","time_ns","transfers","stalled"])
        for i,t in enumerate(edges):
            active = [k for k in expected if sample(waves[k+"valid"], t) == "1"]
            w.writerow([i, f"{t*scale:g}", "+".join(k.upper() for k in active if fire(k,t)),
                        "+".join(k.upper() for k in active if not fire(k,t))])
    print(f"PASS 16 transfers, first AW at {first*scale:g} ns, period {period*scale:g} ns")
    for tag, lo, hi, title, sub, names, marks in VIEWS:
        keys = names.split()
        a, b = [first + (t - 6.5)*period for t in (lo,hi)]
        print(f"{tag}: {a*scale:g} to {b*scale:g} ns")
        with path.with_name(tag + ".gtkw").open("w") as f:
            for k in keys:
                flag = "24" if k.endswith("len") else "22" if k.endswith(("addr","data")) else "28"
                f.write(f"@{flag}\n{scope}.{signals[k][2]}\n")
        if png:
            plot(path.with_name("qosram_"+tag+".png"), title, sub, keys, marks,
                 signals, waves, a, b, first, period, scale)


def plot(out, title, sub, keys, marks, signals, waves, a, b, first, period, scale):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    bg, fg, teal, gold = "#0c1728", "#e3edf7", "#50e3bf", "#ffc66b"
    n = len(keys)
    fig = plt.figure(figsize=(15, 1.65 + .33*n), dpi=144, facecolor=bg)
    ax = fig.add_axes([.013,.025,.975,.95], facecolor=bg)
    ax.set_xlim(-1.65,(b-a)/period+.1)
    ax.set_ylim(-.65,n+3.5)
    ax.axis("off")
    def x(t):
        return (t-a)/period
    ax.text(-1.52,n+2.55,title,color=fg,size=18,weight="bold")
    ax.text(-1.52,n+1.78,sub,color="#a6bdd7",size=11)
    ax.text(x(b),n+2.62,"QosRam    /    H = 2    w = 0    /    ns",color=teal,ha="right",size=11)
    for idx in range(int(x(b))):
        t = a+(idx+.5)*period
        ax.vlines(x(t),-.42,n-.48,color="#2c4057",lw=.8)
        ax.text(x(t),n-.12,f"{t*scale:g}",color="#95abc6",ha="center",size=9)
    for cyc,label in marks:
        xx = x(first+cyc*period)
        ax.vlines(xx,-.42,n+.35,color=gold,alpha=.65,lw=1,ls="--")
        ax.text(xx,n+.69,label,color=gold,ha="center",size=10,weight="bold")
    for j,k in enumerate(keys):
        y = n-j-1
        ax.text(-1.51,y,k.upper(),va="center",color=fg,family="monospace",size=11)
        seq = [(a,sample(waves[k],a+.01))]+[(t,v) for t,v in waves[k] if a<t<b]
        width = signals[k][1]
        color = "#92bdff" if k.endswith("ready") else teal
        if k=="clock":
            color="#8fa9c4"
        for m,(t,val) in enumerate(seq):
            l,r=x(t),x(seq[m+1][0]) if m+1<len(seq) else x(b)
            if width==1:
                yy=y+(.24 if val=="1" else -.24)
                ax.hlines(yy,l,r,color=color,lw=1.25)
                if m:
                    ax.vlines(l,y-.24,y+.24,color=color,lw=1.25)
            else:
                p=min(.045,(r-l)/3)
                ax.fill([l,l+p,r-p,r,r-p,l+p],[y,y+.29,y+.29,y,y-.29,y-.29],
                        color="#113644",ec=teal,lw=.9)
                if r-l>.4:
                    label=val
                    if set(val)<=set("01"):
                        if k.endswith("len"):
                            label=str(int(val,2))
                        elif width==32:
                            label=f"{int(val,2):08X}"
                    ax.text((l+r)/2,y,label,ha="center",va="center",family="monospace",size=9,color=fg)
    fig.savefig(out)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vcd", type=Path)
    parser.add_argument("--png", action="store_true")
    args = parser.parse_args()
    inspect(args.vcd, args.png)
