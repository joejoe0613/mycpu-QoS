#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out="$PWD/build/qos/periodic"
arch=rv32im_zicsr
mkdir -p "$out"
make -C software BUILD="$PWD/build" PLATFORM=mycpu ARCH="$arch" qos-periodic
elf="$PWD/build/sw/mycpu/$arch/qos-periodic.elf"
for policy in v0 v1; do
    args=(-C 5-soc BUILD="$PWD/build" VARIANT=Forward ARCH="$arch" QOS="$policy"
          TXN_OVERHEAD=0 QOS_LOG=0 RAM_WAIT=0 SYNC_READ=1 TICK_DIVISOR=1)
    make "${args[@]}" verilator
    model=$(make -s --no-print-directory "${args[@]}" --eval='qos-model: ; @echo $(OUT)/Vsim' qos-model)
    stem="$out/$policy-idle"
    rm -f "$stem.marks" "$stem.jobs.csv" "$stem.summary.csv"
    "$model" "+elf=$elf" +max-cycles=8192000 "+mark-log=$stem.marks" "+qos-counters=$stem.counters" \
        </dev/null >"$stem.stdout" 2>"$stem.stderr" || {
        tail "$stem.stdout" "$stem.stderr" >&2
        exit 1
    }
    python3 -B scripts/qos/parse.py "$stem" --snapshots
    python3 scripts/qos/parse.py "$stem" --policy "$policy"
done
