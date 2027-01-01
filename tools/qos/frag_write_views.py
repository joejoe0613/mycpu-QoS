# SPDX-License-Identifier: MIT
"""Export directed write traces and GTKWave views from this test run."""
from pathlib import Path
import shutil
import sys

out = Path("build/qos/frag-write")
start = Path(sys.argv[1]).stat().st_mtime_ns
paths = [p for p in Path(".").rglob("*.vcd")
         if "FragSeqWriteSpec" in p.parts and p.stat().st_mtime_ns >= start]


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
        fmt = "22" if key.endswith(("_addr", "_data", "_strb")) else "24" if "[" in signals[key] else "28"
        lines.append(f"@{fmt}\n{signals[key]}\n")
    shutil.copyfile(matches[0], out/f"{name}.vcd")
    (out/f"{name}.gtkw").write_text("".join(lines))
    print(f"gtkwave {out}/{name}.vcd {out}/{name}.gtkw")


aw = """clock io_up_aw_valid io_up_aw_ready io_down_aw_valid io_down_aw_ready
io_down_aw_bits_addr io_down_aw_bits_len io_writeCharge """
w = """io_up_w_bits_last io_down_w_valid io_down_w_ready io_down_w_bits_data
io_down_w_bits_strb io_down_w_bits_last """
b = """io_down_b_valid io_down_b_ready io_up_b_valid io_up_b_ready io_done """
export("write", "split-a-4-4-2-write", aw + "io_chargeBytes " + w + b)
export("stall", "hold-wlast", aw + "io_admit " + w + b +
       "io_down_b_bits_resp io_up_b_bits_resp")
