# SPDX-License-Identifier: MIT
"""Offline checks use pinned evidence or temporary fixtures, never new RTL claims."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from phase import check_marks
from r7 import N, P, REF, compare, frozen, read, validate_isr, validate_phase, write


class Refresh(unittest.TestCase):
    def test_mark_delta(self):
        stem = REF/"verify/r3-r4/stream"
        row, = read(stem.with_suffix(".audit.csv"))
        hw = {k: int(v) for k,v in row.items() if k != "thr"}
        hw["cycles"] = hw.pop("cycle")
        check_marks(stem, hw)
        for key in hw.keys() - {"begin", "end"}:
            with self.assertRaisesRegex(ValueError, "MARK mismatch"):
                check_marks(stem, dict(hw, **{key: hw[key]+1}))

    def test_latency(self):
        row = dict(epoch=P, isr_max=45)
        samples = [dict(job=k, irq=P*(k+1), store=P*(k+1)+45, latency=45) for k in range(N)]
        validate_isr(row, samples)
        for bad in (samples[:-1], samples[::-1], samples+[samples[-1]],
                    [dict(samples[0], latency=44)]+samples[1:]):
            with self.assertRaises(ValueError):
                validate_isr(row, bad)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for f in ("phase.csv","calibration.json","cpu-profile.csv"):
            shutil.copyfile(frozen()/f, self.folder/f)

    def test_lead(self):
        f = self.folder/"calibration.json"
        data = json.loads(f.read_text())
        next(iter(data["points"].values()))["A"] += 1
        f.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            validate_phase(self.folder)

    def test_pairing(self):
        compare(self.folder)
        rows = list(read(self.folder/"changes.csv"))
        self.assertEqual(len(rows), 430)
        self.assertTrue(all(float(r["delta_cpu_wait"]) == 0 for r in rows))
        path = self.folder/"phase.csv"
        source = list(read(path))
        source[2]["cpu_wait"] = str(int(source[2]["cpu_wait"])+3)
        write(path, source)
        compare(self.folder)
        self.assertEqual(float(list(read(self.folder/"changes.csv"))[2]["delta_cpu_wait"]), 3)
        source[2]["deadline"] = "0"
        write(path, source)
        with self.assertRaises(ValueError):
            compare(self.folder)

    def test_changed_boundary(self):
        f = self.folder/"calibration.json"
        data = json.loads(f.read_text())
        name, cfg = next(iter(data["points"].items()))
        cfg["offsets"][-1] -= 1
        f.write_text(json.dumps(data))
        path = self.folder/"phase.csv"
        rows = list(read(path))
        for r in rows:
            if r["point"] == name and r["boundary"]:
                for k in ("start", "offset"):
                    r[k] = str(int(r[k])-1)
        write(path, rows)
        compare(self.folder)
        skipped = [r for r in read(self.folder/"changes.csv") if r["same_offset"] == "0"]
        self.assertEqual(len(skipped), 2)
        self.assertTrue(all(r["delta_cpu_wait"] == "" for r in skipped))


if __name__ == "__main__":
    unittest.main()
