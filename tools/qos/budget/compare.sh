#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
case "${1:-full}" in
    quick) seeds=1; count=1024 ;;
    full) seeds=10; count=100000 ;;
    *) echo "usage: $0 [quick|full]" >&2; exit 2 ;;
esac
out=build/qos/budget
bash tools/qos/budget/build.sh
cd "$out"
echo seed,transactions,cells,cycles,ref_split,ref_slverr,ref_ax,ref_w,ref_r,ref_b,dut_ax,dut_w,dut_r,dut_b,accepted_bytes,debited_bytes,blocked_cycles > diff.tmp
echo seed,dir,cache,len,len_limit,hits > coverage.tmp
for ((s=1;s<=seeds;s++)); do
    obj/VBudgetDiff "$s" "$count" "+seed=$s" +coverage=coverage.tmp | tee -a diff.tmp
done
python3 -B ../../../tools/qos/budget/check.py "$seeds" "$count"
mv coverage.tmp coverage.csv
mv diff.tmp diff.csv
