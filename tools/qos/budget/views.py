# SPDX-License-Identifier: MIT
"""Export budget traces and GTKWave views from this test run."""
from pathlib import Path
import shutil
import sys

out = Path("build/qos/budget")
start = Path(sys.argv[1]).stat().st_mtime_ns
paths = [p for p in Path(".").rglob("*.vcd")
         if "BudgetGateSpec" in p.parts and p.stat().st_mtime_ns >= start]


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


read = """io_active_budgetR io_ticksR io_leftR io_spentR io_need io_blocked
io_down_ar_valid io_down_ar_ready io_down_ar_bits_addr io_down_ar_bits_len
io_acceptedR io_debitR io_bytes io_down_r_bits_last io_up_r_valid io_up_r_bits_last io_done"""
export("raw", "pause-a-read", "clock " + read)
export("strict", "wait-for-full-strict", "clock io_mtime io_active_readEnable " + read)
export("write", "reserve-before-w", """clock io_mtime io_active_budgetW io_leftW io_need
io_blocked io_down_aw_valid io_down_aw_ready io_down_aw_bits_addr
io_down_w_valid io_down_w_ready io_down_w_bits_last io_acceptedW io_debitW io_bytes
io_up_b_valid io_up_b_ready io_done""")

rows = [line.split("BUDGET_RAM ", 1)[1].strip()
        for line in (out/"test.log").read_text().splitlines() if "BUDGET_RAM " in line]
if rows != [f"{p},true,256,2,32,248" for p in range(3)] + ["3,false,256,64,1024,0"]:
    raise SystemExit(f"Unexpected QosRam measurement {rows}")
(out/"ram.csv").write_text("period,enabled,cycles,ar,accepted_bytes,blocked_cycles\n" +
                           "\n".join(rows) + "\n")
print("PASS V2q-4 QosRam 32/32/32/1024 accepted bytes")
