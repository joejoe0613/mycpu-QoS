#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
export SIM_JOBS="${SIM_JOBS:-2}"
export JAVA_TOOL_OPTIONS="${JAVA_TOOL_OPTIONS:-} -XX:ActiveProcessorCount=2 -Dmycpu.testJobs=1"
out=build/qos/r7
mkdir -p "$out"

audit() {
    bash tools/qos/run_task2.sh audit
    bash tools/qos/run_task3_regression.sh audit
    python3 -B scripts/qos/check_bench.py
    python3 -B scripts/qos/test_r7.py
    git diff --exit-code 25a5d2bab7add828ae4de384e6733bce4ad7da20 -- \
        docs/qos/grid.json docs/qos/prediction.md results/qos/model
}

regression() {
    bash tools/qos/run_dma_integration.sh
    bash tools/qos/run_task3_regression.sh full
    python3 -B scripts/qos/test_audit.py
    for p in v0 v1; do
        AUDIT_POLICY="$p" bash tools/qos/run_qos_audit.sh workloads
    done
}

measure() {
    sbt -batch 'soc/testOnly mycpu.soc.qos.QosPhaseSpec'
    python3 -Bu scripts/qos/r7.py "$1"
}

case "${1:-audit}" in
    audit) audit ;;
    primary) bash tools/qos/run_phase.sh primary ;;
    regression) regression 2>&1 | tee "$out/regression.log" ;;
    measure|resume) measure "$1" 2>&1 | tee "$out/$1.log" ;;
    full)
        audit
        bash "$0" regression
        bash "$0" measure
        ;;
    publish) python3 -B scripts/qos/r7.py publish ;;
    *) echo "usage: $0 [audit|primary|regression|measure|resume|full|publish]" >&2; exit 2 ;;
esac
echo "PASS R7 ${1:-audit}"
