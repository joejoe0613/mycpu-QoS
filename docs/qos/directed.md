# Directed DMA and transaction checks

From the repository root run `bash tools/qos/run_qos_audit.sh directed`.
The test uses the Forward core with RV32IM_Zicsr, H=0, w=0, synchronous
RAM, a 4 MiB RAM map and QOS_LOG=1. The same ELF runs on V0 and V1.

| Firmware case | Required observation |
| --- | --- |
| Mixed widths | Byte and halfword loads and stores preserve the other lanes of a word. |
| Invalid descriptors | Zero rows or columns, each misaligned address or stride, each low address, each late-row overflow or wrap, and two overlap cases give ERR and no DMA traffic. |
| Restart | Copy one word, verify MEIP and selective W1C. |
| Strided copy | Preserve source, padding and guards for three rows of 21 words. |
| Repeat | Reject a busy START, observe two completions and drain STOP. |

Only the strided copy is inside the MARK pair. It includes launch and polling.
Source and destination start 16 and 8 bytes before their page boundaries.
The first row splits into 2, 2, 16 and 1 words, the next two into 16 and 5.
Expect eight reads, eight writes, 63 beats per direction, 252 written bytes
and eight B responses. The programmed window changes while the copy runs.

The [software oracle](../../scripts/qos/copy_oracle.py) reconstructs
descriptors from the CPU MMIO log. It snapshots words stored by the CPU
before START, computes both page limits, and checks the ordered addresses,
lengths, data and strobes of every DMA read and write. A rejected descriptor
has no permitted transfers. A busy START cannot replace the running plan.
The repeat workload may stop partway through a subsequent copy. Firmware
checks guard words and memory after the engine stops. The oracle also checks
CPU reads of DMA-written memory until the CPU overwrites it.

The [parser](../../scripts/qos/parse.py) compares both MARK timestamps
against the retire log and checks the hardware deltas against the trace.
The [mutation tests](../../scripts/qos/test_audit.py) use temporary copies
of the V1 logs. See [counter and trace formats](marks.md#hardware-snapshots).
