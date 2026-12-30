#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
rm -f build/qos/replay-extended/{replay,special,sensitivity}.csv
bash tools/qos/run_replay.sh
python3 -B scripts/qos/test_special.py
python3 -Bu scripts/qos/special.py
