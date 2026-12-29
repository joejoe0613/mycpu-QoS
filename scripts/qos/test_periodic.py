"""Mutation checks against the local H=0 V1 trace. Run after run_contention.sh."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest

from parse import parse

ROOT = Path(__file__).resolve().parents[2] / "build/qos/contention"


class PeriodicCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.stem = Path(folder.name) / "stream"
        self.ref = ROOT / "v1-h0-w0-idle-wfi.summary.csv"
        for ext in (".stdout", ".marks"):
            self.stem.with_suffix(ext).write_bytes((ROOT / ("v1-h0-w0-stream-wfi" + ext)).read_bytes())

    def run_check(self, **options):
        with contextlib.redirect_stdout(io.StringIO()):
            parse(self.stem, "v1", calibration=self.ref, **options)

    def test_valid(self):
        self.run_check()
        self.assertEqual(len(self.stem.with_suffix(".jobs.csv").read_text().splitlines()), 201)

    def test_wrong_reference(self):
        with self.assertRaisesRegex(ValueError, "idle baseline"):
            self.run_check(h=2)

    def test_wrong_background(self):
        with self.assertRaisesRegex(ValueError, "background mismatch"):
            self.run_check(bg="loop")

    def test_short_copy(self):
        p = self.stem.with_suffix(".stdout")
        p.write_text(p.read_text().replace("verified_bytes=65536", "verified_bytes=65532"))
        with self.assertRaisesRegex(ValueError, "DMA validation"):
            self.run_check()

    def test_missing_job(self):
        p = self.stem.with_suffix(".stdout")
        p.write_text("".join(s for s in p.read_text().splitlines(True) if "job=15 " not in s))
        with self.assertRaisesRegex(ValueError, "200 job"):
            self.run_check()

    def test_wrong_misses(self):
        p = self.stem.with_suffix(".stdout")
        p.write_text(p.read_text().replace("misses=", "misses=9"))
        with self.assertRaisesRegex(ValueError, "disagree"):
            self.run_check()


if __name__ == "__main__":
    unittest.main()
