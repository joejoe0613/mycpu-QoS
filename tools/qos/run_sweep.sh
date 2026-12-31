#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
case ${1:-primary} in
    primary) opts=(--primary) ;;
    all) opts=() ;;
    *) echo "usage: bash tools/qos/run_sweep.sh [primary|all]" >&2; exit 2 ;;
esac
for suite in dma_model contention replay special sweep; do
    python3 -B "scripts/qos/test_$suite.py"
done
python3 -Bu scripts/qos/sweep.py "${opts[@]}" --jobs "${SWEEP_JOBS:-2}"
python3 -B scripts/qos/plot_sweep.py "${opts[@]}"
