// SPDX-License-Identifier: MIT
#pragma once

// One outstanding CPU operation and one serialized DMA fragment. Complete
// the old owner before sampling a new grant on the same edge.
#ifdef SIM_QOS_TRACE
struct QosTrace {
    struct Request {
        uint64_t issue = 0, grant = 0, addr = 0, data = 0, strb = 0;
        bool write = false, window = false, busy = false;
    } cpu;
    struct Fragment {
        uint64_t issue = 0, grant = 0, addr = 0, beats = 0;
        bool write = false, window = false, forced = false;
        std::string payload;

        void beat(uint64_t cycle, unsigned data, unsigned mask)
        {
            if (!payload.empty())
                payload += ',';
            payload += std::to_string(cycle) + ':' + std::to_string(data) +
                       ':' + std::to_string(mask);
        }
    } dma;
    bool window = false;

    void sample(const Vsim &t, uint64_t c)
    {
        using U = unsigned long long;
        if (window != t.qtrace_window) {
            window = t.qtrace_window;
            std::fprintf(stderr, "qos edge %llu %llu %u\n", U(c),
                         U(t.qtrace_time), unsigned(window));
        }
        if (t.qtrace_cv && !cpu.issue) {
            cpu = {c, 0, t.qtrace_ca, t.qtrace_cd, t.qtrace_cs,
                   bool(t.qtrace_cw), window, bool(t.qtrace_busy)};
        }
        if (t.qtrace_cf)
            cpu.grant = c;
        if (t.qtrace_cr || t.qtrace_cb) {
            std::fprintf(stderr, "qos cpu %llu %llu %llu %c %llu %llu %llu %u %u\n",
                         U(cpu.issue), U(cpu.grant), U(c), cpu.write ? 'W' : 'R',
                         U(cpu.addr), U(cpu.write ? cpu.data : t.qtrace_rd),
                         U(cpu.write ? cpu.strb : 15), unsigned(cpu.window), unsigned(cpu.busy));
            cpu = {};
        }
        if (t.qtrace_dr)
            dma.beat(c, t.qtrace_data, 15);
        if ((t.qtrace_dr && t.qtrace_last) || t.qtrace_db) {
            std::fprintf(stderr, "qos dma %llu %llu %llu %c %llu %llu %u %u %s\n",
                         U(dma.issue), U(dma.grant), U(c), dma.write ? 'W' : 'R',
                         U(dma.addr), U(dma.beats), unsigned(dma.window),
                         unsigned(dma.forced), dma.payload.c_str());
            dma = {};
        }
        if (t.qtrace_dv && !dma.issue) {
            dma.issue = c;
            dma.addr = t.qtrace_da;
            dma.beats = t.qtrace_len + 1;
            dma.write = t.qtrace_dw;
            dma.window = window;
        }
        if (t.qtrace_df) {
            dma.grant = c;
            dma.forced = t.qtrace_forced;
        }
        if (t.qtrace_wf)
            dma.beat(c, t.qtrace_wd, t.qtrace_strb);
    }
};
#endif
