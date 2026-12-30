// SPDX-License-Identifier: MIT
// Idle calibration and repeat DMA, tick divisor 1. A cold boot runs below 2^32 ticks.
#include <mmio.h>
#include <stdio.h>
#include <qos.h>

enum { N = 200, P = 4096, START = 0 };
static volatile unsigned table[64], result[N][16];
static volatile unsigned epoch, released, pending, ended, observed[N];
static unsigned begin[N], finish[N];

// A nonzero baseline comes from the matching idle WFI run, never the
// measured duration under contention. Volatile settings keep one code path.
#ifndef IDLE_TICKS
#define IDLE_TICKS 0
#endif
#ifndef LOOP_BG
#define LOOP_BG 0
#endif
static volatile unsigned baseline = IDLE_TICKS, loop_mode = LOOP_BG;
enum { WORDS = 16384, BG_WORDS = 4096, PAD = 16 };
struct buffer {
    unsigned before[PAD], data[WORDS], after[PAD];
};
static volatile struct buffer src __attribute__((aligned(4096)));
static volatile struct buffer dst __attribute__((aligned(4096)));
static volatile unsigned bg[BG_WORDS];
static volatile unsigned dma_at_end;

static inline unsigned now(void)
{
    unsigned t;
    __asm__ volatile("csrr %0, time" : "=r"(t) : : "memory");
    return t;
}

static unsigned pattern(unsigned i)
{
    return 0x9e3779b1u * (i + 1) ^ 0xa53c580fu;
}

static int configure(void)
{
    for (unsigned i = 0; i < PAD; i++) {
        src.before[i] = dst.before[i] = 0xabc00000u + i;
        src.after[i] = dst.after[i] = 0xdef00000u + i;
    }
    for (unsigned i = 0; i < WORDS; i++) {
        src.data[i] = pattern(i);
        dst.data[i] = ~pattern(i);
    }
    qos_write(QOS_REG_STATUS, QOS_DONE | QOS_ERR);
    qos_write(QOS_REG_SRC, (uintptr_t) src.data);
    qos_write(QOS_REG_DST, (uintptr_t) dst.data);
    qos_write(QOS_REG_ROWS, 1);
    qos_write(QOS_REG_COLS, WORDS);
    qos_write(QOS_REG_SRC_STRIDE, 0);
    qos_write(QOS_REG_DST_STRIDE, 0);
#ifdef PHASE_OFFSET
    qos_write(QOS_REG_GAP, PHASE_GAP);
#else
    qos_write(QOS_REG_GAP, 0);
#endif
    qos_write(QOS_REG_WIN_PERIOD, P);
    qos_write(QOS_REG_WIN_START, START);
#ifdef PHASE_OFFSET
    qos_write(QOS_REG_WIN_LEN, PHASE_LEN);
    qos_write(QOS_REG_LAT_MAX, PHASE_LAT);
    qos_write(QOS_REG_GUARD, PHASE_GUARD);
    qos_write(QOS_REG_BUDGET_R, PHASE_BUDGET);
    qos_write(QOS_REG_BUDGET_W, PHASE_BUDGET);
    qos_write(QOS_REG_QOS_CTRL, QOS_WIN_ENABLE | QOS_APPLY |
              (PHASE_BUDGET ? QOS_READ_ENABLE | QOS_WRITE_ENABLE : 0));
#else
    qos_write(QOS_REG_WIN_LEN, P / 2);
    qos_write(QOS_REG_LAT_MAX, 6);
    qos_write(QOS_REG_GUARD, 0);
    qos_write(QOS_REG_QOS_CTRL, QOS_WIN_ENABLE | QOS_APPLY);
#endif
    for (unsigned n = 0; n < P; n++) {
        unsigned status = qos_read(QOS_REG_QOS_STATUS);
        if (!(status & QOS_PENDING))
            return status == QOS_ACTIVE && !qos_read(QOS_REG_STATUS);
    }
    return 0;
}

