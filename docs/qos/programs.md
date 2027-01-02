# QoS firmware and validation

Use the T5 boot ROM, Forward pipeline and MyCPU rv32im_zicsr runtime.
The dedicated runners compare output with each program's expected.txt after
removing perf lines. The opt-in qos class keeps these out of the default
software build and preserves the existing B0 program lists.

| Program | Runner | make cosim-programs | Reason |
| --- | --- | --- | --- |
| qos-directed | bash tools/qos/run_directed.sh | No | The T5 golden model lacks the DMA registers and autonomous RAM writes. |
| qos-periodic | bash tools/qos/run_periodic.sh or bash tools/qos/run_contention.sh | No | The standard replay list does not exercise this timed workload. The runner validates absolute releases, timer samples, results and MARK intervals. The streaming version writes RAM autonomously outside the CPU retirement stream. |
| qos-gemm | bash tools/qos/run_gemm.sh | No | DMA tile transfers need an independent host oracle. |

## Periodic idle baseline

This stage measures H=0, w=0, tick divisor 1, WFI, DMA idle on V0 and V1.
It is a functional calibration run. The contention matrix below includes H=2 and streaming DMA. Run the script at repository root and inspect build/qos/periodic.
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
is an upper bound. The contention runner measures a fresh idle D before enabling DMA.
The summary delta is the observed MARK cycle difference minus 819200.
This stage uses the simulator mark log. Per-access profiling, QoS hardware
counter snapshots and the final grid calibration are separate deliverables.

## Periodic contention experiment

Run `bash tools/qos/run_contention.sh` from the repository root. Output goes
to `build/qos/contention/`. The default idle runner still works. The new
runner builds separate ELFs for each setting so a previous object cannot
supply a stale deadline. It uses Forward, rv32im_zicsr, synchronous RAM,
w=0, tick divisor 1, logging off and H in {0, 2} for both V0 and V1.
The 12 runs are a preliminary experiment with one launch phase per stream.

| Mode | DMA | CPU when no job is pending |
| --- | --- | --- |
| idle-wfi | Off | WFI |
| stream-wfi | Repeated 64 KiB copy | WFI |
| stream-loop | Same stream | Cyclic increments over a volatile 16 KiB array |

Use idle-wfi versus stream-wfi to isolate DMA interference. Compare
stream-wfi with stream-loop to see the added effect of the CPU background.
The loop counter includes warmup. Every array element is checked after the run.

The firmware measures the longest idle job duration for each policy and H,
then the runner passes that duration to both loaded programs. The parser
checks the idle record against the reported deadline. The matrix requires
matching V0/V1 idle durations and deadlines within each H. Never tune D
using loaded data. Work remains scheduled at absolute timer ticks.

The DMA transfers one row of 16384 words with zero gap, IRQ disabled and
repeat enabled. Window settings are applied before setup ends (start 0,
length 2048, period 4096, LAT_MAX 6, guard 0, no quotas). Software waits for
E-P before issuing START. The sample offset is the software timestamp just
before the store relative to E-P. The actual accepted DMA address edge
requires later RTL instrumentation. Both policies use whole bursts.

At MARK 2 the handler samples BUSY and sticky DONE, then requests STOP.
After drain, firmware checks status, all source and destination words and
16 guard words at each end of both arrays. Verified bytes are the size of
the checked buffer. Repeating identical data cannot count completed copies.
The checker intentionally keeps real deadline misses in a successful run.
A data error, unexpected status, bad timing record or timeout fails the test.

The comparison CSV includes response from scheduled release to finish,
in cycles. P99 uses the nearest rank over completed jobs. Duration measures
begin to finish. The miss denominator is always 200. These are job metrics,
separate from the per-access latency and throughput required for the sweep.
Do not infer DMA throughput or first-burst alignment from these logs.

