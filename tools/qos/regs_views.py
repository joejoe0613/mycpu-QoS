"""Prepare GTKWave views of register transactions and window activation."""
from pathlib import Path
import shutil
import sys

out = Path("build/qos/regs")
stamp = Path(sys.argv[1]).stat().st_mtime_ns
paths = [p for p in Path(".").rglob("*.vcd")
         if "QosRegsSpec" in p.parts and p.stat().st_mtime_ns >= stamp]


def view(name, pattern, keys):
    files = [p for p in paths if pattern in str(p).lower()]
    if len(files) != 1:
        raise SystemExit(f"Expected one fresh VCD for {pattern}, found {files}")
    stack, wires = [], {}
    with files[0].open() as f:
        for line in f:
            parts = line.split()
            if not parts:
                continue
            if parts[0] == "$scope":
                stack.append(parts[2])
            elif parts[0] == "$upscope":
                stack.pop()
            elif parts[0] == "$var" and stack[-1:] == ["dut"]:
                wires[parts[4]] = ".".join(stack + [parts[4]]) + "".join(parts[5:-1])
            elif parts[0] == "$enddefinitions":
                break
    lines = []
    for k in keys.split():
        key = "clock" if k == "clock" else "io_" + k
        if key not in wires:
            raise SystemExit(f"Missing signal {key}")
        fmt = "22" if k.endswith(("_addr", "_data", "_strb")) else "28"
        if k in ("mtime", "active_period", "active_start", "active_length"):
            fmt = "24"
        lines.append(f"@{fmt}\n{wires[key]}\n")
    shutil.copyfile(files[0], out / f"{name}.vcd")
    (out / f"{name}.gtkw").write_text("".join(lines))
    print(f"gtkwave {out}/{name}.vcd {out}/{name}.gtkw")


view("dma", "copy-through-mmio", """clock bus_aw_valid bus_aw_ready bus_aw_bits_addr
     bus_w_valid bus_w_ready bus_w_bits_data bus_w_bits_strb bus_b_valid bus_b_ready
     bus_ar_valid bus_ar_bits_addr bus_r_valid bus_r_bits_data busy arFire awFire
     bFire done irq err""")
view("window", "apply-shadow", """clock mtime bus_aw_valid bus_aw_ready bus_aw_bits_addr
     bus_w_valid bus_w_ready bus_w_bits_data pending active_enable active_period
     active_start active_length inWindow cfgErr""")
