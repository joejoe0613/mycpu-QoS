#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
case ${1:-resume} in
    resume|fresh|check) mode=${1:-resume} ;;
    *) echo "usage: bash tools/qos/run_cross_validation.sh [resume|fresh|check]" >&2; exit 2 ;;
esac
rm -f build/qos/cross-validation.csv
if [[ $mode == fresh ]]; then
    bash tools/qos/run_contention.sh
    bash tools/qos/run_access.sh all
fi
if [[ $mode != check ]]; then
    bash tools/qos/run_counters.sh all
fi
python3 -B scripts/qos/test_periodic.py
python3 -B scripts/qos/test_access.py
python3 -B scripts/qos/test_cross_validate.py
python3 -B scripts/qos/cross_validate.py
