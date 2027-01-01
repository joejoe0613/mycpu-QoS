# SPDX-License-Identifier: MIT
"""Export directed read traces and GTKWave views from this test run."""
from pathlib import Path
import shutil
import sys

out = Path("build/qos/frag-read")
start = Path(sys.argv[1]).stat().st_mtime_ns
paths = [p for p in Path(".").rglob("*.vcd")
         if "FragSeqReadSpec" in p.parts and p.stat().st_mtime_ns >= start]


def export(name, pattern, fields):
    matches = [p for p in paths if pattern in str(p).lower()]
    if len(matches) != 1:
        raise SystemExit(f"Expected one new {name} VCD, found {len(matches)}")
    stack, signals = [], {}
    with matches[0].open() as stream:
        for line in stream:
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
    lines = []
    for key in fields.split():
        fmt = "22" if key.endswith(("_addr", "_data")) else "24" if "[" in signals[key] else "28"
        lines.append(f"@{fmt}\n{signals[key]}\n")
    shutil.copyfile(matches[0], out/f"{name}.vcd")
    (out/f"{name}.gtkw").write_text("".join(lines))
    print(f"gtkwave {out}/{name}.vcd {out}/{name}.gtkw")


ar = """clock io_up_ar_valid io_up_ar_ready io_lenLimit
io_down_ar_valid io_down_ar_ready io_down_ar_bits_addr io_down_ar_bits_len """
r = """io_down_r_valid io_down_r_ready io_down_r_bits_last
io_up_r_valid io_up_r_ready io_up_r_bits_data io_up_r_bits_last io_done """
export("read", "rebuild-one-rlast", ar + "io_readCharge io_chargeBytes " + r)
export("stall", "stall-addresses", ar + "io_admit io_readCharge " + r +
       "io_down_r_bits_resp io_up_r_bits_resp")
