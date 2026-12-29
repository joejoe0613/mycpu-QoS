"""Select only fresh SoC smoke traces and prepare GTKWave signal groups."""
from pathlib import Path
import shutil
import sys

out = Path("build/qos/soc")
stamp = Path(sys.argv[1]).stat().st_mtime_ns
paths = [p for p in Path(".").rglob("*.vcd")
         if "QosSocSpec" in p.parts and p.stat().st_mtime_ns >= stamp]


def view(mode):
    files = [p for p in paths if f"in-{mode}" in str(p).lower()]
    if len(files) != 1:
        raise SystemExit(f"Expected one fresh {mode} VCD, found {files}")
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
            elif parts[0] == "$var" and "dut" in stack:
                key = ".".join(stack[stack.index("dut")+1:] + [parts[4]])
                wires[key] = ".".join(stack + [parts[4]]) + "".join(parts[5:-1])
            elif parts[0] == "$enddefinitions":
                break
    keys = """clock io_retire_valid io_retire_bits_pc
              io_obs_bus_aw_valid io_obs_bus_aw_ready io_obs_bus_aw_addr
              io_obs_bus_w_valid io_obs_bus_w_ready io_obs_bus_w_data
              io_obs_bus_ar_valid io_obs_bus_ar_ready io_obs_bus_ar_addr
              io_obs_bus_r_valid io_obs_bus_r_data""".split()
    if mode != "base":
        # Optimized internal names can differ across Verilator releases.
        for k in ("port.io_cpuStart", "port.io_dmaStart", "regs.DmaControl.io_busy",
                  "regs.DmaControl.io_done", "regs.io_irq"):
            if k in wires:
                keys.append(k)
            else:
                print(f"Optional internal signal unavailable: {k}")
        keys.append("io_retire_bits_mip")
    keys.extend(["io_exit_valid", "io_exit_bits"])
    lines = []
    for k in keys:
        fmt = "22" if k.endswith(("_addr", "_data", "_pc", "_mip")) else "28"
        if k == "io_exit_bits":
            fmt = "24"
        lines.append(f"@{fmt}\n{wires[k]}\n")
    shutil.copyfile(files[0], out / f"{mode}.vcd")
    (out / f"{mode}.gtkw").write_text("".join(lines))
    print(f"gtkwave {out}/{mode}.vcd {out}/{mode}.gtkw")


for name in ("base", "v0", "v1"):
    view(name)
