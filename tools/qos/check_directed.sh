#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
policy=$1 model=$2 elf=$3 out=$4
case "$policy" in v0|v1) ;; *) echo 'Requires v0 or v1' >&2; exit 2 ;; esac
mkdir -p "$out"
stem="$out/$policy-directed"
rm -f "$stem.csv" "$stem.marks"
"$model" "+elf=$elf" +max-cycles=5000000 "+mark-log=$stem.marks" \
    </dev/null >"$stem.stdout" 2>"$stem.stderr" || {
    cat "$stem.stdout" "$stem.stderr" >&2
    exit 1
}
cat "$stem.stdout"
# The only additional console line allowed is the HPM report checked below.
diff -u - <(grep -v '^perf: hpm ' "$stem.stdout") <<'EXPECTED'
PASS reject zero-rows
PASS reject unaligned
PASS reject overlap
PASS restart irq w1c
PASS strided 63 words
PASS repeat busy-start stop
check: PASS
EXPECTED
test "$(wc -l < "$stem.marks")" -eq 3
python3 tools/qos/parse_marks.py "$stem.marks" "$stem.stdout" "$stem.csv" \
    --policy "$policy" --workload qos-directed
