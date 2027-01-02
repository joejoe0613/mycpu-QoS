# SPDX-License-Identifier: MIT
"""Read only the original prediction inputs, even after an RTL recalibration."""
import atexit
from functools import lru_cache
from pathlib import Path
from subprocess import check_output
from tempfile import TemporaryDirectory

from grid import ROOT

# Last commit before the zero-gap RTL change. Keep the source data in Git.
BASE = "25a5d2bab7add828ae4de384e6733bce4ad7da20"


@lru_cache(None)
def frozen():
    tmp = TemporaryDirectory(prefix="qos-task2-")
    atexit.register(tmp.cleanup)
    folder = Path(tmp.name)
    for path in ("docs/qos/calibration.json", "results/qos/phase.csv",
                 "results/qos/cpu-profile.csv"):
        data = check_output(["git", "show", f"{BASE}:{path}"], cwd=ROOT)
        (folder / Path(path).name).write_bytes(data)
    return folder
