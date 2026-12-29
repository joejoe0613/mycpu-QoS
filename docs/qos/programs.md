# QoS firmware and validation

Use the T5 boot ROM, Forward pipeline and MyCPU rv32im_zicsr runtime.
The dedicated runners compare output with each program's expected.txt after
removing perf lines. The opt-in qos class keeps these out of the default
software build and preserves the existing B0 program lists.

| Program | Runner | make cosim-programs | Reason |
| --- | --- | --- | --- |
| qos-directed | bash tools/qos/run_directed.sh | No | The T5 golden model lacks the DMA registers and autonomous RAM writes. |
| qos-periodic | bash tools/qos/run_periodic.sh | No | The standard replay list does not exercise this timed workload. The runner validates absolute releases, timer samples, results and MARK intervals. The streaming version will require DMA-aware memory replay. |
| qos-gemm (planned) | Pending | No | DMA tile transfers need an independent host oracle. |

## Periodic idle baseline

This stage measures H=0, w=0, tick divisor 1, WFI, DMA idle on V0 and V1.
It is a functional calibration run. The primary experiment uses H=2 and
streaming DMA. Run the script at repository root and inspect build/qos/periodic.
Keep each model's .stdout, .stderr, .marks, .jobs.csv and .summary.csv.
The CSV has 200 data rows plus a header. To retain a successful run, copy
its files to results/qos/logs using unique point names before another run.

The first scheduled tick is the first 4096-aligned value at least 8192
ticks past setup. WIN_START is zero. The handler programs the next absolute
compare, increments pending and timestamps timer service. The main loop
dequeues with global interrupts masked, then re-enables interrupts to process
a job. It reads 64 volatile table words and stores 16 sums tagged by job ID.
The firmware verifies all completed results after the second MARK. The cold
boot run fits in the low 32 bits of mtime. The ISR timestamp follows the
compiler prologue. It is not the V2s interrupt-to-MMIO latency.

For this idle run D is floor(1.5 times the longest measured begin-to-finish
interval). The host verifies it and recomputes each deadline from the
scheduled release. A finish exactly on the deadline passes. A missing finish
at cutoff counts as a miss and has a blank finish field. Its slack at cutoff
is an upper bound. Reuse a separately calibrated idle D when adding DMA.
The summary delta is the observed MARK cycle difference minus 819200.
This stage uses the simulator mark log. Per-access profiling, QoS hardware
counter snapshots and the final grid calibration are separate deliverables.
