#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out="$PWD/build/qos/directed"
arch=rv32im_zicsr
export SIM_JOBS="${SIM_JOBS:-2}"
mkdir -p "$out"
make -C software BUILD="$PWD/build" PLATFORM=mycpu ARCH="$arch" qos-directed
elf="$PWD/build/sw/mycpu/$arch/qos-directed.elf"
for policy in v0 v1; do
    args=(-C 5-soc BUILD="$PWD/build" VARIANT=Forward ARCH="$arch" QOS="$policy"
          TXN_OVERHEAD=0 QOS_LOG=1 RAM_WAIT=0 SYNC_READ=1)
    make "${args[@]}" verilator
    model=$(make -s --no-print-directory "${args[@]}" --eval='qos-model: ; @echo $(OUT)/Vsim' qos-model)
    bash tools/qos/check_directed.sh "$policy" "$model" "$elf" "$out"
done
