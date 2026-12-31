# Task 2F — CPU deadlines and DMA burst size

Run from the repository root with Python 3 and the checked-in 2E calibration and replay data.
No RTL rebuild or third-party Python packages are required.

```sh
bash tools/qos/run_sweep.sh primary
SWEEP_JOBS=4 bash tools/qos/run_sweep.sh all
```

The default is primary with two workers. The full run includes the primary case.
Both run the five model test suites first. Output stays under
`build/qos/sweep/primary/` or `build/qos/sweep/all/`.

| File | Meaning |
| --- | --- |
| runs.csv | One row per scheduled configuration and offset, 44 primary or 1,932 full |
| summary.csv | Worst CPU metrics and arithmetic mean DMA write rate over four offsets |
| comparison.csv | V3 and fastest eligible fixed configuration per point |
| sensitivity.csv | Separate primary V3 experiment with limits 3, 4, 5 and control 6 |
| dma-only.csv | DMA-only control without CPU interference |
| primary.svg | Primary comparison with a separate exploratory section |

## Experiment

Keep the 43 planned points in grid.json. The 36 core combinations use H in
{0,1,2,4}, window length in {1024,2048,3072} and LAT_MAX in {6,10,18}.
Seven slices vary wait, guard, quota, background or DMA gap. Use the same
four launch offsets across policies at each point, including the calibrated
V1 E-1 offset. Other policies need not handshake at E-1. Reuse identical
schedules while retaining every planned row.

- V0 uses round robin. V1 prioritizes CPU in the window and caps consecutive
  CPU starts outside it. Both use unsplit DMA bursts.
- V2 fixes the fragment limit at 1, 2, 4, 8 or 16 beats.
- V2s models a software limit of Bc beats during protection and 16 otherwise.
  Sample the limit separately for each original read and write burst.
  Schedule the timer A = H + 16(1+w) + G + L_isr cycles before the window,
  with lead adjustments of -8, 0 and +8. Assume writes take effect L_isr
  cycles after the timer or window end. This optimistic approximation omits
  extra ISR bus traffic and needs firmware validation.
- V3 uses the 2D selector. In the window, require H + b(1+w) <= LAT_MAX.
  Outside, account for time to the next window and guard. Respect remaining
  beats and available credit. Wait if no candidate fits.
- With finite quotas V2q and V3 enforce strict fragment credits. V2 and V2s
  can start a fragment on positive credit. V0 and V1 ignore quota.
  These rules approximate admission and do not model full in-flight isolation.

## Reading results

Task 2G corrected the earlier constant two-beat V2s limit to the largest
legal size Bc for each point. The primary setting now uses four beats.
The sweep summary below screens deadlines and uses writes only. See
[the original prediction](prediction.md) for the combined beat metric
and in-window task latency test used for ranking.


A job misses if unfinished or if completion minus release exceeds the deadline
derived from the idle trace. Eligibility requires FIT and zero misses at all
four offsets. A reported worst miss count is the largest count in a single
200-job run. The mean write rate averages the four ratios of DMA write bytes
to measurement cycles. Compare against V2q on finite quotas and V2 otherwise.
Leave gain blank when either side is ineligible. LAT_MAX limits DMA fragment
service time. CPU request latency and whole-job response are separate metrics.

The full checker compares 344 V0/V1 rows with the prior 2E model output.
This checks model consistency. The 2E interrupt and loop approximations
remain, including completion-count differences under wait states.
The new policies still need RTL testing.

At H=2, w=0, window=2048 and deadline=1090 cycles, limit 6 permits four
beats and V3 misses 200 jobs in the worst phase. Fixed two beats meets
the deadline and averages 0.89396402 B/cycle. In a separate follow-up,
limits 4 and 5 both permit two beats inside the window and reach
1.24996864 B/cycle with zero misses. Keep these post hoc points separate
from the planned grid. Validate them with the same offsets and CPU workload
in RTL before reporting a hardware gain.