To recheck saved raw files in one directory, use
`python3 -B scripts/qos/check_contention.py <directory>`. The command
regenerates derived CSV files. Keep filenames and the raw .stdout and
.marks pairs together. The regression tests in scripts/qos/test_periodic.py
use the current build directory and mutate temporary copies only.

The runner also writes comparison.svg from the validated summaries. Each
bar is the job response P99 in cycles, with the corresponding D in orange.
A PASS indicates a valid experiment even when the miss count is nonzero.

## 3G-3C-1 | CPU data access latency

After a successful local contention matrix, run
`bash tools/qos/run_access.sh` for V0 H=0 idle-wfi and stream-wfi.
Use `bash tools/qos/run_access.sh all` for the 12 points. Keep the local
3G-3B build tree, including the ELFs. Each replay must reproduce its
original stdout and MARK file byte for byte. The runner uses the existing
T5 bus probe and deletes its temporary binary observation after decoding
each case. Allow about 1 GiB of temporary space plus room for CSV output.
Run the decoder tests alone with `python3 -B scripts/qos/test_access.py`.

In build/qos/access, each .access.csv records CPU data RAM requests.
Instruction fetches and DMA do not pass through this probe. The decoder
pairs MMIO as well but excludes it from the CSV. Edges use one-based MARK
cycles, one greater than the observation index. At each marker the current
MemPortSlave accepts AW/W one cycle before the device pulse and returns B
one cycle after it. Both marker writes are checked. The T5 master launches
AW and W together and keeps RREADY and BREADY high. Either write channel
can stall independently. Retire the old response before a same-edge launch.

- issue is first ARVALID or AWVALID. accepted is AR handshake for reads
  or the later of AW and W handshakes for writes. response is R or B fire.
- wait = accepted - issue, service = response - accepted and
  latency = response - issue, in cycles. These are data-port observations.
  Arbitration delay may also occur after acceptance by the adapter.
- gap = issue - previous RAM response, blank on the first RAM row.
  Zero means same-edge handoff. Intervening MMIO and idle time count.
- A job ID identifies only table reads and result stores. The ELF symbol
  ranges must account for 64 distinct input words and 16 distinct output
  words per job for all 200 jobs. Other RAM traffic, including stack and
  background accesses, has a blank job ID. Each .latency.csv reports
  nearest-rank P50 and P99 per kind and direction. The all rows include
  other RAM traffic. Compare like populations across cases.

## 3G-3C-2 | Shared-port hardware counters

