# SPDX-License-Identifier: MIT
"""Export fragment RAM traces and GTKWave views from this test run."""
from pathlib import Path
import shutil
import sys

out = Path("build/qos/frag-ram")
start = Path(sys.argv[1]).stat().st_mtime_ns
paths = [p for p in Path(".").rglob("*.vcd")
         if "FragRamSpec" in p.parts and p.stat().st_mtime_ns >= start]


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


# Check measured counters before exporting evidence. Counts are transfers,
# except for stalls (cycles) and bytes (address charges in both directions).
header = ("case,writes,reads,aw,ar,w_beats,r_beats,b,charge_bytes,handoffs,"
          "w_stalls,r_stalls,b_stalls,b_errors,r_errors")
expected = {
    "copy": (1, 1, 3, 3, 10, 10, 3, 80, 1),
    "fault": (3, 3, 4, 5, 12, 12, 4, 96, 5),
    "mask": (5, 4, 10, 7, 35, 19, 10, 216, 8),
    "sweep": (512, 512, 826, 826, 4352, 4352, 826, 34816, 1023),
}
rows = {}
for line in (out/"test.log").read_text().splitlines():
    if "FRAG_RAM " not in line:
        continue
    row = line.split("FRAG_RAM ", 1)[1].strip()
    name, *values = row.split(",")
    nums = tuple(map(int, values))
    if name in rows or name not in expected or len(nums) != 14 or nums[:9] != expected[name]:
        raise SystemExit(f"Unexpected RAM counters {row}")
    if name == "fault":
        if nums[9] <= 0 or nums[10:] != (2, 2, 1, 2):
            raise SystemExit(f"Missing stalls or injected errors {row}")
    elif any(nums[10:]) or (name != "mask" and nums[9]):
        raise SystemExit(f"Unexpected stalls or errors {row}")
    rows[name] = row
if rows.keys() != expected.keys():
    raise SystemExit(f"Missing cases {expected.keys() - rows.keys()}")

ax = """clock io_awFire io_arFire io_addr io_len io_bytes """
export("copy", "round-trip-ten", ax + """io_wFire io_up_w_bits_data io_wLast
io_bFire io_up_b_valid io_rFire io_up_r_bits_data io_rLast io_up_r_bits_last io_done""")
export("fault", "drain-ram-errors", ax + """io_inject io_wFire io_wLast io_bFire
io_bResp io_up_b_valid io_up_b_ready io_up_b_bits_resp io_up_r_valid
io_up_r_ready io_up_r_bits_resp io_up_r_bits_data io_up_r_bits_last io_done""")
csv = out/"frag-ram.csv"
csv.write_text(header + "\n" + "".join(rows[name] + "\n" for name in expected))
print(f"PASS 4 FragSeq + QosRam cases, wrote {csv}")
