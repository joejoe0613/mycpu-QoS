# SPDX-License-Identifier: MIT
"""Select only the directed 4+4+2 control trace from the current test run."""
from pathlib import Path
import shutil
import sys

out = Path("build/qos/frag-ctrl")
start = Path(sys.argv[1]).stat().st_mtime_ns
paths = [p for p in Path(".").rglob("*.vcd")
         if "FragSeqCtrlSpec" in p.parts and "hold-a-stalled-offer" in str(p).lower()
         and p.stat().st_mtime_ns >= start]
if len(paths) != 1:
    raise SystemExit(f"Expected one new control VCD, found {len(paths)}")
stack, signals = [], {}
with paths[0].open() as stream:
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

fields = """clock io_request_valid io_request_ready io_lenLimit io_admit
io_candidate_valid io_candidate_bits_beats io_issue_valid io_issue_ready
io_issue_bits_info_write io_issue_bits_ax_addr io_issue_bits_ax_len
io_issue_bits_info_isFinal io_active_valid io_retire io_done
io_readCharge io_writeCharge io_chargeBytes""".split()
lines = []
for key in fields:
    fmt = "22" if key.endswith("_addr") else "24" if "[" in signals[key] else "28"
    lines.append(f"@{fmt}\n{signals[key]}\n")
shutil.copyfile(paths[0], out/"control.vcd")
(out/"control.gtkw").write_text("".join(lines))
print(f"gtkwave {out}/control.vcd {out}/control.gtkw")
