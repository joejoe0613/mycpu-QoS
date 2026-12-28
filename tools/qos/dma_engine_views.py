"""Prepare focused GTKWave views from the current DmaEngineSpec run."""
from pathlib import Path
import shutil
import sys

out = Path("build/qos/dma-engine")
since = Path(sys.argv[1]).stat().st_mtime_ns
paths = [p for p in Path(".").rglob("*.vcd")
         if "DmaEngineSpec" in p.parts and p.stat().st_mtime_ns >= since]


def view(name, pattern, fields):
    found = [p for p in paths if pattern in str(p).lower()]
    if len(found) != 1:
        raise SystemExit(f"Expected one fresh {pattern} VCD, found {found}")
    path = found[0]
    stack, signals = [], {}
    with path.open() as f:
        for line in f:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "$scope":
                stack.append(parts[2])
            elif parts[0] == "$upscope":
                stack.pop()
            elif parts[0] == "$var" and stack[-1:] == ["dut"]:
                key = parts[4]
                signals[key] = ".".join(stack + [key]) + "".join(parts[5:-1])
            elif parts[0] == "$enddefinitions":
                break

    keys = ["clock", "io_busy"]
    if name == "gap":
        keys.extend(k for k in ("gapCycles", "remaining") if k in signals)
    keys.extend("io_axi_" + field for field in fields.split())
    keys.extend(["io_done", "io_error"])
    lines = []
    for key in keys:
        if key not in signals:
            raise SystemExit(f"Missing {key} in {path}")
        fmt = "22" if key.endswith(("_addr", "_data")) else "28"
        if key.endswith("_len") or key in ("gapCycles", "remaining"):
            fmt = "24"
        lines.append(f"@{fmt}\n{signals[key]}\n")
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, out / f"{name}.vcd")
    (out / f"{name}.gtkw").write_text("".join(lines))
    print(f"gtkwave {out}/{name}.vcd {out}/{name}.gtkw")


view("copy", "copy-four", """ar_valid ar_ready ar_bits_addr ar_bits_len
     r_valid r_ready r_bits_data r_bits_last aw_valid aw_ready aw_bits_addr
     w_valid w_ready w_bits_data w_bits_last b_valid b_ready""")
view("stall", "handle-stalls", """ar_valid ar_ready r_valid r_ready r_bits_last
     aw_valid aw_ready aw_bits_addr w_valid w_ready w_bits_data w_bits_last
     b_valid b_ready""")
view("gap", "respect-gaps", """ar_valid ar_ready ar_bits_addr ar_bits_len
     r_valid r_bits_last aw_valid aw_ready aw_bits_addr aw_bits_len
     w_valid w_ready w_bits_last b_valid b_ready""")
