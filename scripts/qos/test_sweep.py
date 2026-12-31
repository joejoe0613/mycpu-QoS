# SPDX-License-Identifier: MIT
"""Fast checks for measurement edges, scheduling controls and aggregation."""
import unittest
from itertools import product

from check_sweep import report, summarize
from dma_model import Fragment
from sweep import read_in_range, P, engine, in_range, inputs, key, timer_limit


class Sweep(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan, cls.cfg, cls.start, cls.traces = inputs()

    def test_measurement_edges(self):
        for h, w, b in product((0, 2, 4), (0, 1), (1, 2, 4, 8, 16)):
            f = Fragment(7, 7+h+b*(1+w), "W", 0, b)
            for lo in range(6, f.end+2):
                for hi in (lo, lo+1, lo+5, lo+64):
                    self.assertEqual(in_range(7, b, h, lo, hi),
                                     sum(lo <= x < hi for x in f.payload(h, w)))

    def test_read_edges(self):
        for h, w, b in product((0, 2, 4), (0, 1), (1, 2, 4, 8, 16)):
            f = Fragment(7, 7+h+b*(1+w), "R", 0, b)
            for lo in range(6, f.end+2):
                for hi in (lo, lo+1, lo+5, lo+64):
                    self.assertEqual(read_in_range(7, b, h, w, lo, hi),
                                     sum(lo <= x < hi for x in f.payload(h, w)))

    def test_task_population(self):
        from prediction import reduce_group
        import csv
        from grid import ROOT
        with (ROOT/"results/qos/model/h2-win2048-lat6.csv").open() as f:
            rows = [r for r in csv.DictReader(f) if r["config"] == "v3"]
        score = reduce_group(rows)
        self.assertEqual((score["task_max_in"], score["task_max_out"]), (8, "NA"))
        self.assertEqual((score["misses"], score["eligible"]), (200, 0))
        rows[0]["thr"] = rows[0]["write_B_per_cycle"]
        with self.assertRaises(ValueError):
            reduce_group(rows)

    def test_software_edges(self):
        self.assertEqual([timer_limit(t, 2048, 190, 172, 4)
                          for t in (P-19, P-18, P, P+2219, P+2220)], [16, 4, 4, 4, 16])

    def test_plan(self):
        keys = {key(r, self.cfg[r["point"]], self.start) for r in self.plan}
        self.assertEqual(len(keys), 1216)
        primary = [r for r in self.plan if r["point"] == "h2-win2048-lat6" and r["config"] == "v2s"]
        self.assertEqual({key(r, self.cfg[r["point"]], self.start)[10] for r in primary},
                         {182, 190, 198})

    def test_unsplit(self):
        args = (2, 0, 2048, 6, 0, 0, 4091, 8, 10**9, 0, 0, False, 0)
        base = engine(self.traces[2,0], "v1", *args)
        self.assertEqual(base, engine(self.traces[2,0], "v2-16", *args))
        self.assertEqual(base["first_ar_minus_E"], -1)
        self.assertEqual(base["job_p99"], 2233)

    def test_strict_credit(self):
        for policy in ("v2q-4", "v3"):
            data = engine(self.traces[2,0], policy, 2, 0, 2048, 6, 0, 0, 0,
                          8, 16, 0, 0, False, 0)
            self.assertLessEqual(data["w_bytes"], 201*16*4)
            self.assertGreaterEqual(data["w_bytes"], 199*16*4)

    def test_worst_offset(self):
        rows = [dict(offset=x, fit="FIT", misses=0, lead="", deadline=100,
                     job_p99=80, job_max=90, max_in_latency=6, write_B_per_cycle=x+1)
                for x in range(4)]
        groups = {("p", k, ""): [r.copy() for r in rows] for k in ("v1", "v2-2", "v3")}
        groups["p","v3",""][-1]["misses"] = 1
        summary = summarize(groups)
        self.assertEqual(summary[-1]["mean_write_B_per_cycle"], "2.50000000")
        self.assertFalse(summary[-1]["eligible"])
        self.assertEqual(report(summary)[0]["v3_gain_pct"], "")
        with self.assertRaises(ValueError):
            summarize({("p","v3",""): rows[:3]})


if __name__ == "__main__":
    unittest.main()
