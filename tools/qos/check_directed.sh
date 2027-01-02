#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
policy=$1 model=$2 elf=$3 out=$4
case "$policy" in v0|v1) ;; *) echo 'Requires v0 or v1' >&2; exit 2 ;; esac
mkdir -p "$out"
stem="$out/$policy-directed"
rm -f "$stem.csv" "$stem.marks" "$stem.audit.csv"
"$model" "+elf=$elf" +max-cycles=10000000 "+qos-counters=$stem.counters" "+retire-log=$stem.retire" "+mark-log=$stem.marks" \
    </dev/null >"$stem.stdout" 2>"$stem.stderr" || {
    tail "$stem.stdout" "$stem.stderr" >&2
    exit 1
}
cat "$stem.stdout"
# The only additional console line allowed is the HPM report checked below.
diff -u software/programs/qos-directed/expected.txt <(grep -v '^perf:' "$stem.stdout")
test "$(wc -l < "$stem.marks")" -eq 3
python3 tools/qos/parse_marks.py "$stem.marks" "$stem.stdout" "$stem.csv" \
    --policy "$policy" --workload qos-directed
python3 -B scripts/qos/parse.py "$stem" --audit directed --retire "$stem.retire"
