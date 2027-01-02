# SPDX-License-Identifier: MIT
import unittest
import json

from task2_inputs import frozen
from replay import GRID, REF, compare, profile, read, replay, simulate


class Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = [r for r in read(frozen()/"cpu-profile.csv") if (r["H"], r["w"]) == ("2", "0")]
        cls.trace = profile(cls.rows, 2, 0)
        cls.cfg = json.loads((frozen()/"calibration.json").read_text())["points"]["h2-win2048-lat6"]
        cls.boundary = next(r for r in read(frozen()/"phase.csv") if r["point"] == "h2-win2048-lat6"
                            and r["policy"] == "v1" and r["offset"] == "4091")

    def test_handoff(self):
        for wait in (0, 1):
            for gap in (0, 16, 64):
                _, dma = simulate("v0", 200, [], h=2, w=wait, gap=gap, launch=4, rtl_dma=True)
                self.assertEqual(dma[1].start, dma[0].end+1)
                self.assertEqual(dma[2].start, dma[1].end+1+gap)

    def test_sleep_and_response(self):
        cpu, _ = simulate("v1", 80, [1, 4, 45], releases={2: 55}, rtl_dma=True)
        self.assertEqual(cpu[0].grant, 18)
        self.assertEqual(cpu[1].valid, cpu[0].response+4)
        self.assertEqual(cpu[2].valid, 55)

    def test_reject_bad_inputs(self):
        for i, fields in [(1, dict(gap="22")), (17, dict(job="1")), (100, dict(op="R"))]:
            rows = self.rows.copy()
            rows[i] = dict(rows[i], **fields)
            with self.assertRaises(ValueError):
                profile(rows, 2, 0)

    def test_idle(self):
        result = replay(self.trace, "v1", 2, 0, 2048, 0, "idle")
        self.assertEqual((result["cpu_wait"], result["job_p99"]), (0, 919))

    def test_boundary(self):
        result = replay(self.trace, "v1", 2, 0, 2048, 0, 4091)
        row = compare(self.boundary, self.cfg, result)
        self.assertEqual(row["first_ar_minus_E"], -1)
        self.assertEqual(row["model_misses"], 200)
        self.assertEqual(row["delta_cpu_wait"], result["cpu_wait"]-267636)
        with self.assertRaises(ValueError):
            compare(dict(self.boundary, first_ar="774144"), self.cfg, result)

    def test_unscored(self):
        for result, label in [(None, "NO_LOOP_TRACE"),
                              (dict(first_ar=4095, overlaps=True), "IRQ_OVERLAP")]:
            row = compare(self.boundary, self.cfg, result)
            self.assertEqual(row["status"], label)
            self.assertEqual(row["model_job_p99"], "")
            self.assertEqual(row["delta_misses"], "")
            self.assertEqual(row["rtl_misses"], "200")


if __name__ == "__main__":
    unittest.main()
