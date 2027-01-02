# SPDX-License-Identifier: MIT
"""Reconstruct V0/V1 copies from software writes, independently of the planner."""

BASE, END, MMIO = 0x80000000, 0x80400000, 0x10002000


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def plan(src, dst, rows, cols, ss, ds):
    if not rows or not cols or (src | dst | ss | ds) & 3:
        return []
    for start, step in ((src, ss), (dst, ds)):
        if start < BASE or start + (rows-1)*step + 4*cols > END:
            return []
    # Compare occupied intervals, including overlap between different rows.
    i = j = 0
    while i < rows and j < rows:
        a, b = src + i*ss, dst + j*ds
        if abs(a-b) < 4*cols:
            return []
        if a < b:
            i += 1
        else:
            j += 1
    ops = []
    for i in range(rows):
        a, b, left = src + i*ss, dst + i*ds, cols
        while left:
            n = min(16, left, 1024-(a//4 % 1024), 1024-(b//4 % 1024))
            ops.extend([("R", a, n, a), ("W", b, n, a)])
            a, b, left = a+4*n, b+4*n, left-n
    return ops


class Oracle:
    def __init__(self):
        self.mem, self.regs, self.dest = {}, {}, {}
        self.unread = set()
        self.ops = []
        self.pos = self.jobs = self.rejected = self.copies = self.readbacks = 0
        self.repeat = self.stopped = False
        self.stop = None

    def finish(self):
        if self.ops:
            require(self.copies > self.previous, "missing complete descriptor")
            require(self.stopped if self.repeat else self.pos == len(self.ops),
                    "missing STOP or incomplete descriptor")

    def cpu(self, op, addr, data, mask, busy, grant):
        if BASE <= addr < END:
            key = addr & ~3
            if op == "W":
                lanes = sum(255 << (8*k) for k in range(4) if mask >> k & 1)
                self.mem[key] = (self.mem.get(key, 0) & ~lanes) | (data & lanes)
                require(key not in self.unread, "CPU overwrote unread DMA output")
                self.dest.pop(key, None)
            elif key in self.dest:
                require(data == self.dest[key], f"wrong CPU readback at {key:#x}")
                self.unread.discard(key)
                self.readbacks += 1
            return
        if op != "W" or not MMIO <= addr < MMIO+4096:
            return
        off = addr-MMIO
        if off in range(8, 32, 4):
            require(mask == 15, "partial descriptor in workload")
            self.regs[off] = data
        if off or not mask & 1:
            return
        if data & 2:
            self.stopped = True
            self.stop = grant
        elif data & 1 and not busy:
            self.finish()
            self.ops = plan(*(self.regs.get(i, 0) for i in range(8, 32, 4)))
            if not self.ops:
                self.rejected += 1
                return
            self.jobs += 1
            self.pos, self.previous = 0, self.copies
            self.repeat, self.stopped, self.stop = bool(data & 4), False, None
            # Source words were written by firmware, not learned from DMA R.
            self.source = {}
            for kind, a, n, _ in self.ops:
                if kind == "R":
                    for x in range(a, a+4*n, 4):
                        require(x in self.mem, f"uninitialized source {x:#x}")
                        self.source[x] = self.mem[x]

    def fragment(self, op, addr, payload, issue):
        require(self.ops, "DMA without legal descriptor")
        if self.pos == len(self.ops):
            require(self.repeat, "extra DMA burst")
            self.pos = 0
        kind, a, n, src = self.ops[self.pos]
        require((op, addr, len(payload)) == (kind, a, n),
                f"unexpected DMA {op} {addr:#x}, expected {kind} {a:#x} len {n}")
        if op == "R" and self.stop is not None:
            require(issue <= self.stop, "new DMA read after STOP")
        for k, (_, value, mask) in enumerate(payload):
            want = self.source[src+4*k]
            require(mask == 15 and value == want, f"DMA payload mismatch at {a+4*k:#x}")
            if op == "W":
                if not self.repeat:
                    require(a+4*k not in self.unread, "DMA overwrote unread output")
                self.unread.add(a+4*k)
                self.mem[a+4*k] = self.dest[a+4*k] = want
        self.pos += 1
        self.copies += int(self.pos == len(self.ops))
