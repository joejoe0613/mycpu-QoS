# Task 2E-3 | Replay the measured WFI access stream

Run `bash tools/qos/run_replay.sh` from the root of the repository. Only Python
and Git are needed. The runner checks the original DMA and contention fixtures,
the new replay tests and the Task 3 inputs. It writes
`build/qos/replay/replay.csv`. No simulator builds or new calibration runs are
required. The input revision is `2eaef3e`.

## Aligning the clocks

The [CPU profile](../../results/qos/cpu-profile.csv) contains five idle traces
with 21,800 RAM accesses each. Within a job the next valid time is the previous
simulated response plus the measured gap. Reusing the original issue time
would hide blocking. Adding the idle sleep gap after a delayed response would
instead delay every following release.

The adapter locates WFI wakes from long gaps, verifies the repeating interrupt
prologue and anchors each wake to its scheduled period. The first MARK cuts
off nine RAM accesses. The adapter reconstructs that prefix from a regular
wake, excludes it from counted CPU waits and includes the closing IRQ prefix.
The same prologue-to-MARK delay approximates both MARK boundaries. An idle
replay must reproduce every issue time relative to MARK.

The idle records constrain the sum of two unobserved delays. For this firmware
the model splits that sum evenly between release to first ISR access and final
result response to job finish, using 9 + 2w cycles each. This is an estimate.
In particular, matching idle P99 is a calibration check. No streaming wait,
P99 or miss counts enter the scheduling logic.

The local origin is E minus one period. The DMA trigger precedes the first
eligible AR by four cycles. Offset 4091 therefore gives AR at 4095 relative
to that origin, one cycle before E. The measured handshake checks this
prediction. The engine issues AW one cycle after RLAST and the next AR one
cycle plus GAP after B. The port still permits a different owner to take
over on the response edge. The original synthetic fixtures retain their
previous scheduling convention. V0 and V1 use whole bursts, so settings
that differ only in a fragment limit, guard or quota can share a replay.

## Reading the output

Each [phase record](../../results/qos/phase.csv) has one matching row.
The signed difference is model minus RTL. CPU wait is accumulated over
the MARK interval. Model maximum wait is per access and has no matching
maximum in the phase CSV. Write rate counts four bytes per W handshake.
Response P99 uses nearest rank over 200 jobs. Finishing exactly at the
deadline passes. Window fit only compares the deadline to the window size.

| Status | Rows | Scope |
| --- | ---: | --- |
| IDLE | 86 | Check the timing anchors and zero contention |
| REPLAY | 328 | Compare whole-burst streaming with WFI |
| IRQ_OVERLAP | 8 | At w=1 the next timer interrupt can interrupt the preceding job. A preemption model is needed. |
| NO_LOOP_TRACE | 8 | Loop mode issues background accesses missing from the idle WFI trace. Capture these separately. |

The last two groups retain RTL observations. Their job and traffic predictions
are blank and excluded from error statistics. The initial AR remains available
for the overlap cases. The 43 measured V1 E-1 checks are input validation.
They include the loop point, for which this model does not predict arbitration.

## Results for the committed calibration

| Metric | Mean absolute error | Maximum absolute error |
| --- | ---: | ---: |
| Accumulated CPU wait (cycles) | 90.348 | 210 |
| Job response P99 (cycles) | 0.585 | 1 |
| Miss count per 200 jobs | 0 | 0 |
| DMA write bytes per cycle | 0.00000675 | 0.00001298 |

These are row-weighted errors on 328 streaming rows. Repeated configurations
are correlated. All scored streams missed all 200 deadlines, so agreement
does not establish accuracy near the deadline threshold. At the primary V1
boundary the measured and predicted waits were 267636 and 267643 cycles,
and response P99 was 2232 and 2233 cycles. This check covers the current
WFI firmware and whole-burst policies. It does not validate fragmented DMA.