static int verify_copy(void)
{
    // Sticky DONE proves at least one complete copy before the stop request.
    if (dma_at_end != (QOS_BUSY | QOS_DONE))
        return 0;
    unsigned n = 0;
    while ((qos_read(QOS_REG_STATUS) & QOS_BUSY) && ++n < P) {}
    if (qos_read(QOS_REG_STATUS) != QOS_DONE)
        return 0;
    qos_write(QOS_REG_STATUS, QOS_DONE);
    if (qos_read(QOS_REG_STATUS))
        return 0;
    for (unsigned i = 0; i < PAD; i++)
        if (src.before[i] != 0xabc00000u+i || dst.before[i] != 0xabc00000u+i ||
            src.after[i] != 0xdef00000u+i || dst.after[i] != 0xdef00000u+i)
            return 0;
    for (unsigned i = 0; i < WORDS; i++)
        if (src.data[i] != pattern(i) || dst.data[i] != pattern(i))
            return 0;
    return 1;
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
#ifdef PHASE_OFFSET
    // Measure a real register commit. V0/V1 ignore the limit.
    qos_write(QOS_REG_LEN_LIMIT, 1);
#endif
    unsigned k = released;
    if (k == N) {
        mmio_write32(SIMCTRL_BASE + SIMCTRL_MARK, 2);
        if (baseline) {
            dma_at_end = qos_read(QOS_REG_STATUS);
            qos_write(QOS_REG_CTRL, QOS_STOP);
        }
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
    unsigned ref = baseline, loop = loop_mode;
    if ((loop && !ref) || (ref && !configure()))
        return 6;
    unsigned setup = now();
    if (setup > ~0u - (N + 4) * P)
        return 3;
    epoch = (setup + 3 * P - 1) & ~(P - 1u);
    arm(release(0));
    unsigned launch = 0;
    if (ref) {
#ifdef PHASE_OFFSET
        launch = epoch - P + PHASE_OFFSET;
        qos_write(0x128u, launch);  // simulation-only scheduled START tick
        qos_write(QOS_REG_CTRL, QOS_REPEAT | QOS_START);
        if (now() >= epoch - P)
            return 7;
#else
        unsigned target = epoch - P;
        while (now() < target) {}
        launch = now();
        qos_write(QOS_REG_CTRL, QOS_REPEAT | QOS_START);
        if (qos_read(QOS_REG_STATUS) != QOS_BUSY || now() >= epoch)
            return 7;
#endif
    }
    unsigned count = 0, steps = 0;
    for (;;) {
        // MIE is clear for the test/dequeue and WFI. MTIE remains enabled.
        if (ended)
            break;
        if (!pending) {
            if (loop) {
                __asm__ volatile("csrsi mstatus, 8" ::: "memory");
                while (!pending && !ended) {
                    bg[steps & (BG_WORDS - 1)]++;
                    ++steps;
                }
                __asm__ volatile("csrci mstatus, 8" ::: "memory");
                continue;
            }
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
    if (ref && !verify_copy()) {
        printf("FAIL DMA status=%u\n", dma_at_end);
        return 8;
    }
    if (loop) {
        for (unsigned i = 0; i < BG_WORDS; i++)
            if (bg[i] != steps / BG_WORDS + (i < steps % BG_WORDS))
                return 9;
    }
    unsigned idle = 0, end = epoch + N * P;
    for (unsigned k = 0; k < count; k++) {
        for (unsigned i = 0; i < 16; i++)
            if (result[k][i] != 16 * i + 10 + k)
                return 5;
        unsigned duration = finish[k] - begin[k];
        if (duration > idle)
            idle = duration;
    }
    if (ref) {
        idle = ref;
#ifdef PHASE_OFFSET
        printf("perf: verified_bytes=65536 loop=%u steps=%u start_target=%u\n",
#else
        printf("perf: verified_bytes=65536 loop=%u steps=%u launch_sample=%u\n",
#endif
               loop, steps, launch);
    }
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
