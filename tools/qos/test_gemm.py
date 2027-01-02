# SPDX-License-Identifier: MIT
"""Mutation checks on a local GEMM trace."""
import re
import unittest
from check_gemm import OUT, verify


class Gemm(unittest.TestCase):
    def setUp(self):
        self.marks, self.stdout, self.stderr = [
            (OUT / f"v1.{ext}").read_text() for ext in ("marks", "stdout", "stderr")]

    def test_cell(self):
        for new in ("", "perf: cell 0 0 0 99999\n"):
            text = re.sub(r"perf: cell 0 0 0 \d+\n", new, self.stdout)
            with self.assertRaises(ValueError):
                verify("v1", self.marks, text, self.stderr)

    def test_bytes(self):
        def corrupt(s):
            return re.sub(r"w_bytes= *147456", "w_bytes=147452", s)
        with self.assertRaises(ValueError):
            verify("v1", self.marks, corrupt(self.stdout), corrupt(self.stderr))

    def test_checksum(self):
        for key in ("perf: gemm mode=0", "perf: gemm mode=1"):
            text = self.stdout.replace(key + " checksum=", key + " checksum=9")
            with self.assertRaises(ValueError):
                verify("v1", self.marks, text, self.stderr)

    def test_marks(self):
        with self.assertRaises(ValueError):
            verify("v1", self.marks.split("\n", 1)[1], self.stdout, self.stderr)


if __name__ == "__main__":
    unittest.main()
