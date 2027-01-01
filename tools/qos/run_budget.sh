#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
mode=${1:-full}
[[ "$mode" == full || "$mode" == quick ]] || { echo "usage: $0 [quick|full]" >&2; exit 2; }
out="$PWD/build/qos/budget"
mkdir -p "$out"
stamp=$(mktemp "$out/start.XXXXXX")
trap 'rm -f "$stamp"' EXIT
rm -f "$out"/{BudgetGate.sv,raw.vcd,raw.gtkw,strict.vcd,strict.gtkw,write.vcd,write.gtkw,coverage.csv,diff.csv,ram.csv}
make -C tools/qos/ref check-pins
python3 -B scripts/qos/port_vectors.py
export QOS_FRAG_PLAN="$PWD/build/qos/port-contract/fragments.csv"
suites="mycpu.soc.qos.BudgetGateSpec mycpu.soc.qos.BudgetRamSpec"
if [[ "$mode" == full ]]; then
    suites+=" mycpu.soc.qos.Frag* mycpu.soc.qos.RtCounterSpec"
fi
sbt -batch "soc/testOnly $suites -- -DemitVcd=1" \
    "soc/Test/runMain mycpu.soc.qos.EmitBudgetGate \"$out\"" 2>&1 | tee "$out/test.log"
python3 -B tools/qos/budget/views.py "$stamp"
bash tools/qos/budget/compare.sh "$mode" | tee "$out/diff.log"
