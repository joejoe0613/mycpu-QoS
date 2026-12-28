#!/usr/bin/env bash
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out=build/qos/port
mkdir -p "$out"
stamp=$(mktemp "$out/start.XXXXXX")
trap 'rm -f "$stamp"' EXIT
sbt -batch 'soc/testOnly mycpu.soc.qos.QosSpec -- -DemitVcd=1' 2>&1 | tee "$out/test.log"
if [[ ! results/qos/verify/timing-port.csv -nt "$stamp" ]]; then
    echo "Missing fresh timing-port.csv. Check $out/test.log" >&2
    exit 1
fi
waves=()
for pattern in '*continuous*requests*in-v0*' '*continuous*requests*in-v1*' '*keep*a*DMA*burst*'; do
    mapfile -t found < <(find . -type f -name '*.vcd' -newer "$stamp" -ipath "*QosSpec*/$pattern/*")
    if [[ ${#found[@]} != 1 ]]; then
        echo "Expected one fresh QosSpec VCD for $pattern, found ${#found[@]}" >&2
        python3 tools/qos/check_port.py
        exit 1
    fi
    waves+=("${found[0]}")
done
python3 tools/qos/check_port.py --waves "${waves[@]}"
