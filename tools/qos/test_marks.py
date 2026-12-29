"""Synthetic tests of the log contract, independent of a RISC-V toolchain."""
import unittest

from parse_marks import parse

PAIR = "mark cycle=10 instret=5\nmark cycle=30 instret=18\n"
END = "end cycles=60 instret=35 exit=0\n"
HPM = "perf: hpm cycles=15 instret=9 events=1,3,0,1,1,1,1,1\n"


class MarksTest(unittest.TestCase):
    def test_multiple(self):
        marks = PAIR + "mark cycle=35 instret=19\nmark cycle=55 instret=33\n" + END
        rows = parse(marks, HPM + "noise\n" + HPM, "qr", "base")
        self.assertEqual([r["mark_instret"] for r in rows], [13, 14])
        self.assertEqual(rows[1]["region"], 2)
        self.assertEqual(rows[0]["mark_cycles"], 20)
        self.assertEqual(rows[0]["hpm_cycles"], 15)

    def test_bad_marks(self):
        for data in (END, PAIR, PAIR + END.replace("exit=0", "stop=timeout"),
                     PAIR + END.replace("exit=0", "exit=1"), PAIR[PAIR.index("\n")+1:] + END,
                     PAIR.replace("30", "9") + END, PAIR.replace("18", "29") + END,
                     PAIR + END.replace("35", "17")):
            with self.subTest(data=data), self.assertRaises(ValueError):
                parse(data, HPM, "test", "v1")

    def test_bad_reports(self):
        for report in ("", HPM * 2, HPM.replace("15", "14"), HPM.replace(",3,", ","),
                       HPM.replace("15", "25").replace("=9 ", "=19 ")):
            with self.subTest(report=report), self.assertRaises(ValueError):
                parse(PAIR + END, report, "test", "v1")


if __name__ == "__main__":
    unittest.main()
