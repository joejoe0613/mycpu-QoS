#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out=build/qos/dma-integration
mkdir -p "$out"
stamp=$(mktemp "$out/start.XXXXXX")
trap 'rm -f "$stamp"' EXIT
sbt -batch 'soc/testOnly mycpu.soc.qos.DmaPlannerSpec mycpu.soc.qos.DmaEngineSpec mycpu.soc.qos.DmaControlSpec mycpu.soc.qos.DmaIntegrationSpec -- -DemitVcd=1' 2>&1 | tee "$out/test.log"
python3 tools/qos/check_dma_integration.py "$stamp"
