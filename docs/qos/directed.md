# Task 3G-2 | Directed DMA firmware

Run `bash tools/qos/run_directed.sh` from the repository root. It builds
one RV32IM_Zicsr ELF for both Forward models with H=0, w=0, synchronous RAM
and grant logging disabled. B0 has no DMA MMIO region. The explicit
`qos-directed` target keeps this firmware out of the default software suite.

The CPU polls STATUS with a finite limit. Machine interrupts stay masked.
Reading mip.MEIP tests the pending level, without entering an ISR.

| Case | Expected result |
| --- | --- |
| Zero rows, unaligned destination, overlapping rows | Each reports ERR only, both buffers unchanged, W1C clears ERR |
| Restart after rejection | One word copied, DONE and MEIP survive an unrelated W1C, then clear together |
| Three strided rows | 63 words copied, source, padding and guards preserved, no MEIP |
| Repeat and busy START | DONE reappears after W1C, retrigger adds ERR, clearing ERR preserves DONE, STOP drains to idle |

The strided test uses 21 words per row, source and destination strides of
108 and 116 bytes, and a gap of three cycles. The first row starts 16 and
8 bytes before the respective 4 KiB boundaries. The planner should split it
into 2, 2, 16 and 1 words. Firmware checks the final image of both 1120-word
buffers. It does not observe individual AXI bursts.

Only the strided test has a MARK pair. Descriptor setup and buffer verification
are outside it. The interval includes CPU launch and polling with the DMA IRQ
disabled. Use the [MARK conventions](marks.md) to interpret the CSV.
These correctness tests impose no equality or speedup requirement on V0/V1.

Each successful model produces a .stdout, .stderr, .marks and .csv file under
`build/qos/directed/`. The checker requires a successful exit, all six case
lines in order, one complete MARK pair and a matching HPM report.
