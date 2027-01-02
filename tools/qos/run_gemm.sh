#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out="$PWD/build/qos/gemm"
mkdir -p "$out"
rm -f "$out/gemm.csv"
cc -std=c11 -O2 -o build/qos-gemm-host tools/qos/gemm-host.c
build/qos-gemm-host > "$out/host.txt"
diff -u software/programs/qos-gemm/expected.txt "$out/host.txt"
cat "$out/host.txt"
export SIM_JOBS="${SIM_JOBS:-2}"
arch=rv32im_zicsr
make -C software BUILD="$PWD/build" PLATFORM=mycpu ARCH="$arch" qos-gemm
elf="$PWD/build/sw/mycpu/$arch/qos-gemm.elf"
for p in v0 v1; do
    args=(-C 5-soc BUILD="$PWD/build" VARIANT=Forward ARCH="$arch"
          QOS="$p" TXN_OVERHEAD=2 QOS_LOG=2 SYNC_READ=1 RAM_WAIT=0 TICK_DIVISOR=1)
    make "${args[@]}" verilator
    model=$(make -s --no-print-directory "${args[@]}" --eval='gemm-model: ; @echo $(OUT)/Vsim' gemm-model)
    rm -f "$out/$p.marks"
    "$model" "+elf=$elf" +max-cycles=100000000 "+mark-log=$out/$p.marks" "+qos-counters=$out/$p.counters" \
        </dev/null >"$out/$p.stdout" 2>"$out/$p.stderr" || {
            tail "$out/$p.stdout" "$out/$p.stderr" >&2
            exit 1
        }
    python3 -B scripts/qos/parse.py "$out/$p" --snapshots
done
python3 -B tools/qos/check_gemm.py
