#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# A single trace-enabled H=0 model serves all three firmware workloads.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
export SIM_JOBS="${SIM_JOBS:-2}"
mode=${1:-full}
case "$mode" in
    directed|full) bash tools/qos/run_directed.sh
                   python3 -B scripts/qos/test_audit.py ;;
    workloads) ;;
    *) echo 'usage: run_qos_audit.sh [directed|workloads|full]' >&2; exit 2 ;;
esac
if [[ $mode == directed ]]; then exit 0; fi
arch=rv32im_zicsr
policy=${AUDIT_POLICY:-v1}
[[ $policy == v0 || $policy == v1 ]] || exit 2
args=(-C 5-soc BUILD="$PWD/build" VARIANT=Forward ARCH="$arch" QOS="$policy"
      TXN_OVERHEAD=0 QOS_LOG=1 SYNC_READ=1 RAM_WAIT=0 TICK_DIVISOR=1)
make "${args[@]}" verilator
model=$(make -s --no-print-directory "${args[@]}" --eval='audit-model: ; @echo $(OUT)/Vsim' audit-model)
out="$PWD/build/qos/audit/$policy"
mkdir -p "$out"
for w in idle stream gemm; do
    echo "Running $policy $w"
    name=qos-periodic
    ref=0
    if [[ $w == stream ]]; then
        ref=$(python3 -c 'import csv,sys
with open(sys.argv[1]) as f:
    row, = csv.DictReader(f)
    if int(row["completed"]) != 200 or int(row["idle_max"]) <= 0:
        sys.exit("incomplete idle run")
    print(row["idle_max"])' "$out/idle.summary.csv")
    elif [[ $w == gemm ]]; then
        name=qos-gemm
    fi
    stem="$out/$w"
    rm -f "$stem.audit.csv"
    make -s -C software BUILD="$out/sw-$w" PLATFORM=mycpu ARCH="$arch" \
        "CFLAGS_qos-periodic=-DIDLE_TICKS=$ref" "$name"
    "$model" "+elf=$out/sw-$w/sw/mycpu/$arch/$name.elf" +max-cycles=100000000 \
        "+mark-log=$stem.marks" "+qos-counters=$stem.counters" \
        </dev/null >"$stem.stdout" 2>"$stem.stderr" || {
            tail "$stem.stdout" "$stem.stderr" >&2
            exit 1
        }
    if [[ $w == gemm ]]; then
        diff -u software/programs/qos-gemm/expected.txt <(grep -v '^perf:' "$stem.stdout")
    else
        opts=(--policy "$policy")
        if [[ $w == stream ]]; then opts+=(--calibration "$out/idle.summary.csv"); fi
        python3 -B scripts/qos/parse.py "$stem" "${opts[@]}"
    fi
    python3 -B scripts/qos/parse.py "$stem" --audit "$w"
done
