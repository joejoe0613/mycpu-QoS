#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out=build/qos/ram-wave
mkdir -p "$out"
stamp=$(mktemp "$out"/start.XXXXXX)
trap 'rm -f "$stamp"' EXIT
sbt -batch 'soc/testOnly mycpu.soc.qos.QosRamWaveSpec -- -DemitVcd=1' 2>&1 | tee "$out/test.log"
mapfile -t waves < <(find . -type f -name '*.vcd' -newer "$stamp" -ipath '*QosRamWaveSpec*')
if [[ ${#waves[@]} != 1 ]]; then
    echo "Expected one fresh QosRamWaveSpec VCD. Check $out/test.log and the simulation directory." >&2
    printf '%s\n' "${waves[@]}" >&2
    exit 1
fi
cp "${waves[0]}" "$out/qosram.vcd"
python3 tools/qos/ram_wave.py "$out/qosram.vcd" "$@"
