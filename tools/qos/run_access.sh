#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Replay the local 3G-3B ELFs and compare every firmware line and MARK.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
src="$PWD/build/qos/contention"
out="$PWD/build/qos/access"
mkdir -p "$out"
python3 -B scripts/qos/test_access.py
if [[ ! -s $src/comparison.csv ]]; then
    echo "Run bash tools/qos/run_contention.sh first" >&2
    exit 2
fi
nm=$(make -s --no-print-directory -C software ARCH=rv32im_zicsr PLATFORM=mycpu \
    --eval='access-nm: ; @echo $(NM)' access-nm)
tmp=$(mktemp -d "$out/.probe.XXXXXXXX")
trap 'rm -rf "$tmp"' EXIT
points=(v0:0)
case ${1:-smoke} in
    smoke) modes=(idle-wfi stream-wfi) ;;
    all) points=(v0:0 v1:0 v0:2 v1:2); modes=(idle-wfi stream-wfi stream-loop) ;;
    *) echo "usage: bash tools/qos/run_access.sh [smoke|all]" >&2; exit 2 ;;
esac
for point in "${points[@]}"; do
    policy=${point%:*} h=${point#*:}
    args=(-C 5-soc BUILD="$PWD/build" VARIANT=Forward ARCH=rv32im_zicsr
          QOS="$policy" TXN_OVERHEAD="$h" QOS_LOG=0 RAM_WAIT=0
          SYNC_READ=1 TICK_DIVISOR=1)
    make "${args[@]}" verilator
    model=$(make -s --no-print-directory "${args[@]}" --eval='access-model: ; @echo $(OUT)/Vsim' access-model)
    for mode in "${modes[@]}"; do
        id="$policy-h$h-w0-$mode"
        stem="$out/$id"
        elf="$src/sw-build/$id/sw/mycpu/rv32im_zicsr/qos-periodic.elf"
        rm -f "$stem.access.csv" "$stem.latency.csv"
        "$nm" -S "$elf" >"$stem.nm"
        mapfile -t edges < <(sed -n 's/^mark cycle=\([0-9]*\) .*/\1/p' "$src/$id.marks")
        [[ ${#edges[@]} == 2 ]] || exit 2
        # MARK cycles are one-based. Include AW/W one cycle before the
        # first device pulse and B one cycle after the second pulse.
        "$model" "+elf=$elf" +max-cycles=8192000 "+mark-log=$stem.marks" \
            "+obs-trace=$tmp/run.obs" +obs-task=T5 "+obs-variant=Forward-$id" \
            "+obs-start=$((edges[0]-2))" "+obs-cycles=$((edges[1]-edges[0]+3))" \
            </dev/null >"$stem.stdout" 2>"$stem.stderr" || {
                tail "$stem.stdout" "$stem.stderr" >&2
                exit 1
            }
        cmp "$src/$id.marks" "$stem.marks"
        cmp "$src/$id.stdout" "$stem.stdout"
        python3 -B scripts/qos/access.py "$stem" "$tmp/run.obs" "$elf"
        rm -f "$tmp/run.obs"
    done
done
