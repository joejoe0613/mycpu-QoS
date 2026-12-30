# SPDX-License-Identifier: MIT
"""Negative checks on private copies of one real replay, never on original data."""
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from cross_validate import check_dma, point, records

ROOT = Path(__file__).resolve().parents[2] / "build/qos"
NAME = "v0-h0-w0-stream-wfi"


class CrossTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.ref = ROOT/"contention"
        self.summary, = records(self.ref/(NAME+".summary.csv"))
        for group in ("access", "counters"):
            (self.root/group).mkdir()
            for src in (ROOT/group).glob(NAME+".*"):
                shutil.copyfile(src, self.root/group/src.name)

    def run_point(self):
        return point(self.root, self.ref, NAME, self.summary)

    def corrupt(self, field):
        for ext in (".stderr", ".stdout"):
            file = self.root/"counters"/(NAME+ext)
            text, n = re.subn(rf"\b{field}= *(\d+)", lambda m: f"{field}={int(m[1])+1}",
                              file.read_text(), count=1)
            if n:
                file.write_text(text)
                return
        self.fail("missing field "+field)

    def test_replay(self):
        self.assertEqual(self.run_point()["jobs"], 200)

    def test_grant_mismatch(self):
        self.corrupt("cpu_starts")
        with self.assertRaisesRegex(ValueError, "cpu_starts vs access rows"):
            self.run_point()

    def test_wait_mismatch(self):
        self.corrupt("cpu_wait")
        with self.assertRaisesRegex(ValueError, "cpu_wait vs sum"):
            self.run_point()

    def test_wrong_marks(self):
        (self.root/"access"/(NAME+".marks")).write_text("stale\n")
        with self.assertRaisesRegex(ValueError, "access replay"):
            self.run_point()

    def test_missing_latency_group(self):
        file = self.root/"access"/(NAME+".latency.csv")
        file.write_text(file.read_text().splitlines()[0]+"\n")
        with self.assertRaisesRegex(ValueError, "latency groups"):
            self.run_point()

    def test_partial_burst(self):
        # The H=0 streaming run ended one read beat ahead of the writes.
        hw = dict(r_beats=385505, w_beats=385504, w_bytes=1542016,
                  b=24094, dma_starts=48188)
        check_dma(hw)
        with self.assertRaisesRegex(ValueError, "DMA R-W"):
            check_dma(dict(hw, r_beats=385521))


if __name__ == "__main__":
    unittest.main()
