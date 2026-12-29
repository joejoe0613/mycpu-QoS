# SPDX-License-Identifier: MIT
"""Extract CPU D-port RAM requests from a periodic MyCPU observation window."""
import argparse
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from obslib import Trace, sha256_file
from parse import N, write

MARK = 0x10001018
FIELDS = "aw.valid aw.ready aw.addr w.valid w.ready w.data w.strb b.valid b.ready b.resp ar.valid ar.ready ar.addr r.valid r.ready r.resp".split()


def samples(trace):
    # Decode only the bus fields. Avoid building nested pipeline/CSR objects
    # for every cycle. Trace has already checked offsets, sizes and trailer.
    fields = {f["name"]: f for f in trace.header["fields"]}
    fmt = "<"
    pos = 0
    for name in FIELDS:
        f = fields["bus." + name]
        gap = f["offset"] - pos
        size = 4 if name.endswith((".addr", ".data")) else 1
        if gap < 0 or size != f["bytes"]:
            raise ValueError("unexpected bus layout at " + name)
        fmt += f"{gap}x" + ("I" if size == 4 else "B")
        pos = f["offset"] + size
    fmt += str(trace.header["record_bytes"] - pos) + "x"
    return struct.iter_unpack(fmt, trace._body)


def transactions(records, first):
    """Single outstanding T5 master. Retire old access before new VALID."""
    req = None
    for t, row in enumerate(records, first):
        av, ay, addr, wv, wy, data, mask, bv, by, br, rv, ry, ra, dv, dy, dr = row
        if bv or dv:
            # First edge can retire the access preceding the opening MARK.
            if t != first:
                if (not req or not req["accepted"] or bv + dv != 1 or
                        bool(bv) != (req["op"] == "W") or
                        (bv and (not by or br)) or (dv and (not dy or dr))):
                    raise ValueError(f"edge {t}: missing request, stalled or bad response")
                yield dict(req, response=t, latency=t-req["issue"],
                           wait=req["accepted"]-req["issue"], service=t-req["accepted"])
                req = None
        if req is None and (av or wv or rv):
            if rv and (av or wv) or av != wv:
                raise ValueError(f"edge {t}: invalid T5 launch")
            req = dict(op="R" if rv else "W", addr=ra if rv else addr,
                       issue=t, ar=0, aw=0, w=0, accepted=0,
                       data=data if wv else 0, mask=mask if wv else 0)
        if req is None:
            continue
        read = req["op"] == "R"
        if (rv != (read and not req["ar"]) or av != (not read and not req["aw"])
                or wv != (not read and not req["w"])
                or (rv and ra != req["addr"]) or (av and addr != req["addr"])
                or (wv and (data != req["data"] or mask != req["mask"]))):
            raise ValueError(f"edge {t}: changed payload, repeated or dropped VALID")
        if av and ay:
            req["aw"] = t
        if wv and wy:
            req["w"] = t
        if rv and ry:
            req["ar"] = t
        if req["ar"] or (req["aw"] and req["w"]):
            req["accepted"] = max(req["ar"], req["aw"], req["w"])
    if req:
        raise ValueError("unfinished transaction")


def symbols(path):
    found = {}
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[-1] in ("table", "result"):
            addr, size, _, name = parts
            if name in found or int(size, 16) != dict(table=256, result=N*64)[name]:
                raise ValueError("ambiguous or incorrect symbol " + name)
            found[name] = int(addr, 16)
    return found["table"], found["result"]


def extract(txns, start, stop, base, size, table, result, jobs=N):
    marks, rows = [], []
    payload = 0
    seen = set()
    last = None
    for x in txns:
        a, op = x["addr"], x["op"]
        if a == MARK:
            marks.append((x["issue"], x["response"], x["data"], x["mask"], op))
        if not base <= a < base + size:
            continue
        if not start < x["issue"] < x["response"] <= stop:
            raise ValueError("RAM access crosses MARK")
        kind = "other"
        if table <= a < table + 256:
            kind = "table"
        if result <= a < result + jobs*64:
            kind = "result"
        job = ""
        if kind != "other":
            job, index = divmod(payload, 80)
            # The order of volatile loads in a C addition is unspecified.
            # Require each word once, without assuming a compiler load order.
            if (a % 4 or a in seen or (kind == "table" and op != "R") or
                    (kind == "result" and (op != "W" or x["mask"] != 15
                                             or (a-result)//64 != job))):
                raise ValueError(f"unexpected job access {job}/{index} at {a:#x}")
            seen.add(a)
            payload += 1
            if index == 79:
                seen.clear()
        rows.append(dict(job=job, kind=kind, op=op, addr=f"0x{a:08x}",
                         issue=x["issue"], ar=x["ar"] or "", aw=x["aw"] or "",
                         w=x["w"] or "", accepted=x["accepted"], response=x["response"],
                         wait=x["wait"], service=x["service"], latency=x["latency"],
                         gap="" if last is None else x["issue"]-last))
        last = x["response"]
    if marks != [(t-1, t+1, i, 15, "W") for i, t in enumerate((start, stop), 1)]:
        raise ValueError(f"MARK alignment mismatch: {marks}")
    if payload != jobs*80:
        raise ValueError(f"incomplete payload: {payload} accesses")
    return rows


def profile(stem, obs, elf):
    def path(ext):
        return Path(str(stem) + ext)
    a, b, end = path(".marks").read_text().splitlines()
    start, stop = [int(re.fullmatch(r"mark cycle=(\d+) instret=\d+", s)[1]) for s in (a, b)]
    cycles, instret = map(int, re.fullmatch(r"end cycles=(\d+) instret=(\d+) exit=0", end).groups())
    tr = Trace(obs)
    h = tr.header
    if (h["first"] != start-2 or tr.count != stop-start+3 or
            h["elf_sha256"] != sha256_file(elf) or
            tr.trailer["end"] != dict(cycles=cycles, instret=instret, how="exit=0")):
        raise ValueError("trace/ELF/window mismatch")
    rows = extract(transactions(samples(tr), start-1), start, stop,
                   h["ram_base"], h["ram_bytes"], *symbols(path(".nm")))
    stats = []
    for kind in ("table", "result", "other", "all"):
        for op in ("R", "W"):
            vals = sorted(r["latency"] for r in rows if r["op"] == op
                          and kind in ("all", r["kind"]))
            if vals:
                n = len(vals)
                stats.append(dict(kind=kind, op=op, count=n, minimum=vals[0],
                                  p50=vals[(n-1)//2], p99=vals[(99*n-1)//100],
                                  maximum=vals[-1]))
    write(path(".access.csv"), rows)
    write(path(".latency.csv"), stats)
    print(f"PASS {stem.name}: RAM={len(rows)} table={64*N} result={16*N}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("stem", "obs", "elf"):
        parser.add_argument(name, type=Path)
    profile(**vars(parser.parse_args()))
