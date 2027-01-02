# Task 3E–3G | Shared memory under CPU and DMA contention

**30 December 2026** · [Register interface](regs.md) · [Workloads](programs.md) · [Test log excerpt](../../results/qos/task3/summary.log)

Can we preserve CPU timing with DMA idle and still meet a periodic CPU deadline when DMA streams continuously? The idle tests passed. With the selected deadlines, all 1,600 streaming jobs finished late on the two whole-burst designs. This gives the fragmentation experiments a measured baseline.

## 3E | Programming DMA and the protected window

Software accesses a 4 KiB MMIO region at `0x10002000`. It clears sticky flags, writes source and destination byte addresses, row count, words per row and byte strides, then issues START. The engine snapshots the descriptor. Completion sets DONE after the last write response. With interrupts enabled, writing one to DONE clears the completion interrupt.

The register tests covered independent AXI write channels, byte strobes, invalid starts, stopping repeat mode and consistency with the [C header](../../software/runtime/include/qos.h). A valid APPLY takes effect at a strictly future period boundary. This lets software update several shadow registers without exposing a partially configured window.

![Pending settings become active at the next period boundary](figures/qos_mmio_window_apply.png)

*Figure 1. Compare pending with the active period, start and length as mtime reaches 256 and 512. The second configuration changes the start and length together.*

## 3F | SoC integration

The CPU and DMA contend for a single data port. V0 rotates priority. V1 prioritizes the CPU inside a window and lets a waiting DMA win after eight consecutive CPU grants outside it. Once granted, a burst keeps ownership through its response. A new priority decision cannot preempt it.

The base, V0 and V1 smoke programs read back RAM, executed instructions from RAM and exited with the expected value 42. V0 and V1 also raised and cleared MEIP. The three runs took 34, 79 and 87 cycles respectively. Their programs or timing parameters differ, so these counts serve as functional checks.

![V1 software starts DMA and observes completion](figures/soc_v1_dma_execution.png)

*Figure 2. Follow the MMIO command, DMA activity, DONE and interrupt clearing. The test log confirms the eventual exit beyond the displayed interval.*

## 3G | Contention, calibration and regression

The directed workload checked descriptor rejection, strided copies, restart and stop. The MARK checks compared hardware snapshots with the retirement log. For each periodic job, firmware read 64 table words and wrote 16 results. I measured response time from the scheduled release, including interrupt and queueing delays. The deadline was the floor of 1.5 times the maximum idle job duration. A finish on the deadline counted as on time.

| H | Background | Deadline (cycles) | Response P99 (cycles) | Misses per policy | DMA write B/cycle |
| ---: | --- | ---: | ---: | ---: | ---: |
| 0 | Idle, WFI | 847 | 698 | 0/200 | 0 |
| 0 | Stream, WFI | 847 | 1,802 | 200/200 | 1.8823 |
| 0 | Stream, loop | 847 | 1,876 | 200/200 | 1.8824 |
| 2 | Idle, WFI | 1,090 | 906 | 0/200 | 0 |
| 2 | Stream, WFI | 1,090 | 2,199 | 200/200 | 1.5957 |
| 2 | Stream, loop | 1,090 | 2,295 | 200/200 | 1.5234 |

V0 and V1 matched in the columns shown for this initial single-phase experiment at zero RAM wait. H is the per-transaction overhead in cycles. WFI sleeps between jobs. The loop keeps issuing background accesses. The [12-case summary](../../results/qos/task3/periodic-summary.csv) combines the periodic and counter reports. The trace and hardware counts agreed across 2,400 completed jobs. At H=2 with streaming and WFI, each policy recorded 21,400 RAM accesses and 263,179 CPU wait cycles.

### Aligning a burst with release

I checked [43 settings](calibration.json) with two idle and eight streaming measurements per setting. For each point the search aligned a V1 address handshake with E−1, where E is the first release. V0 reused the same launch offset. In the primary case, the engine started at 774139 and AR was accepted at 774143 for a release at 774144. These events occur on different cycles.

With H=2, w=0, guard=0 and a maximum measured V1 streaming interrupt latency of 172 cycles, the lead estimate was `2 + 16 × (1 + 0) + 0 + 172 = 190` cycles. The next model checks use 182, 190 and 198 cycles. The [430 phase rows](../../results/qos/phase.csv) and [109,000 access records](../../results/qos/cpu-profile.csv) were rechecked in this regression. The 1,932 planned grid runs remain separate from calibration.

### Initial 16×16 GEMM experiment

These historical counters cover the original smoke test. The
[64×64 workload](programs.md#tiled-gemm-and-task-3-regression) has a
different matrix size, data generator, and transfer schedule.

The CPU computed four 8×8 output tiles for a 16×16 matrix multiply. DMA packed strided inputs and scattered the outputs. Prefetch overlapped the next A tile transfer with computation using the other bank. Each mode transferred 1,280 beats in each direction and wrote 5,120 bytes. The host verified 256 cells per mode and policy.

Both policies used 101,819 cycles in serial mode and 101,361 with prefetch. The saving was 458 cycles (0.45%) even though CPU wait increased from 0 to 480 cycles. This measures the change in transfer scheduling within each policy. The two policies tied. [GEMM counters](../../results/qos/task3/gemm.csv)

### Idle compatibility

The Scala suite passed 185 tests. Each policy passed 25 program tests, 17 co-simulation replays and 101 ACT4 tests. With DMA idle, H=0, synchronous RAM and logging disabled, the three pipelines, two ISAs, ten workloads and two wait settings gave 120 keys. All matched B0 on cycles, instret, hpm_cycles, hpm_instret and hpm1 through hpm8. This conclusion covers the measured configurations.

[Wait 0](../../results/qos/task3/v1-bench-w0.csv) · [Wait 1](../../results/qos/task3/v1-bench-w1.csv) · [Comparison](../../results/qos/task3/comparison.csv)

The local regression reported xPack GCC 15.2.0. The [historical B0 record](pins.md) lists 14.2.0. The exact counter match holds for the saved runs. The version printed by the runner alone cannot establish which compiler produced each cached ELF.

Next I will replay the measured gaps in the Task 2 model and compare blocking and throughput before evaluating fixed and adaptive fragmentation.
