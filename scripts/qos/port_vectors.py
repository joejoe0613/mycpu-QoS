# SPDX-License-Identifier: MIT
"""Task 4A. Generate expected address and completion records, not RTL results."""
import csv
from collections import Counter
from itertools import groupby

from check_ref import REF, ROOT, SPLIT, SUPPORT, check_split, read_table, require

SOURCE = ROOT / "results/qos/ref"
OUT = ROOT / "build/qos/port-contract"
PORT = ROOT / "5-soc/src/main/scala/mycpu/soc/qos/axirt"


def fragments(addr, length, limit, cache):
    """Input and output lengths are encoded. Only cache bit 1 permits splitting."""
    require(0 <= length <= 15 and 0 <= limit <= 15, "invalid length")
    require(0 <= addr < 2**32 and addr % 4 == 0, "unaligned address")
    require(addr % 4096 + 4*(length+1) <= 4096, "4 KiB crossing")
    step = limit+1 if cache & 2 else length+1
    return [(addr+4*i, min(step, length+1-i)-1) for i in range(0, length+1, step)]


def save(name, fields, rows):
    with (OUT/name).open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(fields.split())
        writer.writerows(rows)


def main():
    require((PORT/"LICENSE").read_bytes() == (REF/"axi_rt/LICENSE").read_bytes(),
            "AXI-RT license differs from the pinned source")
    check_split(SOURCE)
    support = {(n, m, c): (s, e) for n, m, c, s, e in read_table(SOURCE/"support.csv", SUPPORT)}
    txns, parts, counts = [], [], Counter()
    for txn, group in groupby(read_table(SOURCE/"split.csv", SPLIT), key=lambda r: r[4]):
        rows = list(group)
        direction, cache, length, limit = rows[0][:4]
        plan = fragments(0x1000, length, limit, cache)
        flags = (0, 0) if cache & 2 else support[length, limit, cache]
        rule = {(0, 0): "match", (1, 0): "ref_split", (0, 1): "ref_slverr"}[flags]
        observed = [(r[6], r[7]) for r in rows if r[5] >= 0]
        require((plan == observed) == (rule == "match"), f"transaction {txn} exception")
        if not cache & 2:
            require(plan == [(0x1000, length)], f"transaction {txn} must pass whole")
        counts[rule] += 1
        # The Task 1 sweep uses an OKAY target and exactly one original RLAST or B.
        txns.append((txn, direction, cache, length, limit, rule, len(plan), length+1, 0, 1))
        consumed = 0
        for index, (address, encoded) in enumerate(plan):
            require(address == 0x1000 + 4*consumed, f"transaction {txn} address")
            consumed += encoded+1
            parts.append((txn, direction, index, address, encoded, 4*(encoded+1),
                          consumed-1, int(consumed == length+1)))
        require(consumed == length+1, f"transaction {txn} beat count")
    require(counts == {"match": 544, "ref_split": 240, "ref_slverr": 240}, counts)
    require(len(parts) == 1652, "unexpected fragment count")
    OUT.mkdir(parents=True, exist_ok=True)
    save("transactions.csv", "txn dir cache len len_limit rule fragments beats resp completions", txns)
    save("fragments.csv", "txn dir index addr frag_len charge_bytes last_beat_index final", parts)
    print("PASS Task 4A license and 1024 plans: 544 matches, 240 reference splits, 240 reference errors")
    print(f"PASS {len(parts)} expected fragments in {OUT}")


if __name__ == "__main__":
    main()
