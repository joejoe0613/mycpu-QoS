#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out=build/qos/frag-ctrl
mkdir -p "$out"
make -C tools/qos/ref check-pins
python3 -B scripts/qos/port_vectors.py
export QOS_FRAG_PLAN="$PWD/build/qos/port-contract/fragments.csv"
stamp=$(mktemp "$out/start.XXXXXX")
trap 'rm -f "$stamp"' EXIT
rm -f "$out"/{control.vcd,control.gtkw}
sbt -batch 'soc/testOnly mycpu.soc.qos.FragSeqCtrlSpec -- -DemitVcd=1' 2>&1 | tee "$out/test.log"
grep -Fq 'PASS 1024 bursts, 1652 fragments, CSV checked=true' "$out/test.log"
python3 -B tools/qos/frag_ctrl_view.py "$stamp"
