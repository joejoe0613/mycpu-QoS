# AXI-RT reference behavior for the Chisel port

## Experiment

Run these commands from the repository root with Git, Bash, GNU Make, Python 3,
Verilator and a C++ toolchain. The Level 4 sweep does not need Bender.

```bash
git submodule update --init -- tools/qos/ref/
make -C tools/qos/ref run
python3 scripts/qos/check_ref.py
```

The full run repeats the smoke, budget and corner tests and then checks the
sweep before publishing four CSVs in [results/qos/ref](../../results/qos/ref/).
The separate target `make -C tools/qos/ref sweep` only generates the two
sweep traces under `build/qos/ref/sweep/`. It does not update recorded results.

The [driver](../../tools/qos/ref/sweep_cases.svh) sends one INCR burst after
each reset to the pinned AXI-RT unit (commit `50153a3`). It uses ID 1, address
`0x1000`, four bytes per beat, full write strobes and a 240-byte budget.
Each run holds the limit constant. The slave accepts downstream addresses
and write beats independently. It returns read data in order at one beat per
cycle when available and sends one OKAY B per completed write fragment.
A locally rejected transfer has no memory-side address handshake.

## Measured support for non-modifiable requests

The sweep covers reads and writes with AxCACHE 2 and 0, encoded AxLEN 0–15
and encoded limit 0–15. The 512 modifiable cases yielded 1,140 fragments.
For an original burst of N = len + 1 beats and a cap C = len_limit + 1,
the checker requires ceil(N/C) fragments starting at 4096 + 4*i*C bytes
for zero-based index i, with at most C beats in each. It checks one final
upstream RLAST or B for the original burst.

The other 512 cases yielded 900 downstream fragments. Read and write agreed
in all 256 non-modifiable cells. The matrix below summarizes the measured
[support.csv](../../results/qos/ref/support.csv). Rows give len and columns
give len_limit. Both axes use hex digits. S means split, P means passed whole
and E means local SLVERR.

| len / limit | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | A | B | C | D | E | F |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | P | E | E | E | E | E | E | E | E | E | E | E | E | E | E | E |
| 1 | S | P | E | E | E | E | E | E | E | E | E | E | E | E | E | E |
| 2 | S | S | P | E | E | E | E | E | E | E | E | E | E | E | E | E |
| 3 | S | S | S | P | E | E | E | E | E | E | E | E | E | E | E | E |
| 4 | S | S | S | S | P | E | E | E | E | E | E | E | E | E | E | E |
| 5 | S | S | S | S | S | P | E | E | E | E | E | E | E | E | E | E |
| 6 | S | S | S | S | S | S | P | E | E | E | E | E | E | E | E | E |
| 7 | S | S | S | S | S | S | S | P | E | E | E | E | E | E | E | E |
| 8 | S | S | S | S | S | S | S | S | P | E | E | E | E | E | E | E |
| 9 | S | S | S | S | S | S | S | S | S | P | E | E | E | E | E | E |
| A | S | S | S | S | S | S | S | S | S | S | P | E | E | E | E | E |
| B | S | S | S | S | S | S | S | S | S | S | S | P | E | E | E | E |
| C | S | S | S | S | S | S | S | S | S | S | S | S | P | E | E | E |
| D | S | S | S | S | S | S | S | S | S | S | S | S | S | P | E | E |
| E | S | S | S | S | S | S | S | S | S | S | S | S | S | S | P | E |
| F | S | S | S | S | S | S | S | S | S | S | S | S | S | S | S | P |

