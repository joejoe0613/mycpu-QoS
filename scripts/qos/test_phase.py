# SPDX-License-Identifier: MIT
import unittest
from phase import N, P, candidates, events


class PhaseTest(unittest.TestCase):
    def setUp(self):
        self.e = 3*P
        self.lines = []
        for i in range(N+1):
            t = self.e+i*P
            self.lines.extend([f"PHASE irq {t}", f"PHASE store {t+(500 if i==N else 31)} 1"])
        self.launch = [f"PHASE start    {self.e-5}"]

    def test_idle_stop_excluded(self):
        samples, addr, hit = events(self.lines, self.e, None)
        self.assertEqual((len(samples), max(x["latency"] for x in samples), addr, hit),
                         (200,31,[],None))

    def test_read_and_write_boundary(self):
        ar = f"PHASE addr {self.e-1} 1 2147483712 15"
        self.assertEqual(events(self.launch+[ar]+self.lines,self.e,P-5)[2][1], "AR")
        pair = [f"PHASE start {self.e-P}", f"PHASE addr {self.e-P+4} 1 0 15",
                f"PHASE addr {self.e-1} 0 64 15"]
        self.assertEqual(events(pair+self.lines,self.e,0)[2][1], "AW")

    def test_miss_is_not_a_hit(self):
        lines = self.launch+[f"PHASE addr {self.e} 1 64 15"]+self.lines
        self.assertIsNone(events(lines,self.e,P-5)[2])

    def test_invalid_evidence(self):
        for rows in [self.lines[:-1], self.lines[2:], self.launch+self.lines]:
            with self.assertRaises(ValueError):
                events(rows,self.e,None)
        with self.assertRaises(ValueError):
            events(self.launch+[f"PHASE addr {self.e-1} 1 64 3"]+self.lines,self.e,P-5)

    def test_descending_order(self):
        fixed = [0,1025,2055]
        self.assertEqual(list(candidates(fixed)),sorted(set(range(P))-set(fixed), reverse=True))


if __name__ == "__main__":
    unittest.main()
