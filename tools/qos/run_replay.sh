#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
rm -f build/qos/replay/replay.csv
for suite in dma_model contention replay; do
    python3 -B "scripts/qos/test_$suite.py"
done
python3 -Bu scripts/qos/replay.py
