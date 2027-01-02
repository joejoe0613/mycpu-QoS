# SPDX-License-Identifier: MIT
"""Reject corrupted evidence without touching the original simulator files."""
from pathlib import Path
import re
import tempfile
import unittest
from parse import audit, snapshots

REF = Path(__file__).resolve().parents[2] / "build/qos/directed/v1-directed"


class Audit(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.stem = Path(d.name)/"test"
        for ext in (".marks", ".counters", ".stderr"):
            self.stem.with_suffix(ext).write_bytes(REF.with_suffix(ext).read_bytes())

    def corrupt(self, ext, pattern, replacement):
        p = self.stem.with_suffix(ext)
        data, n = re.subn(pattern, replacement, p.read_text(), count=1, flags=re.M)
        self.assertEqual(n, 1)
        self.assertNotEqual(data, p.read_text())
        p.write_text(data)

    def test_counter_delta(self):
        self.corrupt(".counters", r"w_bytes=\d+", "w_bytes=0")
        with self.assertRaisesRegex(ValueError, "w_bytes"):
            audit(self.stem, "directed")

    def test_retire(self):
        with self.assertRaisesRegex(ValueError, "retire MARK"):
            snapshots(self.stem, self.stem.with_suffix(".counters"))

    def test_timestamp(self):
        self.corrupt(".counters", r"cycle=\d+", "cycle=1")
        with self.assertRaisesRegex(ValueError, "timestamp"):
            snapshots(self.stem)

    def test_wrong_address(self):
        self.corrupt(".stderr", r"^(qos dma .*? R )\d+", r"\g<1>0")
        with self.assertRaisesRegex(ValueError, "unexpected DMA"):
            audit(self.stem, "directed")

    def test_bad_write(self):
        self.corrupt(".stderr", r"^(qos dma .*? W .*?:)\d+:", r"\g<1>0:")
        with self.assertRaisesRegex(ValueError, "payload"):
            audit(self.stem, "directed")

    def test_rejected_dma(self):
        self.corrupt(".stderr", r"^qos cpu .*? W 268443648 9 15 .*?$",
                     r"\g<0>\nqos dma 1 1 99999 R 0 1 0 0 99999:0:15")
        with self.assertRaisesRegex(ValueError, "without legal descriptor"):
            audit(self.stem, "directed")


if __name__ == "__main__":
    unittest.main()
