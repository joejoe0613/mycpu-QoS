#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
mode=${1:-audit}
case "$mode" in
    audit|full) ;;
    *) echo "usage: bash tools/qos/run_task2.sh [audit|full]" >&2; exit 2 ;;
esac
bash scripts/qos/check_order.sh --progress
python3 -B scripts/qos/check_select.py
for suite in dma_model contention replay special sweep; do
    python3 -B "scripts/qos/test_$suite.py"
done
python3 -B scripts/qos/model.py --audit
if [[ $mode == full ]]; then
    out=build/qos/task2
    python3 -B scripts/qos/model.py --select --out "$out"
    for f in select.csv select-directed.csv; do
        cmp "$out/$f" "results/qos/model/$f"
    done
    python3 -B scripts/qos/model.py --dma-only --out "$out"
    cmp "$out/dma-only.csv" results/qos/model/dma-only.csv
    python3 -B scripts/qos/model.py --contention --out "$out"
    python3 -B scripts/qos/replay.py
    python3 -B scripts/qos/special.py
    cmp build/qos/replay/replay.csv results/qos/model/replay.csv
    for f in replay.csv special.csv sensitivity.csv; do
        cmp "build/qos/replay-extended/$f" "results/qos/model/replay-extended/$f"
    done
    python3 -Bu scripts/qos/model.py --predict --jobs "${SWEEP_JOBS:-2}"
fi
echo "PASS Task 2 $mode"
