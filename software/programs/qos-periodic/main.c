// SPDX-License-Identifier: MIT
// Idle-DMA calibration, tick divisor 1. A cold boot runs below 2^32 ticks.
#include <mmio.h>
#include <stdio.h>

enum { N = 200, P = 4096, START = 0 };
static volatile unsigned table[64], result[N][16];
static volatile unsigned epoch, released, pending, ended, observed[N];
static unsigned begin[N], finish[N];

static inline unsigned now(void)
{
    unsigned t;
    __asm__ volatile("csrr %0, time" : "=r"(t) : : "memory");
    return t;
}

static inline void arm(unsigned t)
{
    mmio_write32(CLINT_BASE + CLINT_MTIMECMP_LO, ~0u);
    mmio_write32(CLINT_BASE + CLINT_MTIMECMP_HI, 0);
    mmio_write32(CLINT_BASE + CLINT_MTIMECMP_LO, t);
}

static inline unsigned release(unsigned k)
{
    return epoch + k * P + START;
}

__attribute__((interrupt("machine"), aligned(4))) static void timer(void)
{
    unsigned t = now(), cause;
    __asm__ volatile("csrr %0, mcause" : "=r"(cause));
    if (cause != 0x80000007u || ended) {
        mmio_write32(SIMCTRL_BASE + SIMCTRL_EXIT, 2);
        for (;;) {}
    }
    unsigned k = released;
    if (k == N) {
        mmio_write32(SIMCTRL_BASE + SIMCTRL_MARK, 2);
        arm(~0u);
        ended = 1;
        return;
    }
    if (k == 0)
        mmio_write32(SIMCTRL_BASE + SIMCTRL_MARK, 1);
    observed[k] = t;
    pending++;
    released = k + 1;
    // Absolute deadlines avoid phase drift if a handler runs late.
    arm(k + 1 == N ? epoch + N * P : release(k + 1));
}

__attribute__((noinline)) static void job(unsigned k)
{
    for (unsigned i = 0; i < 16; i++) {
        unsigned j = 4 * i;
        unsigned sum = table[j] + table[j+1] + table[j+2] + table[j+3];
        result[k][i] = sum + k;
    }
}

int main(void)
{
    for (unsigned i = 0; i < 64; ++i)
        table[i] = i + 1;
    __asm__ volatile("csrci mstatus, 8\ncsrw mtvec, %0\ncsrw mie, %1"
                     : : "r"(timer), "r"(128u) : "memory");
    unsigned setup = now();
    if (setup > ~0u - (N + 4) * P)
        return 3;
    epoch = (setup + 3 * P - 1) & ~(P - 1u);
    arm(release(0));
    unsigned count = 0;
    for (;;) {
        // MIE is clear for the test/dequeue and WFI. MTIE remains enabled.
        if (ended)
            break;
        if (!pending) {
            __asm__ volatile("wfi\ncsrsi mstatus, 8\ncsrci mstatus, 8" ::: "memory");
            continue;
        }
        pending--;
        __asm__ volatile("csrsi mstatus, 8" ::: "memory");
        begin[count] = now();
        job(count);
        finish[count] = now();
        count++;
        __asm__ volatile("csrci mstatus, 8" ::: "memory");
    }
    __asm__ volatile("csrw mie, zero" ::: "memory");

    // Validate only after MARK 2. Sum of four consecutive table entries.
    if (released != N || pending + count != N)
        return 4;
    unsigned idle = 0, end = epoch + N * P;
    for (unsigned k = 0; k < count; k++) {
        for (unsigned i = 0; i < 16; i++)
            if (result[k][i] != 16 * i + 10 + k)
                return 5;
        unsigned duration = finish[k] - begin[k];
        if (duration > idle)
            idle = duration;
    }
    // Provisional idle calibration, rounded down for integer finish ticks.
    unsigned d = 3 * idle / 2, misses = 0;
    int worst = 0x7fffffff;
    printf("perf: setup=%u epoch=%u idle=%u D=%u\n", setup, epoch, idle, d);
    for (unsigned k = 0; k < N; ++k) {
        unsigned f = finish[k] <= end ? finish[k] : 0;
        int slack = (int)(release(k) + d) - (int)(f ? f : end);
        if (!f || slack < 0)
            ++misses;
        if (slack < worst)
            worst = slack;
        printf("perf: job=%u isr=%u begin=%u finish=%u\n",
               k, observed[k], begin[k], f);
    }
    printf("perf: periods=%u misses=%u worst_slack=%d\n", N, misses, worst);
    puts("check: PASS");
    return 0;
}
