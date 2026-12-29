#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# One prebuilt V0/V1 model, three workloads. Separate software build trees
# prevent a later invocation from accidentally reusing the wrong flags.
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
policy=$1 h=$2 model=$3
[[ $policy =~ ^v[01]$ && $h =~ ^(0|2)$ && -x $model ]] || exit 2
out="$PWD/build/qos/contention"
mkdir -p "$out"
arch=rv32im_zicsr
base="$policy-h$h-w0"
idle="$out/$base-idle-wfi.summary.csv"
ref=0
for mode in idle-wfi stream-wfi stream-loop; do
    bg=${mode#*-}
    loop=0
    if [[ $bg == loop ]]; then loop=1; fi
    stem="$out/$base-$mode"
    build="$out/sw-build/$base-$mode"
    rm -f "$stem.marks" "$stem.jobs.csv" "$stem.summary.csv"
    make -s -C software BUILD="$build" PLATFORM=mycpu ARCH="$arch" \
        "CFLAGS_qos-periodic=-DIDLE_TICKS=$ref -DLOOP_BG=$loop" qos-periodic
    elf="$build/sw/mycpu/$arch/qos-periodic.elf"
    "$model" "+elf=$elf" +max-cycles=8192000 "+mark-log=$stem.marks" \
        </dev/null >"$stem.stdout" 2>"$stem.stderr" || {
        tail "$stem.stdout" "$stem.stderr" >&2
        exit 1
    }
    args=(--policy "$policy" --h "$h" --bg "$bg")
    if [[ $ref != 0 ]]; then args+=(--calibration "$idle"); fi
    python3 scripts/qos/parse.py "$stem" "${args[@]}"
    if [[ $mode == idle-wfi ]]; then
        ref=$(python3 -c 'import csv,sys
with open(sys.argv[1]) as f:
    r, = csv.DictReader(f)
    if int(r["completed"]) != 200 or int(r["idle_max"]) <= 0:
        sys.exit("incomplete idle calibration")
    print(int(r["idle_max"]))' "$idle")
    fi
done
