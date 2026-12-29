#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out="$PWD/build/qos/contention"
mkdir -p "$out"
rm -f "$out/comparison.csv" "$out/comparison.svg"
for h in 0 2; do
    for policy in v0 v1; do
        args=(-C 5-soc BUILD="$PWD/build" VARIANT=Forward ARCH=rv32im_zicsr
              QOS="$policy" TXN_OVERHEAD="$h" QOS_LOG=0 RAM_WAIT=0
              SYNC_READ=1 TICK_DIVISOR=1)
        make "${args[@]}" verilator
        model=$(make -s --no-print-directory "${args[@]}" --eval='qos-model: ; @echo $(OUT)/Vsim' qos-model)
        bash tools/qos/check_contention.sh "$policy" "$h" "$model"
    done
done
python3 -B scripts/qos/check_contention.py "$out"
python3 -B scripts/qos/test_periodic.py
