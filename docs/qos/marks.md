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

## Hardware snapshots

For a V0 or V1 model, pass `+qos-counters=<stem>.counters` and
`+mark-log=<stem>.marks`. The simulator samples cumulative counters on
the same edge as the retire MARK at cycle + 1. Each pair measures
(open, close]. The next pair starts with a new snapshot of the same
free-running counters. A DMA response error aborts a measurement.
The base model rejects the counter option.

```bash
python3 -B scripts/qos/parse.py build/qos/directed/v1-directed --snapshots
bash tools/qos/run_qos_audit.sh full
```

The first command writes hardware differences to a .delta.csv file.
The second runs both directed policies, then idle, streaming WFI and GEMM
on V1 at H=0 and w=0. Use `AUDIT_POLICY=v0 bash tools/qos/run_qos_audit.sh workloads`
to rerun the three workloads on V0. The GEMM trace at H=0 checks correctness.
Keep the H=2 performance comparison in a separate file.

QOS_LOG=0 omits transaction records. QOS_LOG=1 emits these stderr records,
one per completed operation or window change. All quantities are decimal.

- `qos cpu issue grant response op addr data strb window busy`
- `qos dma issue grant response op addr beats window forced payload`
- `qos edge cycle mtime window`

Issue is the first address VALID, grant is its handshake, and window
refers to issue. DMA payload lists comma-separated cycle:data:strobe
triples. The last R beat or the B handshake ends a fragment. CPU records
include MMIO, but the CPU grant and wait counters cover RAM only.
The V0/V1 workload drivers present AW and first W together. Wait cycles
are counted before the grant. Clip wait intervals and individual beats to
each MARK pair, including fragments straddling a MARK. Throughput is the
sum of read and write payload beats divided by elapsed cycles.

Find .audit.csv, .counters and .marks in `build/qos/directed/` and
`build/qos/audit/<policy>/`. The .stderr and .retire files can be hundreds
of MiB. Keep them locally. The log checker targets V0/V1 with the standard
RAM map and CPU-initialized sources. V2 fragmentation needs its own plan.