Run `bash tools/qos/run_counters.sh` after the contention run. This runs
QosCountersSpec and replays the H=0 idle-wfi and stream-wfi ELFs for
V0 and V1. The optional argument `all` selects all 12 points. Keep the
3G-3B build tree. The checker requires byte-identical MARK and firmware
logs after removing one QOS_COUNTS line. It writes counters.csv under
build/qos/counters. All times are cycles. QOS_LOG=2 selects a separate
counter model. Mode 0 omits the trace. Mode 1 records CPU, DMA and window events (see [MARK](marks.md#hardware-snapshots)).
No firmware or MMIO changes are needed.

The 64-bit counters measure (opening MARK, closing MARK], including events
from bursts crossing the boundaries. The CPU tap is at the RAM data port,
excluding instruction fetch and MMIO. The DMA tap is on the QosPort input.

- cpu_starts and dma_starts count first accepted channels, once per
  transaction. forced counts accepted forced DMA grants in V1.
- cpu_wait counts request cycles with any stalled AR/AW/W, once per edge.
  dma_wait counts pending DMA cycles before the first handshake, excluding
  W continuation stalls. Both may include downstream backpressure.
- r_beats and w_beats count DMA data handshakes, b counts DMA write
  responses. read_bytes assumes 32-bit DMA transfers. w_bytes sums accepted
  WSTRB bits. A B response can fall outside the measured interval.
- write_B_per_cycle = w_bytes / cycles. traffic_B_per_cycle includes both
  read and write bytes. Neither metric certifies completed copies. Use
  firmware verification for data integrity. Do not assume equal read and
  write counts across MARK boundaries.

## 3G-3C-3 | Cross-validation and regression

Run `bash tools/qos/run_cross_validation.sh` from the repository root.
The default uses the complete local contention and access matrices and
replays all 12 counter cases, expanding the four-case counter smoke test.
Use `fresh` to rebuild all three matrices in order (this replaces local
build results). Use `check` to validate existing complete outputs without
invoking the RTL tools. Keep the files from the same checkout and toolchain.

The runner executes the periodic, access and cross-validation Python
suites. The latter mutates temporary copies only. The checker reparses
each firmware stdout/MARK pair in a temporary directory, verifies common
idle calibration within each H, compares replay logs and checks exported
comparison.csv and counters.csv by case. For each of 200 completed jobs,
check all 64 table reads and 16 result writes against ELF symbol ranges.
The first-to-last payload span must fit within the measured job duration.
Other RAM accesses also count toward the CPU grant and wait totals.

For this single-outstanding CPU master, cpu_starts must equal the RAM
row count. cpu_wait must equal the sum of accepted minus issue, using
the later write handshake. Check each row's timing, gap and direction
and recompute nearest-rank latency summaries. The DMA checks are bounds,
since the CPU trace cannot independently observe DMA traffic. This workload
has aligned 16-beat read/write pairs and at most one pair in progress.
At either MARK, 0 to 16 read or write beats may precede the matching B,
and up to two grants may precede it. Subtracting two such snapshots allows
a signed difference. Revisit these bounds for fragmentation or pipelining.

Only a complete successful check publishes build/qos/cross-validation.csv.
It contains per-case hardware counts, trace totals, job and access P99s
in cycles, deadlines, misses and DMA rates. A passing check validates
consistency. Misses and equal V0/V1 results are valid measurements.
No V0/V1 speedup or cross-platform absolute timing is required.

## 3G-3D | Phase calibration

Run `bash tools/qos/run_phase.sh` first. It selects h2-win2048-lat6,
w=0, guard=0, gap=0, unlimited credit, WFI, tick divisor 1. Inspect
build/qos/phase/primary/{phase.csv,cpu-profile.csv,calibration.json}.
The optional argument `all` runs all 43 grid points under build/qos/phase/all.
Both modes retain ten summary rows per point (two idle and eight streaming).
The 200 jobs in a row share one DMA launch. Each search trial is a separate
firmware run. The search.csv in each point directory retains rejected trials.
The all run can take substantially longer. Allow room for a temporary idle
observation trace plus the saved logs. Only publish the complete reviewed
all-grid calibration and CPU profile to the paths named in grid.json.

**Stimulus.** QOS_LOG=3 is a separate simulation build. A write-only
32-bit target at QoS offset 0x128 schedules CTRL.START for CLINT tick
E-P+offset, with the descriptor and repeat bit held constant. The firmware
arms it before E-P. No AXI handshake is forced. BUSY follows the engine,
so it remains low while armed. STOP cancels a pending trigger. This
fixture assumes one start, no wrap, and one tick per clock. Modes 0, 1
and 2 retain the original MMIO map and immediate START behavior.

**Evidence.** Inspect the PHASE lines in each .stderr (or .raw) file.
start is the engine trigger, addr records mtime, AR=1/AW=0, byte address
and AXI LEN. Only the first handshake and handshakes at phase 4095 are
logged. Select the first descending non-fixed V1 offset whose 16-beat
address fires at exactly E-1. V0 uses the same offset regardless of its
handshake time. No hit is an error. The three fixed offsets are 0, 1025
and 2055. A matching edge is a calibration condition, not a speedup test.

**ISR.** The calibration handler writes LEN_LIMIT=1. V0/V1 ignore this
limit. Pair rising MTIP at each scheduled release with the register
commit edge, including the ISR prologue. Validate all 201 pairs and
exclude the closing interrupt from the 200 per-job .isr.csv rows.
Use the largest latency across the four V1 streams for L_isr, keep
the idle maximum separately and compute A = H + 16*(1+w) + G + L_isr.
The leads are A-8, A and A+8. Derive D afresh from idle runs with this
instrumented firmware. Avoid mixing their results with 3G-3C baselines.

**CPU profile.** Replay V1 idle once per (H,w) with the data bus probe.
The first request time is relative to opening MARK, subsequent gaps
are request minus previous response. The aggregated file includes every
RAM data access, including non-payload accesses. Job P99 is measured
from scheduled release, and write_B_per_cycle uses accepted DMA W bytes.

## Tiled GEMM and Task 3 regression

Run `bash tools/qos/run_gemm.sh` from the repo root for Forward RV32IM
with H=2, w=0, synchronous RAM and MARK counters on V0 and V1. The runner
first compares [the host reference](../../tools/qos/gemm-host.c) with
[expected.txt](../../software/programs/qos-gemm/expected.txt).

```bash
mkdir -p build
cc -std=c11 -O2 -o build/qos-gemm-host tools/qos/gemm-host.c
build/qos-gemm-host
```

Starting with x=1, advance x = 1664525*x + 1013904223 before storing each
word. Fill A, then B, in row-major order without resetting x. All arithmetic
wraps modulo 2^32. Each 64×64 product sums to **1758527488** modulo 2^32.

For each 16×16 output tile, the CPU accumulates four tile products. In
serial mode the DMA loads both operands before each product. In prefetch
mode it loads the next A tile while the CPU computes rows 0–7 and the next
B tile during rows 8–15. Each transfer must report DONE before the next
descriptor or bank switch. The DMA writes C after all four products.

Each MARK interval covers 128 input tiles and 16 output tiles. Each tile
has 16 aligned rows of 16 words. Expect 2,304 read and 2,304 write bursts,
36,864 beats each way, 147,456 written bytes and 2,304 B responses.
Initialization, canary checks, input rechecks and printing are outside
MARK. [The checker](../../tools/qos/check_gemm.py) verifies every output
word, both checksums, HPM and DMA counts. Inspect `build/qos/gemm/gemm.csv`
and run `python3 -B tools/qos/test_gemm.py` to exercise rejection cases.

Run `sbt -batch 'soc/testOnly mycpu.soc.qos.DmaSpec'` for the planner,
engine, control and integration tests. Run `python3 -B scripts/qos/check_bench.py`
to compare committed B0 and idle V1 tables without changing either.

Run the following from the repository root with the T5 prerequisites
and the same compiler and build settings as B0. Run one suite at a time.
The benchmark target overwrites build/bench/t5.csv.

```bash
bash tools/qos/run_task3_regression.sh full
```

| Stage | Coverage |
| --- | --- |
| audit | Host tests and consistency checks on committed calibration, phase and CPU profile data |
| functional | SoC test suite once, then test-programs, cosim-programs and ACT4 on Forward V0 and V1 |
| workloads | Directed DMA, MARK, periodic, GEMM, then fresh contention, access and counter replay |
| bench | DMA idle V1 at H=0, log=0, sync=1, w=0 and w=1 across three pipelines and two ISAs |

Replace full with a stage name to rerun that stage only. Use fresh for
all stages plus a new 43-point phase sweep and validation. The full mode
reuses the committed sweep. Streaming deadline misses are observations.
Keep them in the results even if the functional checks pass.

Inspect build/qos/regression for stage logs and v1-bench-w0.csv and
v1-bench-w1.csv. Each file is copied immediately after its run. The
comparator removes only the V1 tag, matches 60 unique keys per wait
setting and requires exit zero and exact equality of cycles, instret,
hpm_cycles, hpm_instret and hpm1 through hpm8. Run
`python3 -B scripts/qos/check_bench.py --fresh` to recheck the saved
pair. Inspect comparison.csv for differences in B0 to V1 order.
The comparator unit tests use temporary fixtures and do not measure RTL.
