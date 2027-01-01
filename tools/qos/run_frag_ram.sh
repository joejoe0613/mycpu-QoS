#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out=build/qos/frag-ram
mkdir -p "$out"
make -C tools/qos/ref check-pins
python3 -B scripts/qos/port_vectors.py
export QOS_FRAG_PLAN="$PWD/build/qos/port-contract/fragments.csv"
stamp=$(mktemp "$out/start.XXXXXX")
trap 'rm -f "$stamp"' EXIT
rm -f "$out"/{copy.vcd,copy.gtkw,fault.vcd,fault.gtkw,frag-ram.csv}
sbt -batch 'soc/testOnly mycpu.soc.qos.FragRamSpec mycpu.soc.qos.FragSeqWriteSpec mycpu.soc.qos.FragSeqReadSpec mycpu.soc.qos.FragSeqCtrlSpec -- -DemitVcd=1' 2>&1 | tee "$out/test.log"
grep -Fq 'PASS 1024 bursts, 1652 fragments, CSV checked=true' "$out/test.log"
grep -Fq 'PASS 512 read bursts, 826 AR fragments, 4352 R beats' "$out/test.log"
grep -Fq 'PASS 512 write bursts, 826 AW fragments, 4352 W beats' "$out/test.log"
python3 -B tools/qos/frag_ram_views.py "$stamp"
