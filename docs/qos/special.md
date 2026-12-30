# Task 2E-4 | Timer overlap and polling estimates

Run `bash tools/qos/run_special.sh` with Python and Git. It rebuilds the
[2E-3 replay](replay.md), checks it against the committed reference and
writes three CSVs under `build/qos/replay-extended/`. The original 2E-3
reference stays unchanged. No RTL changes are needed.

- `replay.csv` retains 86 idle and 328 WFI comparisons and adds 16 estimates.
- `special.csv` isolates the estimates, predicted completions, interrupt
  counts during foreground work and CPU RAM access counts.
- `sensitivity.csv` changes the gap before each job's first table read by
  −1, 0 and +1 cycle for the eight wait1 rows. Zero is the published model.

## Timing assumptions

The shared-port simulator accepts a CPU coroutine. It holds a request until
grant and sends the response cycle back before asking for another request.
This preserves backpressure and the registered DMA turnaround.

The periodic binary has 109 idle accesses per period. The model splits this
template into 21 interrupt accesses, five dispatch accesses, 80 payload
accesses and three finish/poll accesses. The opening MARK falls after the
first nine accesses. The closing interrupt issues no job. This layout is
specific to the measured firmware. Instruction timing between accesses
remains an approximation.

**IRQ_MODEL.** At w=1 the next timer release can arrive during a job.
Check the timer at enabled access boundaries, issue the handler, then
resume the remaining work. A queued job bypasses the extra WFI polls.
The model has no cycle-accurate pipeline or instruction fetch replay.
A job finishing after the 200-period cutoff counts as late and is excluded
from response P99, following the firmware rule. The RTL phase runner
required 200 completions. Compare the two completion columns separately.

**LOOP_MODEL.** Between jobs the CPU polls pending and ended, reads a
background word and writes the incremented value. The four estimated
response-to-request gaps are 3, 6, 5 and 2 cycles. The smallest common
startup phase matching the four measured V1 first-AR edges is 7 cycles.
Reuse it for V0. The first-AR fit is calibration. The polling gaps are
assumptions, not a measured background trace. Neither workload uses measured
streaming CPU wait, throughput, P99 or miss counts to schedule requests.

## Results at e8a6896

| Slice | Cases | P99 MAE / max (cycles) | CPU wait MAE (cycles) | DMA write MAE (B/cycle) | Completion mismatches |
| --- | ---: | ---: | ---: | ---: | ---: |
| wait1 | 8 | 6 / 7 | 1598.25 | 0.00021124 | 4 |
| loop | 8 | 1 / 1 | 248.25 | 0.00000488 | 0 |

At offsets 1025 and 2055 for both policies, wait1 predicts 199 completed
jobs versus 200 in RTL. Both still miss all 200 deadlines. A one-cycle
earlier first load restores 200 predicted completions in the sensitivity
run. This does not establish that RTL issues one cycle earlier. Retain the
unmodified result. Treat these two slices as estimates when ranking future
policies. The coverage message checks bookkeeping, not prediction accuracy.

## Optional RTL diagnosis

On a host with the T5 toolchain, run `python3 -B scripts/qos/probe_special.py`
separately from other phase runs. It reuses the phase build directory and
captures V1 wait1 at offsets 0 and 1025, comparing a matching and mismatching
case. Allow space for a temporary observation trace. The histogram in
`build/qos/phase/diagnostic/first-load.csv` measures the gap from the previous
RAM response to each job's first table issue. The idle reference has a
35-cycle gap. Inspect interrupt timing and the access traces before changing
the timing model. This probe is optional and does not alter replay inputs.
