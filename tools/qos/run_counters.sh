#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
src="$PWD/build/qos/contention"
out="$PWD/build/qos/counters"
mkdir -p "$out"
rm -f "$out/counters.csv"
case ${1:-smoke} in
    smoke) points=(v0:0 v1:0); modes=(idle-wfi stream-wfi) ;;
    all) points=(v0:0 v1:0 v0:2 v1:2); modes=(idle-wfi stream-wfi stream-loop) ;;
    *) echo "usage: bash tools/qos/run_counters.sh [smoke|all]" >&2; exit 2 ;;
esac
if [[ ! -s $src/comparison.csv ]]; then
    echo "Run bash tools/qos/run_contention.sh first" >&2
    exit 2
fi
sbt -batch "soc/testOnly mycpu.soc.qos.QosCountersSpec" | tee "$out/test.log"
cases=()
for point in "${points[@]}"; do
    policy=${point%:*} h=${point#*:}
    args=(-C 5-soc BUILD="$PWD/build" VARIANT=Forward ARCH=rv32im_zicsr
          QOS="$policy" TXN_OVERHEAD="$h" QOS_LOG=2 RAM_WAIT=0
          SYNC_READ=1 TICK_DIVISOR=1)
    make "${args[@]}" verilator
    model=$(make -s --no-print-directory "${args[@]}" --eval='counter-model: ; @echo $(OUT)/Vsim' counter-model)
    for mode in "${modes[@]}"; do
        id="$policy-h$h-w0-$mode"
        stem="$out/$id"
        elf="$src/sw-build/$id/sw/mycpu/rv32im_zicsr/qos-periodic.elf"
        "$model" "+elf=$elf" +max-cycles=8192000 "+mark-log=$stem.marks" \
            </dev/null >"$stem.stdout" 2>"$stem.stderr" || {
                tail "$stem.stdout" "$stem.stderr" >&2
                exit 1
            }
        cases+=("$id")
    done
done
python3 -B scripts/qos/counters.py "$src" "$out" "${cases[@]}"
