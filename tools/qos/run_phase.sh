#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
case ${1:-primary} in
    primary) opts=() ;;
    all) opts=(--all) ;;
    *) echo "usage: bash tools/qos/run_phase.sh [primary|all]" >&2; exit 2 ;;
esac
python3 -B scripts/qos/test_phase.py
sbt -batch "soc/testOnly mycpu.soc.qos.QosPhaseSpec"
python3 -B scripts/qos/phase.py "${opts[@]}"
