# Task 3G-1 | MARK measurements

Run `bash tools/qos/run_marks.sh` at repository root with the T5 toolchain
and bootcamp checkout. Outputs go to `build/qos/marks/`. Forward, rv32im_zicsr,
synchronous RAM, H=0, w=0 and grant logging off are used for the smoke test.
Dhrystone runs on base and V1 with idle DMA. QR on base checks four regions
in L, M, Q, H order. Each Dhrystone run is repeated with the original retire
log to check the MARK and end lines. The temporary full logs are discarded.

For a new workload, call `bench_mark_start()` and `bench_mark_stop()` from
mmio.h around each non-nested region. Use the MyCPU Zicsr runtime and keep
the console free of interleaved grant messages. The boolean io_mark pulse
carries no ID. Pairing assumes alternating writes and ordered HPM reports.
Avoid counter resets or reconfiguration inside the measured work.

    "$model" "+elf=$elf" +max-cycles=30000000 +mark-log=run.marks >run.stdout &&
    python3 tools/qos/parse_marks.py run.marks run.stdout run.csv --workload example --policy v1

Use distinct paths and logs from the same successful run. The parser checks
counts and bounds but cannot identify unrelated logs with compatible values.

- mark_cycles and mark_instret are differences of the harness snapshots.
  Each snapshot includes its own write cycle. The difference excludes the
  start cycle and includes the stop cycle.
- hpm_cycles, hpm_instret and hpm1 through hpm8 come from the runtime's
  frozen CSR report inside the MARK pair. Use regions below 2^32 cycles.
  The partition events 1, 4, 5, 6, 7 and 8 sum to hpm_cycles minus
  hpm_instret. Events 2 and 3 count occurrences separately.
- run_cycles and run_instret cover the entire run. The benchmark's own
  timer may have a narrower scope. Preserve the existing bench CSV schema
  for regression comparisons.
