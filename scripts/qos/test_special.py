# SPDX-License-Identifier: MIT
import json
import unittest

from task2_inputs import frozen
from special import (GRID, REF, align, evaluate, predict, profile, read, simulate)


class Special(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.configs = json.loads((frozen()/"calibration.json").read_text())["points"]
        cls.rows = list(read(frozen()/"phase.csv"))
        cpu = [r for r in read(frozen()/"cpu-profile.csv") if r["H"] == "2"]
        cls.trace = [profile([r for r in cpu if int(r["w"]) == w], 2, w) for w in (0, 1)]

    def test_dynamic_equivalence(self):
        def sequence():
            t = yield 3
            for delay in (1, 2, 7, 29):
                t = yield t+delay
        for policy in ("v0", "v1"):
            static = simulate(policy, 300, [3, 1, 2, 7, 29], rtl_dma=True)
            dynamic = simulate(policy, 300, [], rtl_dma=True, driver=sequence())
            self.assertEqual(static, dynamic)

    def test_bad_driver(self):
        def invalid():
            t = yield 10
            yield t-1
        with self.assertRaises(ValueError):
            simulate("v1", 200, [], rtl_dma=True, driver=invalid())

    def test_loop(self):
        p = self.configs["loop"]["settings"]
        rows = [r for r in self.rows if r["point"] == "loop"]
        phase = align(rows, p)
        result = predict(self.trace[0], p, "v1", 4091, phase=phase)
        self.assertEqual(result["first_ar"], 4095)
        self.assertEqual(len(result["times"]), 200)
        self.assertGreater(result["accesses"], 21800)
        self.assertEqual(result["preemptions"], 0)
        bad = [dict(r, first_ar="0") if r["offset"] == "4091" else r for r in rows]
        with self.assertRaises(ValueError):
            align(bad, p)

    def test_cutoff(self):
        cfg = self.configs["wait1"]
        row = next(r for r in self.rows if r["point"] == "wait1" and
                   r["policy"] == "v1" and r["offset"] == "1025")
        pred = predict(self.trace[1], cfg["settings"], "v1", 1025)
        self.assertGreater(pred["preemptions"], 0)
        self.assertEqual(len(pred["times"]), 199)
        rec = evaluate(row, cfg, pred)
        self.assertEqual(rec["model_misses"], 200)
        changed = evaluate(dict(row, misses="0", cpu_wait="0", job_p99="1"), cfg, pred)
        for k in ("model_misses", "model_cpu_wait", "model_job_p99"):
            self.assertEqual(changed[k], rec[k])

    def test_no_dma(self):
        cfg = self.configs["wait1"]
        pred = predict(self.trace[1], cfg["settings"], "v1", 819200+6000)
        self.assertEqual(pred["preemptions"], 0)
        self.assertEqual(pred["cpu_wait"], 0)
        self.assertEqual(pred["job_p99"], 1197)


if __name__ == "__main__":
    unittest.main()
