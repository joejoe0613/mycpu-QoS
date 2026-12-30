#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out="$PWD/build/qos/regression"
mkdir -p "$out"
common=(-C 5-soc BUILD="$PWD/build" SYNC_READ=1 TXN_OVERHEAD=0 QOS_LOG=0 TICK_DIVISOR=1 DIV_LATENCY=34)

run() {
    local label=$1
    shift
    echo "=== $label ==="
    if ! "$@" 2>&1 | tee "$out/$label.log"; then
        echo "FAIL $label — see $out/$label.log" >&2
        exit 1
    fi
}

functional() {
    run soc-test make "${common[@]}" QOS=base RAM_WAIT=0 test
    for p in v0 v1; do
        for t in test-programs cosim-programs act4; do
            run "$p-$t" make "${common[@]}" QOS="$p" RAM_WAIT=0 VARIANT=Forward ARCH=rv32im_zicsr "$t"
        done
    done
}

workloads() {
    for t in directed marks periodic gemm; do
        run "$t" bash "tools/qos/run_$t.sh"
    done
    run gemm-checks python3 -B tools/qos/test_gemm.py
    run cross bash tools/qos/run_cross_validation.sh fresh
}

bench() {
    rm -f "$out/comparison.csv" "$out"/v1-bench-w{0,1}.csv
    run compiler make -s --no-print-directory -C software PLATFORM=mycpu ARCH=rv32im_zicsr \
        --eval='report-compiler: ; @$(CC) --version' report-compiler
    for w in 0 1; do
        run "bench-w$w" make "${common[@]}" QOS=v1 RAM_WAIT="$w" bench
        cp "$PWD/build/bench/t5.csv" "$out/v1-bench-w$w.csv"
    done
    run compare python3 -B scripts/qos/check_regression.py bench
}

audit() {
    for t in dma_model contention phase regression; do
        run "test-$t" python3 -B "scripts/qos/test_$t.py"
    done
    run phase-check python3 -B scripts/qos/check_regression.py phase
}

mode=${1:-full}
case "$mode" in
    full|fresh)
        audit
        functional
        workloads
        bench
        if [[ $mode == fresh ]]; then
            run phase-all bash tools/qos/run_phase.sh all
            run fresh-check python3 -B scripts/qos/check_regression.py fresh-phase
        fi
        ;;
    audit|functional|workloads|bench) "$mode" ;;
    *) echo "usage: $0 [full|fresh|audit|functional|workloads|bench]" >&2; exit 2 ;;
esac
echo "PASS Task 3 regression ($mode)"