The [txn_supported implementation](../../tools/qos/ref/axi_rt/src/axi_gran_burst_splitter.sv#L101-L126)
returns early when len >= len_limit. Its comment restricts splitting of
non-modifiable INCR bursts to lengths above 16 beats. For this grid:

- **S, 120 cells**. Every len > len_limit is split despite the restriction.
  At limit 3 the unit splits a 16-beat read into four four-beat reads.
- **P, 16 cells**. Every len = len_limit passes whole.
- **E, 120 cells**. Every len < len_limit is rejected even though it fits.
  At limit 3 a two-beat read returns SLVERR on both beats. This is a separate
  support limitation. The comment on splitting alone does not specify which
  requests a slave must accept.

These results describe the reference. The planned CPU path bypasses
fragmentation and the DMA marks bursts modifiable. The Chisel comparison
must distinguish reference behavior from the intended port policy.

## Reading the traces

In [split.csv](../../results/qos/ref/split.csv), dir is R or W and all other
fields are decimal. Group by txn. Each accepted fragment has a zero-based
frag_index, byte address and AXI-encoded frag_len (beats minus one). Its
inclusive start_cycle and end_cycle mark downstream AR to final R or AW to B.
Rejected transactions use one row with frag_index, addr and frag_len all -1
and upstream request/completion cycles. The 2,280 data rows thus contain
2,040 fragments and 240 rejection records. Upstream fields repeat per
transaction. upstream_resp uses 0 for OKAY and 2 for SLVERR.
upstream_last_count counts accepted RLASTs for reads and B responses for
writes. Sample at rising edges. These cycles are testbench timings, not CPU
latency measurements.

The [budget trace](../../results/qos/ref/budget.csv) records pre-update state
with period_i = 63. B3 and B4 each accept an uncharged handshake. In the
[corner trace](../../results/qos/ref/integrated.csv), D2 changes the internal
WLAST on acceptance after three stalled cycles and D4 receives eight beats
with zero accepted upstream RLASTs after a live limit change. Matching these
observations does not establish protocol compliance. For the port, check
WLAST stability during stalls and keep the active limit fixed while earlier
responses are outstanding.

## Task 4A — Chisel port contract

This section defines the implementation and test interfaces. It makes no
claim about RTL equivalence. The reference is [AXI-RT v0.0.0-alpha.10](https://github.com/pulp-platform/axi_rt/tree/v0.0.0-alpha.10)
at `50153a346b753dc2bc7723c446656a43db35d02d`. The port directory is
[axirt](../../5-soc/src/main/scala/mycpu/soc/qos/axirt/). Keep the upstream
copyright, author and SHL-0.51 notices, source path, tag and a prominent
description of modifications in each translated file. The upstream
[LICENSE](../../5-soc/src/main/scala/mycpu/soc/qos/axirt/LICENSE) applies
to the translated modules. Other MyCPU code retains its existing license.

| Planned module | Upstream file | Responsibility |
|---|---|---|
| RtCounter.scala | src/axi_rt_unit_counter.sv (module ax_rt_unit_counter) | One directional budget and period counter |
| FragSeq.scala | src/axi_gran_burst_splitter.sv | One original DMA burst, one downstream fragment outstanding, response reconstruction |

### Integration boundary

In Soc.scala keep the CPU adapter on port.io.cpu and ram.io.d on port.io.mem.
Leave base, V0 and V1 unchanged. For V2 variants, insert FragSeq between
regs.io.dma (DmaEngine via DmaControl) and port.io.dma. QosPort remains
the only RAM data master. Reuse the existing AXI bundles and PortSettings.

| Proposed signal | Direction relative to FragSeq | Meaning |
|---|---|---|
| up | Flipped(new Axi4IO) | Original DMA transactions |
| down | new Axi4IO | Fragment transactions to QosPort |
| lenLimit | Input UInt(4.W) | Encoded V2 limit, 0 means one beat |
| candidateWrite, candidateValid | Output Bool each | Pending fragment before admission |
| candidateBeats | Output UInt(5.W) | Proposed size 1 through 16, zero when idle |
| admit | Input Bool | Permission for a new fragment, independent of downstream READY |
| readCharge, writeCharge | Output Bool each | Exactly down.ar.fire or down.aw.fire respectively |
| chargeBytes | Output UInt(7.W) | Four times the accepted fragment size, up to 64 bytes |

Candidate metadata must be available before admit. Never derive permission
from the resulting handshake. Save a stalled offer until accepted. QosPort
may see a DMA offer while the CPU wins arbitration. Its outside-window
fairness logic counts competing CPU starts and forces DMA at CPU_RUN_MAX=8.
Use that V1 arbitration for all V2 variants, including the forced event
output. Keep original-burst, fragment-start and charge events distinct.
A W-first grant can start a transaction but cannot charge an address twice.

### Policy and credit

| Policy | Size source | Admission |
|---|---|---|
| V2-b | Elaboration constant b in 1, 2, 4, 8, 16 | AXI-RT budget per direction |
| V2s | regs.io.lenLimit sampled for the next original AR or AW | Same as V2-b |
| V2q-b | Same fixed b | Require credit for the entire next fragment |
| V3 (Task 5) | New choice at each fragment boundary | Strict credit, wait on zero choice |

For V2s the limit is independent of shadow apply. Snapshot it when first
offering an original request and retain it through stalls and all fragments.
The primary protected setting is LEN_LIMIT=3 for four beats, restored to 15.
Each original read and write takes a separate snapshot. Consume active
settings from regs.io.active. Never use shadow values for live admission.
Read and write budgets are independent 32-bit byte counts. Disabled means
unlimited. Enabled with zero credit blocks a new fragment. Do not gate an
already offered address, remaining data or responses on later budget changes.

For V2q use the same mtime phase as the active window. Reload first on phase
zero, then debit an address accepted on that edge against the new period.
Reserve admission before offering AW or W, even when W goes first. A strict
fixed fragment that does not fit waits for reload without shrinking.
A permanently undersized budget cannot guarantee progress. Keep strict
accounting separate from the raw counter below.

### RtCounter interface and edge contract

Use parameterized widths for the 8-bit reference tests and 32-bit SoC
budgets. A period of P cycles uses the reload value P-1. Widen the
subtraction before encoding 65536 as 65535. Map active-low reference reset
to the Chisel reset in the comparison harness.

| Inputs | Outputs |
|---|---|
| enable, periodAbort, axHappening (Bool) | spent (Bool) |
| axBytes (7 bits), budget (BudgetWidth), period (PeriodWidth) | budgetLeft (BudgetWidth), periodLeft (PeriodWidth) |

The following rules use pre-edge values. Reset clears both counts and the
borrow bit. The raw counter exposes spent when budgetLeft is zero or the
borrow bit is set.

1. When periodLeft is zero or periodAbort is asserted, load period.
   Otherwise decrement on enable and hold when disabled.
2. When periodLeft is zero, reload budget and clear borrow, even if disabled
   or a charge coincides. Abort alone does not trigger a budget reload.
3. Otherwise subtract axBytes only on enable && axHappening && !spent.
   Retain the extra borrow bit and expose the low BudgetWidth bits.
   For example, 8 minus 16 yields 248 and spent in the 8-bit test.
   A blocked counter holds this state until reload.

Check raw behavior independently of upstream isolation. Track accepted and
charged bytes separately in the integrated test, especially B3 and B4.

### Fragment and response state

Support aligned INCR DMA words, size 2, ID 0, 1–16 beats, no 4 KiB
crossing. The CPU bypasses this logic. For a modifiable request compute
B = min(remaining, widened limit + 1). Emit AxLEN=B-1 and advance by
4B bytes per accepted address exactly once. Preserve size, burst, cache
and ID. Store the original and fragment beat counts separately. Never
recompute an offered payload from a live limit.

- Read: preserve data, ID and RRESP on each beat. Retire the downstream
  fragment on its accepted RLAST. Expose upstream RLAST only on the final
  original beat. Drain errors and let DmaEngine handle them.
- Write: obtain the address metadata before offering W. Allow AW and W
  to handshake independently, including W first. Track AW acceptance
  separately. Advance data only on W.fire. Preserve WDATA and WSTRB.
  Drive WLAST on the last beat of each fragment and hold it while stalled.
  Check the original WLAST separately. Consume intermediate B responses,
  accumulate any SLVERR, and return exactly one stable upstream B containing
  the merged status, including the last response.
- At a fragment boundary, allow a new grant on the accepted RLAST or B
  edge. Route the retiring response using the old owner. Avoid an extra
  request-only state when the next fragment is ready. A stalled response
  cannot release the port. Check all R→R, R→W, W→R and W→W combinations.

### Differences and verification plan

| Case | Reference evidence | Chisel requirement |
|---|---|---|
| Non-modifiable subset | support.csv shows split above the limit and SLVERR below it | Forward whole without fabricating SLVERR. Only those exact cells may differ. Propagate real RAM errors. |
| Limit changes | D4 loses the original RLAST | Freeze original V2 limit and each offered fragment length |
| Stalled last W | D2 changes WLAST on acceptance | Hold all offered bits stable through READY |
| Transaction timing | Reference can queue addresses | Serialize fragments and compare ordered transfers. Check SoC timing separately. |

### DMA handoff at zero gap

[DmaEngine](../../5-soc/src/main/scala/mycpu/soc/qos/DmaEngine.scala)
offers AW and the first W on a successful RLAST transfer. A one-word burst
forwards RDATA directly. AW and W can stall independently. On a successful
B transfer it offers the next AR if work remains, including repeat. STOP
prevents a new transaction but preserves an already offered AR. A failed
read suppresses the write and a failed B suppresses the next read.

Run `bash tools/qos/run_dma_integration.sh` and open
`gtkwave build/qos/dma-integration/handoff.{vcd,gtkw}` in Bash.
With H=0 and w=0, the 33-word copy uses 16+16+1 beats. The last R of each
burst coincides with AW and the first W. The first two B transfers coincide
with AR. First AR to final B takes 66 cycles. The CSV counts 71 cycles
from START through BUSY deassertion, including setup and completion.
The VCD checker also verifies the copy, stop, V0 and V1 cases.

The Task 2 prediction retains the two direction-change delays modeled at
c815628. Keep it frozen. Refresh RTL measurements and timing calibration
before drawing performance conclusions and report prediction errors in
`model-errors.md`.

### Reproduction and handoff

From a full checkout with the pinned reference submodules initialized:

```bash
bash scripts/qos/check_order.sh
make -C tools/qos/ref check-pins
python3 -B scripts/qos/check_ref.py
python3 -B scripts/qos/port_vectors.py
```

The last command generates expected Chisel transactions under
`build/qos/port-contract/` from the Task 1 grid. The tables describe the
intended port behavior, not hardware measurements. The support matrix has
256 cells shared by R and W. The 240 exceptional cells account for 480
directional cases. Do not waive all non-modifiable comparisons.

In Task 4D run 10 seeds of 100,000 transactions each with independent
backpressure, a timeout, per-seed len × len_limit coverage and ordered
payload and count comparisons on all five channels. Keep the stimulus
limit fixed while either side is busy. Compare both counters cycle by
cycle on identical events. Directed live-limit and stall tests remain
separate. In Task 4G check all 860 fixed runs. For the 840 WFI rows require
absolute relative throughput error at most 5% per positive measurement
and exact zero for measured zero. Report V2s separately.

## Task 4B — Standalone counter checks

Run `bash tools/qos/run_rt_counter.sh` after initializing the Task 1
submodules. This checks the pins and license, runs RtCounterSpec and emits
the Chisel counter into build/qos/rt-counter. The Verilator harness drives
the emitted module and ax_rt_unit_counter from the same inputs. It samples
periodLeft, budgetLeft and spent one nanosecond after each rising edge.
Reset comparisons are edge-based. The harness does not test asynchronous
assertion between edges.

Each width pair (period/budget 8/8 and 16/32) gets 21 directed cycles and
10,000 deterministic xorshift cycles starting at 0x4b2026ab. A separate
8-bit replay records just the first 17 cycles. Open it from the repo root.

```sh
gtkwave build/qos/rt-counter/counter.vcd build/qos/rt-counter/counter.gtkw
```

| Rising edge (ns) | Expected state after the edge |
|---:|---|
| 15 | Load 24 bytes and period 3 while disabled |
| 25, 35 | Two charges of 16 leave 8, then 248 with spent high |
| 45 | Block a charge while spent, period reaches zero |
| 55 | Expiry restores 32 bytes and clears spent |
| 65 | Exact exhaustion leaves 0 with spent high |
| 95 | Reload 64 bytes |
| 105, 115 | No event, then disabled. Both keep 64 bytes |
| 125 | Abort loads period 5 and a simultaneous debit leaves 48 bytes |
| 135 | Disabled abort reloads period 1 and preserves 48 bytes |
| 145, 155 | Debit to 40 and period zero, then reload 96 despite a charge |

This compares one raw counter. Admission, isolation and per-direction
wiring remain separate integration checks. The splitter comparison is
covered by the Task 4D plan above.

## Task 4C-1 — Fragment address control

[FragSeqCtrl](../../5-soc/src/main/scala/mycpu/soc/qos/axirt/FragSeqCtrl.scala)
is the shared address sequencer for the FragSeq wrapper. It handles
one original request and one outstanding fragment at a time. It has no
R/W data path or B merger yet. Its tests inject retirement explicitly.

| State | Stored information | Next action |
|---|---|---|
| idle | No outstanding work | Accept an original address and offer its first fragment on the same cycle if admitted |
| pending | Saved metadata, cap and unissued beats | Wait for permission or hold an existing offer until accepted |
| inflight | Active fragment metadata and next address | Wait for retire, then allow the next issue on that edge |

- request.fire captures the direction, address and encoded limit once per
  original burst. It can buffer a request before downstream admission.
- candidate exposes the proposed size before admission. For cache bit 1
  set, take min(unissued beats, lenLimit+1). Otherwise pass the original
  whole. Widen before adding one so a limit of 15 becomes 16.
- issue.fire represents one downstream AR or AW handshake. This alone
  advances the byte address by four times the issued beats and charges the
  matching direction. Once offered, VALID and payload survive changes in
  admission and in the live limit. A stalled offer consumes no credit.
- active describes the old owner even on a handoff edge. Drive retire only
  on its accepted downstream RLAST or B. done marks the final retirement
  of this original burst. It is independent of DMA descriptor completion.
  FragSeq backpressures final retirement
  when the upstream interface stalls.

Run from the repository root with the pinned submodules initialized.

```bash
bash tools/qos/run_frag_ctrl.sh
gtkwave build/qos/frag-ctrl/control.vcd build/qos/frag-ctrl/control.gtkw
```

The runner regenerates the 4A vectors and requires CSV comparison in addition
to the Scala arithmetic checks. Running the Scala suite alone omits the CSV
cross-check unless QOS_FRAG_PLAN is supplied. The four handoff pairs use
synthetic retire pulses. Real channel timing is a later integration check.

In the directed trace, sample issue_valid && issue_ready on rising edges.
The limit changes from 3 to 0 after the read is accepted. The read retains
its old cap. The next write uses the newly sampled one-beat cap.

| Direction | Address | AxLEN | Charge bytes | Final fragment |
|---|---|---:|---:|---|
| R | 0x1000 | 3 | 16 | no |
| R | 0x1010 | 3 | 16 | no |
| R | 0x1020 | 1 | 8 | yes |
| W | 0x2000 | 0 | 4 | no |
| W | 0x2004 | 0 | 4 | yes |

The third read fragment is delayed by admission. The write request is
accepted on final read retirement even though its first AW offer stalls.

## Task 4C-2 — Read fragmentation and response forwarding

Run `bash tools/qos/run_frag_read.sh` from the repository root. It runs
the control and read suites and exports two views in `build/qos/frag-read`.
The original 4C-2 stage held writes off. This suite still drives only reads.

The upstream AR handshake captures the original length and limit. An
accepted downstream AR charges four bytes per beat. Only accepted R beats
decrement the original remaining count. Forward data, ID and RRESP on each
beat, including errors. Retire a fragment on downstream RVALID && RREADY
&& RLAST. The upstream last flag stays asserted while the final beat stalls.
Done requires the final transfer. If a new original AR arrives on that edge,
its length initializes the next count while the old count drives RLAST.

- In `read.vcd`, the ten-beat request keeps its four-beat cap after the
  live limit changes. AR addresses 0x1000, 0x1010 and 0x1020 have lengths
  3, 3 and 1. The next AR transfers on beats 4 and 8. Only beat 10 has
  upstream RLAST. The three charges are 16, 16 and 8 bytes.
- In `stall.vcd`, the first AR remains stable after admission is withdrawn.
  Beat 2 stalls for three cycles and beat 4 stalls for two. Beats 1 and 4
  carry SLVERR. Count a transfer only when VALID and READY are both high.

The read sweep ends at the top of the 32-bit address space. It covers both
cache choices, 16 lengths and 16 caps, yielding 512 requests, 826 accepted
downstream addresses and 4352 data transfers. Non-modifiable reads stay whole.

## Task 4C-3 — Write fragmentation and response merging

Run `bash tools/qos/run_frag_write.sh` from the repository root with the
reference submodules initialized. This runs the control, read and write
suites. The two GTKWave views live in `build/qos/frag-write`. The wrapper
is tested in isolation. Counter and SoC wiring remain separate.

FragSeq accepts one original address at a time. AW has priority if both
addresses are offered. The sequencer saves the limit on acceptance.
Downstream AW and W may transfer independently once the fragment has
been admitted. A stalled AW remains offered even if admission changes.
Charge exactly once at AW transfer, including when W finished first.

The data path forwards WDATA and WSTRB and counts only W transfers.
It compares the next count with the fragment length to generate WLAST.
The source checker independently verifies the original WLAST. After the
fragment fills, W waits for its B response. On an accepted B the next
fragment may start immediately with count zero.

Intermediate B responses are consumed even with upstream BREADY low.
For the OKAY/SLVERR subset, any SLVERR is sticky through the original
write, including a failure on the final response. The final B is held
by the downstream target until accepted upstream. Only this handshake
sets done for the write and clears its accumulated error.

### Directed traces

Sample VALID and READY together at rising edges. Ignore payloads without VALID.

| Trace | Expected observations |
|---|---|
| write | 10 words at 0x2000 split into 4, 4 and 2. AWLEN is 3, 3 and 1. Charges are 16, 16 and 8 bytes. Downstream WLAST transfers on beats 4, 8 and 10. Only the third B reaches the DMA. |
| stall | The first fragment finishes W before AW. Its stalled WLAST stays high. SLVERR followed by OKAY produces one upstream SLVERR held for two stalled cycles before acceptance. |

Other tests cover errors in each fragment, recovery on the next original,
and W-to-W, W-to-R and R-to-W handoffs. The read suite covers R-to-R.
The write sweep checks both cache choices, all 16 lengths and 16 caps
at the top page boundary. It expects 512 originals, 826 fragment AW
transfers and 4352 W transfers, including whole non-modifiable bursts.

## Task 4C-4 — Fragmentation against QosRam

Run `bash tools/qos/run_frag_ram.sh` with the reference submodules initialized.
The runner checks the pinned dependencies, regenerates the 4A vectors and
runs the control, read, write and RAM suites. It exports a measured
`frag-ram.csv`, a test log and two GTKWave views under `build/qos/frag-ram/`.

The test-only FragRamHarness connects FragSeq directly to the data port
of an 8192-byte QosRam. Admission stays high. No counter, CPU arbiter or
SoC is attached. A software word map applies the original byte strobes
and checks every valid read beat, including stalled beats. On each original
completion the next address must transfer on the same rising edge when
another request is queued. The same rule holds between fragments.

| Case | Memory | H | Wait | Check |
|---|---|---:|---:|---|
| copy | synchronous | 0 | 0 | Write and read ten words at 0xfd8 with a four-beat cap. The last word is at 0xffc. |
| fault | synchronous | 2 | 1 | Reject one write fragment and one read fragment, stall both response channels, verify memory and retry. |
| mask | combinational | 1 | 1 | Apply all 16 WSTRB masks, write with cap 3 and read with cap 5. Check guards at 0xfbc and 0x1000 and all four direction changes. |
| sweep | synchronous | 0 | 0 | Write and read every length and limit from 1 to 16 for cache 2 and 0, ending exactly at the page boundary. |

In the fault case only, the harness overrides SIZE to 1 at address 0xff0
after the FragSeq protocol monitor. The RAM subset assertion is disabled
for this case so QosRam can handle unsupported requests. Its handshake
and LAST monitors remain enabled. The RAM returns SLVERR and suppresses
the failing stores. The next fragment at 0xff8 succeeds. A clean read
checks both untouched and updated words before a fresh write and read.
No original request crosses 4 KiB.

In the CSV, AW and AR count accepted fragment addresses. B counts RAM
responses. Charge bytes include reads, writes and rejected transfers at
the address handshake, regardless of WSTRB. Handoffs count original
transactions sharing the previous completion edge. W stalls include
waiting for an intermediate B. The error columns count accepted RAM
B responses and R beats with SLVERR. The copy and fault views use
Fire and Last pulses for downstream transfers. For upstream signals
sample VALID and READY together.

## Task 4D — DMA budget admission and differential checks

[BudgetGate](../../5-soc/src/main/scala/mycpu/soc/qos/axirt/BudgetGate.scala)
wraps FragSeq. Connect its upstream AXI port to the DMA and its downstream
port to the V1 arbiter in the SoC integration step. This stage keeps the
existing SoC untouched. Supply the active PortSettings, mtime and LEN_LIMIT.
The window enable and the two quota enables are independent.

| Constructor | Policy | New fragment |
|---|---|---|
| `new BudgetGate(b)` | V2-b | Positive raw credit |
| `new BudgetGate()` | V2s | Same, with a per-original limit sampled on first VALID |
| `new BudgetGate(b, strict = true)` | V2q-b | Entire candidate fits the effective credit |

Fixed caps are 1, 2, 4, 8 or 16 beats. A non-modifiable burst stays whole.
An enabled zero quota blocks. A disabled direction bypasses its quota.
A pending original can be accepted upstream while downstream admission
waits. Only AR/AW transfers produce acceptedR/W and bytes. Debit flags
indicate a counter update, not a W beat or a new DMA descriptor.

### Accounting choices

- V2 and V2s use one RtCounter per direction. Disabling resets that
  direction. The first enabled edge loads its budget and P-1. Positive
  credit permits a final oversized fragment. Borrow keeps spent asserted
  even when the low bits wrap. On expiry, reload wins over a coincident
  address (B3). After exhaustion, a new offer waits instead of repeating
  the reference B4 extra handshake. These counters run in clock cycles.
- V2q uses separate banks with the active power-of-two period and mtime
  phase. Load on enable or entry to phase zero, then subtract a same-edge
  address. Holding mtime at zero does not refill it repeatedly. Never
  shrink a fixed fragment to spend a short remainder. A quota smaller
  than the fragment can block it indefinitely.
- The sequencer has a single reserved slot. Admission precedes both AW
  and W. A promised offer survives budget changes. A stalled address is
  charged in its acceptance period. If an active reconfiguration reduces
  strict credit below an already promised amount, complete the transfer
  and saturate the bank at zero. This exception can exceed the new quota.
  Keep quota settings fixed during measurements. A spent bank does not
  block remaining data or responses.

### Reproduce

Run from the repo root with the pinned submodules initialized.

```bash
# Standalone simultaneous comparison (quick smoke or full evidence)
make -C tools/qos/ref diff-quick
make -C tools/qos/ref diff

# Broader regressions, including the same comparison
bash tools/qos/run_budget.sh quick
bash tools/qos/run_budget.sh full
```

The budget runner in quick mode runs the two budget suites and one 1024-transaction grid. Full adds
the 4B and 4C regressions and runs 10 seeds of 100000 original transactions.
Both modes overwrite build/qos/budget outputs. Use the full run for evidence.
The runner emits the V2s SystemVerilog and uses Verilator with assertions.
A 4096-cycle timeout applies to each transaction. The accepted payload and count
checks are independent of timing.

Each seed permutes all 1024 direction × cache × LEN × limit combinations
before random sampling. [tb_diff.sv](../../tools/qos/ref/tb_diff.sv) records
coverage for each seed. The driver holds the request parameters until
both lanes finish.
It varies address and W readiness independently, inserts R/B source delays
and applies independent R/B backpressure. DMA W remains continuous. Both
the pinned splitter and Chisel run against the same ordered data and
fragment oracle. They can complete on different cycles. For cache 0 only,
the reference splits above the cap and responds SLVERR below it. Chisel
forwards whole in both cases. The checker reconstructs expected totals
from the measured coverage and Task 1 support table. It compares accepted
transfers. The separate stall tests check the Chisel WLAST hold behavior.

Two pinned ax_rt_unit_counter instances consume exactly the Chisel address
events with identical enable, byte, budget and period inputs. Each cycle
checks period, balance, spent and debit eligibility. P is 256 and read/write
quotas are 100/132 bytes. This compares the splitter and counters separately.
The timing of an entire reference AXI-RT unit is outside this comparison.
The cycle column counts shared clocks, including the idle drain edge.
The C++ driver compares ordered responses, addresses and W beats across
lanes. The SV assertions check AxSIZE, AxBURST and AxCACHE on each transfer.
For a reference split, check WLAST per lane and compare W data and masks
directly. For a reference rejection, check SLVERR and zero downstream
transfers on that lane and check the whole burst on the port.
Do not use it as a throughput measurement.

- diff.csv records per-seed counts and distinguishes accepted and debited
  address bytes. coverage.csv records hits per cell per seed.
- ram.csv records accepted AR bytes for continuous four-beat reads on
  synchronous QosRam with H=0, wait=0. Three 256-cycle periods use a
  32-byte V2q-4 quota. The fourth disables read limiting. Each returned
  word is checked. The measurement counts addresses, so the final R beat
  at the next boundary is checked separately.
- raw.vcd shows exact exhaustion and reload. strict.vcd shows a 16-byte
  request waiting with 8 bytes left. write.vcd shows W before AW and a
  quota change while the address is stalled. Open each with its matching
  GTKWave file. The short raw trace uses P=8 for visibility. The register
  interface still requires periods from 256 through 65536.
