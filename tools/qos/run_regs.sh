#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out=build/qos/regs
mkdir -p "$out"
stamp=$(mktemp "$out/start.XXXXXX")
trap 'rm -f "$stamp"' EXIT
sbt -batch 'soc/testOnly mycpu.soc.qos.QosRegsSpec -- -DemitVcd=1' 2>&1 | tee "$out/test.log"
python3 tools/qos/regs_views.py "$stamp"
