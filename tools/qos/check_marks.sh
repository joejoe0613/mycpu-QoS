#!/usr/bin/env bash
# One already-built model. Run from the repository root.
set -euo pipefail
policy=$1 model=$2 sw=$3 out=$4
mkdir -p "$out"
tmp=$(mktemp -d "$out/check.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
run() {
    "$model" "+elf=$sw/$bench.elf" +max-cycles=30000000 "$@" </dev/null
}
measure() {
    local stem="$out/$policy-$bench"
    rm -f "$stem.csv"
    run "+mark-log=$stem.marks" >"$stem.stdout" 2>"$stem.stderr" || {
        cat "$stem.stderr" >&2
        return 1
    }
    python3 tools/qos/parse_marks.py "$stem.marks" "$stem.stdout" "$stem.csv" \
        --policy "$policy" --workload "$bench"
    test "$(wc -l < "$stem.csv")" -eq "$(($1 + 1))"
}
bench=dhrystone
measure 1
grep -qx 'check: PASS' "$out/$policy-$bench.stdout"
# A separate run without +mark-log supplies the independent v2 log.
run "+retire-log=$tmp/retire.log" >"$tmp/stdout"
cmp "$tmp/stdout" "$out/$policy-$bench.stdout"
grep -E '^(mark |end )' "$tmp/retire.log" >"$tmp/expected"
cmp "$tmp/expected" "$out/$policy-$bench.marks"
echo "PASS $policy MARK snapshots match retire log"
if [[ $policy == base ]]; then
    bench=qrcode
    measure 4
fi
