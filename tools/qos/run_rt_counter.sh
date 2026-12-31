#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out="$PWD/build/qos/rt-counter"
ref="$PWD/tools/qos/ref"
mkdir -p "$out"
rm -f "$out"/{RtCounter8.sv,RtCounter32.sv,counter.vcd,counter.gtkw,diff.log}
make -C "$ref" check-pins
cmp "$ref/axi_rt/LICENSE" 5-soc/src/main/scala/mycpu/soc/qos/axirt/LICENSE
sbt -batch 'soc/testOnly mycpu.soc.qos.RtCounterSpec' \
    "soc/Test/runMain mycpu.soc.qos.EmitRtCounter \"$out\"" 2>&1 | tee "$out/test.log"
cd "$out"
for bw in 8 32; do
    pw=8
    if [[ $bw == 32 ]]; then pw=16; fi
    if ! verilator --binary --timing --timescale 1ns/1ps --trace -j 2 -Wno-fatal \
        --top-module tb_counter_diff --Mdir "obj$bw" -GPW=$pw -GBW=$bw \
        "$ref/common_cells/src/delta_counter.sv" "$ref/axi_rt/src/axi_rt_unit_counter.sv" \
        "RtCounter$bw.sv" "$ref/tb_counter_diff.sv" > "compile$bw.log" 2>&1; then
        tail -40 "compile$bw.log"
        exit 1
    fi
    "obj$bw/Vtb_counter_diff" | tee -a diff.log
    grep -q "^PASS RtCounter PW=$pw BW=$bw cycles=10021$" diff.log
done
obj8/Vtb_counter_diff +wave | tee -a diff.log
test -s counter.vcd
cp "$ref/counter.gtkw" .
echo "gtkwave build/qos/rt-counter/counter.vcd build/qos/rt-counter/counter.gtkw"
