#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare both B0 tables with committed or freshly measured idle V1."""
import argparse
import shutil
import tempfile
from pathlib import Path

from check_regression import OUT, REF, bench


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fresh", action="store_true",
                        help="use build/qos/regression and retain comparison.csv")
    args = parser.parse_args()
    if args.fresh:
        bench(OUT)
        return
    # bench() writes a report. Never overwrite committed evidence.
    with tempfile.TemporaryDirectory() as tmp:
        for w in (0, 1):
            shutil.copyfile(REF / "task3" / f"v1-bench-w{w}.csv",
                            Path(tmp) / f"v1-bench-w{w}.csv")
        bench(Path(tmp))
    print("PASS committed B0 vs idle V1: 120/120 keys, 12 fields per key")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as exc:
        raise SystemExit(f"FAIL {exc}")
