# SPDX-License-Identifier: MIT
"""Join 3G-3B firmware records, 3C-1 CPU accesses and 3C-2 MARK counters."""
import csv
import sys
from collections import defaultdict
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from access import symbols
from check_contention import compare
from counters import FIELDS, check
from parse import N, match, write


def equal(label, actual, expected):
    if actual != expected:
        raise ValueError(f"{label}: got {actual}, expected {expected}")


def records(path):
    with path.open(newline="") as f:
        yield from csv.DictReader(f, strict=True)


def check_dma(hw):
    # Only this aligned, 64 KiB, one-burst-at-a-time copy uses 16-beat
    # read/write pairs. At either MARK, 0..16 beats may still be in flight.
    b, r, w = hw["b"], hw["r_beats"], hw["w_beats"]
    for key, value, bound in (("R-W", r-w, 16), ("R-16B", r-16*b, 16),
                              ("W-16B", w-16*b, 16),
                              ("starts-2B", hw["dma_starts"]-2*b, 2)):
        if abs(value) > bound:
            raise ValueError(f"DMA {key}={value} outside +/-{bound}")
    equal("write bytes", hw["w_bytes"], 4*w)


def scan(rows, start, stop, table, result, jobs):
    samples = defaultdict(list)
    seen = set()
    prev = None
    wait = payload = count = 0
    first = 0
    for count, x in enumerate(rows, 1):
        label = f"access row {count}"
        op, kind = x["op"], x["kind"]
        issue, accept, end = (int(x[k]) for k in ("issue", "accepted", "response"))
        if not start < issue <= accept < end <= stop or (prev and issue < prev):
            raise ValueError(f"{label}: invalid edge order or outside MARK")
        equal(label+" gap", x["gap"], "" if prev is None else str(issue-prev))
        prev = end
        channels = {"R": ("ar",), "W": ("aw", "w")}[op]
        edges = [int(x[k]) for k in channels]
        if min(edges) < issue or any(x[k] for k in ("ar","aw","w") if k not in channels):
            raise ValueError(f"{label}: invalid {op} handshake")
        equal(label+" accepted", accept, max(edges))
        for key, duration in (("wait", accept-issue), ("service", end-accept),
                              ("latency", end-issue)):
            equal(label+" "+key, int(x[key]), duration)
        wait += accept-issue
        addr = int(x["addr"], 16)
        target = "other"
        if table <= addr < table+256:
            target = "table"
        elif result <= addr < result+64*N:
            target = "result"
        equal(label+" kind", kind, target)
        if target == "other":
            equal(label+" job", x["job"], "")
        else:
            job, index = divmod(payload, 80)
            equal(label+" job", x["job"], str(job))
            if not index:
                first = issue
            if job >= N or addr % 4 or addr in seen:
                raise ValueError(f"{label}: duplicate or invalid job word")
            seen.add(addr)
            equal(label+" direction", op, "R" if target == "table" else "W")
            if target == "result":
                equal(label+" result owner", (addr-result)//64, job)
            if index == 79:
                if end-first > int(jobs[job]["duration"]):
                    raise ValueError(f"job {job}: access span exceeds firmware duration")
                seen.clear()
            payload += 1
        for group in (kind, "all"):
            samples[group, op].append(end-issue)
    equal("payload words", payload, 80*N)
    stats = {}
    for key, values in samples.items():
        values.sort()
        n = len(values)
        stats[key] = (n, values[0], values[(n-1)//2], values[(99*n-1)//100], values[-1])
    return count, wait, stats


def point(root, ref, name, summary):
    a = root / "access" / name
    for suffix in (".marks", ".stdout"):
        if a.with_suffix(suffix).read_bytes() != (ref / (name+suffix)).read_bytes():
            raise ValueError("access replay differs from firmware "+suffix)
    with redirect_stdout(StringIO()):
        hw = check(root / "counters" / name, ref)
    check_dma(hw)
    equal("MARK cycles", hw["cycles"], int(summary["C"]))
    equal("completed jobs", int(summary["completed"]), N)
    start = match(r"mark cycle=(\d+) instret=\d+", a.with_suffix(".marks").read_text().splitlines()[0])[0]
    jobs = list(records(ref / (name+".jobs.csv")))
    count, wait, stats = scan(records(a.with_suffix(".access.csv")), start,
                              start+hw["cycles"], *symbols(a.with_suffix(".nm")), jobs)
    equal("cpu_starts vs access rows", hw["cpu_starts"], count)
    equal("cpu_wait vs sum(wait)", hw["cpu_wait"], wait)
    saved = {}
    for row in records(a.with_suffix(".latency.csv")):
        key = row["kind"], row["op"]
        if key in saved:
            raise ValueError(f"duplicate latency group {key}")
        saved[key] = tuple(int(row[k]) for k in ("count","minimum","p50","p99","maximum"))
    equal("latency groups", saved, stats)
    return dict(**hw, access_rows=count, trace_wait=wait, table_p99=stats["table","R"][3],
                result_p99=stats["result","W"][3], jobs=N, deadline=summary["D"],
                misses=summary["misses"], response_p99=summary["response_p99"])


def verify_exports(root, ref, rows):
    # Compare by case, independent of presentation order.
    for file in ("comparison.csv", "counters.csv"):
        if file == "comparison.csv":
            expected = list(records(ref/file))
            path = root/"contention"/file
            def key(r):
                return "{policy}-h{H}-w0-{dma}-{bg}".format(**r)
        else:
            fields = ["case", *FIELDS, "read_bytes", "write_B_per_cycle", "traffic_B_per_cycle"]
            expected = [{k: r[k] for k in fields} for r in rows]
            path = root/"counters"/file
            def key(r):
                return r["case"]
        saved = list(records(path))
        equal(file+" row count", len(saved), len(expected))
        by_case = {key(r): r for r in saved}
        equal(file+" cases", set(by_case), set(map(key, expected)))
        for item in expected:
            name = key(item)
            for field, value in item.items():
                equal(f"{name} {file} {field}", by_case[name].get(field), str(value))


def run(root):
    dest = root / "cross-validation.csv"
    dest.unlink(missing_ok=True)
    rows = []
    # Replay raw firmware data in isolation, preserving the original files.
    with TemporaryDirectory() as folder:
        ref = Path(folder)
        for h in (0, 2):
            for policy in ("v0", "v1"):
                for mode in ("idle-wfi", "stream-wfi", "stream-loop"):
                    for ext in ("marks", "stdout"):
                        name = f"{policy}-h{h}-w0-{mode}.{ext}"
                        (ref/name).write_bytes((root/"contention"/name).read_bytes())
        with redirect_stdout(StringIO()):
            compare(ref)
        for s in records(ref/"comparison.csv"):
            name = "{policy}-h{H}-w0-{dma}-{bg}".format(**s)
            try:
                r = point(root, ref, name, s)
            except (ValueError, KeyError, IndexError, TypeError, csv.Error, OSError) as exc:
                raise ValueError(f"{name}: {exc}") from exc
            rows.append(r)
            print(f"PASS {name} RAM={r['access_rows']} wait={r['trace_wait']} "
                  f"misses={r['misses']} write_B/cycle={r['write_B_per_cycle']}")
        verify_exports(root, ref, rows)
    equal("unique cases", len({r["case"] for r in rows}), 12)
    write(dest, rows)
    print(f"PASS {len(rows)} cases, {N*len(rows)} completed jobs, CPU counts and waits match")


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1] if len(sys.argv) > 1 else "build/qos"))
    except (ValueError, OSError, KeyError, csv.Error) as exc:
        sys.exit(f"FAIL {exc}")
