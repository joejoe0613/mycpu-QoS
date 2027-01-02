// SPDX-License-Identifier: MIT
// Directed V0/V1 DMA test. Keep machine interrupts masked and sample mip.
#include <mmio.h>
#include <qos.h>
#include <stdio.h>

enum { WORDS = 1120, SRC = 1020, DST = 1022, SS = 27, DS = 29 };
static volatile uint32_t src[WORDS] __attribute__((aligned(4096)));
static volatile uint32_t dst[WORDS] __attribute__((aligned(4096)));
static const uint32_t guard = 0xdeadbeefu;

#define CHECK(expr) do { if (!(expr)) { \
    printf("FAIL line=%d status=%x\n", __LINE__, (unsigned) qos_read(QOS_REG_STATUS)); \
    return 1; \
} } while (0)

static unsigned meip(void)
{
    uint32_t mip;
    __asm__ volatile("csrr %0, mip" : "=r"(mip) : : "memory");
    return (mip >> 11) & 1u;
}

static uint32_t pattern(unsigned i, unsigned tag)
{
    return 0xa5000000u ^ (tag << 16) ^ i;
}

static void prepare(unsigned tag)
{
    for (unsigned i = 0; i < WORDS; ++i) {
        src[i] = pattern(i, tag);
        dst[i] = guard;
    }
}

// Check every word, including row padding and both ends of each buffer.
static int verify(unsigned rows, unsigned cols, unsigned tag)
{
    for (unsigned i = 0; i < WORDS; ++i) {
        uint32_t expected = guard;
        if (i >= DST) {
            unsigned r = (i - DST) / DS, c = (i - DST) % DS;
            if (r < rows && c < cols)
                expected = pattern(SRC + r * SS + c, tag);
        }
        if (src[i] != pattern(i, tag) || dst[i] != expected) {
            printf("FAIL tag=%u index=%u src=%x dst=%x expected=%x\n",
                   tag, i, (unsigned) src[i], (unsigned) dst[i], (unsigned) expected);
            return 0;
        }
    }
    return 1;
}

static void program(unsigned rows, unsigned cols, uintptr_t target, unsigned gap)
{
    qos_write(QOS_REG_SRC, (uintptr_t) &src[SRC]);
    qos_write(QOS_REG_DST, target);
    qos_write(QOS_REG_ROWS, rows);
    qos_write(QOS_REG_COLS, cols);
    qos_write(QOS_REG_SRC_STRIDE, SS * sizeof(uint32_t));
    qos_write(QOS_REG_DST_STRIDE, DS * sizeof(uint32_t));
    qos_write(QOS_REG_GAP, gap);
}

// Bound software polling even if an expected event never arrives.
static int wait_status(unsigned expected)
{
    for (unsigned i = 0; i < 20000; ++i) {
        unsigned s = qos_read(QOS_REG_STATUS);
        if (s == expected)
            return 1;
        if ((s & QOS_ERR) && !(expected & QOS_ERR))
            break;
    }
    return 0;
}

static int clear(unsigned bits)
{
    qos_write(QOS_REG_STATUS, bits);
    return qos_read(QOS_REG_STATUS) == 0 && !meip();
}

