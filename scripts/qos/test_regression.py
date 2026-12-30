# SPDX-License-Identifier: MIT
"""Exercise the comparator on temporary fixtures derived from pinned B0."""
import tempfile
import unittest
from pathlib import Path
from check_regression import REF, bench, read, write


class Comparison(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for w in (0, 1):
            rows = list(read(REF / f"b0-bench-w{w}.csv"))
            for row in rows:
                row["variant"] += "-v1-h0-log0"
            self.path = self.folder / f"v1-bench-w{w}.csv"
            self.rows = rows[::-1]
            write(self.path, self.rows)

    def test_order(self):
        bench(self.folder)

    def test_key(self):
        for rows in (self.rows[:-1], self.rows[:-1]+self.rows[:1]):
            write(self.path, rows)
            with self.assertRaises(ValueError):
                bench(self.folder)

    def test_counts(self):
        for field in ("cycles", "instret", "hpm_cycles", "hpm_instret", "hpm8", "exit"):
            write(self.path, [dict(self.rows[0], **{field: "999999999"})]+self.rows[1:])
            with self.assertRaises(ValueError):
                bench(self.folder)


if __name__ == "__main__":
    unittest.main()
