# SPDX-License-Identifier: MIT
"""Directed tests of T5 launch, handshake and response pairing."""
import unittest
from access import MARK, extract, transactions

RAM = 0x80000000


def edge(ar=None, aw=None, w=None, r=False, b=False, stall="", err=0):
    return (aw is not None, "a" not in stall, aw or 0,
            w is not None, "w" not in stall, w or 0, 15,
            b, 1, err, ar is not None, "r" not in stall, ar or 0, r, 1, err)


def decode(*seq):
    return list(transactions(seq, 10))


class AccessTest(unittest.TestCase):
    def test_stall_and_handoff(self):
        x, y = decode(edge(ar=RAM, stall="r"), edge(ar=RAM), edge(),
                      edge(r=True, aw=RAM+4, w=3), edge(b=True))
        self.assertEqual((x["wait"], x["service"], x["latency"]), (1, 2, 3))
        self.assertEqual(x["response"], y["issue"])
        self.assertEqual(y["latency"], 1)

    def test_split_write(self):
        for stall, second, expected in (("w", edge(w=5), (10, 11)),
                                        ("a", edge(aw=RAM), (11, 10))):
            x, = decode(edge(aw=RAM, w=5, stall=stall), second, edge(b=True))
            self.assertEqual((x["aw"], x["w"]), expected)
            self.assertEqual((x["wait"], x["service"]), (1, 1))

    def test_invalid_payload(self):
        for second in (edge(), edge(ar=RAM+4)):
            with self.assertRaises(ValueError):
                decode(edge(ar=RAM, stall="r"), second, edge(r=True))

    def test_invalid_response(self):
        for last in (edge(), edge(r=True, err=2), edge(b=True)):
            with self.assertRaises(ValueError):
                decode(edge(ar=RAM), last)
        with self.assertRaises(ValueError):
            decode(edge(), edge(r=True))

    def test_mark_and_mmio_filter(self):
        seq = [edge(aw=MARK, w=1), edge(), edge(b=True),
               edge(ar=0x10001000), edge(r=True), edge(ar=RAM+8192), edge(r=True)]
        for i in range(16):
            for j in range(4):
                seq += [edge(ar=RAM+16*i+4*j), edge(r=True)]
            seq += [edge(aw=RAM+4096+4*i, w=i), edge(b=True)]
        seq += [edge(aw=MARK, w=2), edge(), edge(b=True)]
        args = (11, 10+len(seq)-2, RAM, 65536, RAM, RAM+4096, 1)
        tx = decode(*seq)
        rows = extract(tx, *args)
        self.assertEqual(len(rows), 81)
        self.assertEqual(rows[0]["kind"], "other")
        self.assertEqual(rows[1]["gap"], 1)
        self.assertEqual(rows[-1]["kind"], "result")
        with self.assertRaises(ValueError):
            extract(tx[:-2]+tx[-1:], *args)
        with self.assertRaises(ValueError):
            extract(tx[1:], *args)


if __name__ == "__main__":
    unittest.main()
