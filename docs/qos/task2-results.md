# Task 2 | Model results and handoff

The [original prediction](prediction.md) fixes the expected outcomes before
controller RTL. Follow its point links for all 1,932 offset records. The
[configuration table](../../results/qos/model/prediction-summary.csv) and
[point comparison](../../results/qos/model/prediction-comparison.csv) are
machine-readable. Keep the original files in history. Publish later revisions
under new names and continue to report the original errors.

## Main finding

At H=2, w=0, P=4096, WIN_LEN=2048 and LAT_MAX=6, a four-beat fragment
occupies the port for six cycles. The CPU-first bound is eight cycles.
Meeting it still allows repeated stalls across 80 payload accesses, plus
interrupt and dispatch delays. The job deadline is 1,090 cycles.

| Policy | Mean R+W beats/cycle | Worst in-window task latency | Worst job | Worst misses / 200 |
|---|---:|---:|---:|---:|
| V1 | 0.796879 | 19 | 2235 | 200 |
| V2-2 | 0.446984 | 6 | 1051 | 0 |
| V2-4 | 0.592287 | 8 | 1336 | 200 |
| V3 | 0.692380 | 8 | 1334 | 200 |

V3 is ineligible at the primary point. No scored primary throughput gain or
hardware-necessity claim follows. The corrected V2s model uses Bc=4 at this
point. All three leads miss 200 jobs in the worst phase. Discard the earlier
zero-miss conclusion for V2s with the constant two-beat limit.

Across 43 points, six have deadlines exceeding their windows, 34 further
points fail V3 eligibility, and three allow comparison. All three have
H=0 and LAT_MAX=6. The predicted difference from V2-4 is about -0.0002%.
With no setup cost, splitting alone offers no ideal rate advantage.

An exploratory limit of 4 at the primary geometry gives 0.624985 beats/cycle,
zero misses and a worst job of 1,050 cycles. The 39.82% difference relative
to V2-2 is a follow-up hypothesis outside the locked grid. It cannot
replace the primary result. Reproduce it with the sweep runner in [2F](sweep.md).

## Evidence and limits

- The [selector](../../scripts/qos/model.py) checks 16 down to 1 beats.
  T(B) = H + B(1+w). Require T(B) <= LAT_MAX inside, T(B)+G <= S outside,
  and enough remaining beats and directional credit. Wait if nothing fits.
- [WFI replay](replay.md) matched miss counts on 328 streams and had at most
  one cycle of P99 error. Those streams all missed the deadline. Accuracy near
  the transition still needs measurement. [Special cases](special.md) retain
  polling and preemption approximations, including four completion discrepancies.
- The 344 V0/V1 controls check consistency with the earlier model. The
  1,932 rows are predictions. No V2, V2s or V3 hardware measurements enter them.
  The V2s store delay uses calibration and omits extra handler traffic.
- The MARK interval is half-open. Count R and W handshakes separately.
  The software profile identifies 80 task accesses per job. All RAM accesses
  contribute to RAM P99. A missing population gets NA. Misses include unfinished
  jobs. Compare mean throughput and worst timing over the four offsets.

## Reproduction

Use a full checkout, Bash, Git and Python 3.10 or later. From the root run

```sh
bash tools/qos/run_task2.sh audit
SWEEP_JOBS=4 bash tools/qos/run_task2.sh full
```

Audit checks the history in progress mode, independent selector results,
unit tests, calibration, prediction tables and Markdown. Full regenerates
the selector, DMA controls, contention fixtures, replay and forecasts.
The six synthetic cases are fixtures. The model command
`python3 -B scripts/qos/model.py --predict --jobs 4` creates a missing initial
snapshot or compares against an existing snapshot without replacing it.

Commit the prediction before any controller implementation. Then run
`bash scripts/qos/check_order.sh` without the progress flag. Repeat after
the controller commit to verify strict ancestry. Compare measured V2-b WFI
throughput with each prediction before interpreting V3. The relative error
gate for positive measurements is 5% per row.
