#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
root=$(git rev-parse --show-toplevel)
out="$root/build/qos/budget"
src="$root/tools/qos/budget"
cd "$root/tools/qos/ref"
verilator --cc --exe --assert --timescale 1ns/1ps --top-module BudgetDiff \
    -Wno-fatal -j 3 --Mdir "$out/obj" -f files.f "$out/BudgetGate.sv" \
    "$src/BudgetDiff.sv" "$src/diff.cpp" >"$out/compile.log" 2>&1 || {
    tail -40 "$out/compile.log"
    exit 1
}
make -j3 -C "$out/obj" -f VBudgetDiff.mk >>"$out/compile.log" 2>&1 || {
    tail -30 "$out/compile.log"
    exit 1
}