int main(void)
{
    const uintptr_t target = (uintptr_t) &dst[DST];
    CHECK((target & 4095u) == 4088 && ((uintptr_t) &src[SRC] & 4095u) == 4080);
    CHECK(clear(QOS_DONE | QOS_ERR));

    // Volatile accesses force actual byte, halfword and word transactions.
    static volatile union {
        uint32_t w;
        uint16_t h[2];
        uint8_t b[4];
    } lanes;
    lanes.w = 0x44332211u;
    for (unsigned i = 0; i < 4; ++i)
        CHECK(lanes.b[i] == (i+1)*0x11u);
    lanes.b[1] = 0xa5;
    lanes.b[3] = 0x80;
    CHECK(lanes.h[0] == 0xa511 && lanes.h[1] == 0x8033);
    lanes.h[0] = 0xface;
    lanes.h[1] = 0x7654;
    CHECK(lanes.w == 0x7654faceu && lanes.b[2] == 0x54);
    puts("PASS mixed widths");

    // One invalid field at a time. Check both late-row range failures
    // and cross-row overlap before any address reaches RAM.
    const uintptr_t source = (uintptr_t) &src[SRC];
    const struct {
        const char *name;
        unsigned offset, value;
    } bad[] = {
        {"zero-rows", QOS_REG_ROWS, 0},
        {"zero-cols", QOS_REG_COLS, 0},
        {"src-align", QOS_REG_SRC, source + 1},
        {"dst-align", QOS_REG_DST, target + 2},
        {"src-stride", QOS_REG_SRC_STRIDE, 17},
        {"dst-stride", QOS_REG_DST_STRIDE, 18},
        {"src-low", QOS_REG_SRC, 0x7ffffffc},
        {"dst-low", QOS_REG_DST, 0x7ffffffc},
        {"src-high", QOS_REG_SRC, 0x803ffff0},
        {"dst-high", QOS_REG_DST, 0x803ffff0},
        {"src-wrap", QOS_REG_SRC_STRIDE, 0xfffffffc},
        {"dst-wrap", QOS_REG_DST_STRIDE, 0xfffffffc},
        {"overlap", QOS_REG_DST, source + 4},
        {"cross-row", QOS_REG_DST, source + SS * 4},
    };
    prepare(0);
    for (unsigned k = 0; k < sizeof bad / sizeof bad[0]; ++k) {
        program(2, 4, target, 0);
        qos_write(bad[k].offset, bad[k].value);
        qos_write(QOS_REG_CTRL, QOS_START | QOS_IRQ_ENABLE);
        CHECK(wait_status(QOS_ERR) && !meip());
        CHECK(verify(0, 0, 0));
        CHECK(clear(QOS_ERR));
        printf("PASS reject %s\n", bad[k].name);
    }

    // Recovery, sticky completion and selective W1C with IRQ enabled.
    prepare(3);
    program(1, 1, target, 0);
    qos_write(QOS_REG_CTRL, QOS_START | QOS_IRQ_ENABLE);
    CHECK(wait_status(QOS_DONE) && meip());
    qos_write(QOS_REG_STATUS, QOS_ERR);
    CHECK(qos_read(QOS_REG_STATUS) == QOS_DONE && meip());
    CHECK(clear(QOS_DONE));
    CHECK(verify(1, 1, 3));
    puts("PASS restart irq w1c");

    // Only measure START through polling, with IRQ disabled. MARK includes
    // software overhead and does not represent pure AXI transfer latency.
    prepare(4);
    program(3, 21, target, 3);
    qos_write(QOS_REG_WIN_PERIOD, 256);
    qos_write(QOS_REG_WIN_LEN, 128);
    qos_write(QOS_REG_QOS_CTRL, QOS_WIN_ENABLE | QOS_APPLY);
    for (unsigned i = 0; i < 256 && qos_read(QOS_REG_QOS_STATUS) == QOS_PENDING; i++) {}
    CHECK(qos_read(QOS_REG_QOS_STATUS) == QOS_ACTIVE);
    bench_mark_start();
    qos_write(QOS_REG_CTRL, QOS_START);
    int ok = wait_status(QOS_DONE);
    bench_mark_stop();
    CHECK(ok && !meip());
    CHECK(verify(3, 21, 4));
    CHECK(clear(QOS_DONE));
    puts("PASS strided 63 words");

    // Confirm two completions with repeat active, then drain after STOP.
    prepare(5);
    program(1, 16, target, 32);
    qos_write(QOS_REG_CTRL, QOS_START | QOS_REPEAT);
    CHECK(wait_status(QOS_BUSY | QOS_DONE));
    qos_write(QOS_REG_STATUS, QOS_DONE);
    CHECK(wait_status(QOS_BUSY));
    CHECK(wait_status(QOS_BUSY | QOS_DONE));
    // Retriggering a busy engine adds ERR without losing DONE or BUSY.
    qos_write(QOS_REG_CTRL, QOS_START | QOS_REPEAT);
    CHECK(wait_status(QOS_BUSY | QOS_DONE | QOS_ERR));
    qos_write(QOS_REG_STATUS, QOS_ERR);
    CHECK(wait_status(QOS_BUSY | QOS_DONE));
    qos_write(QOS_REG_CTRL, QOS_STOP);
    CHECK(wait_status(QOS_DONE));
    CHECK(clear(QOS_DONE));
    CHECK(verify(1, 16, 5));
    puts("PASS repeat busy-start stop");
    puts("check: PASS");
    return 0;
}
