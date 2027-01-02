// SPDX-License-Identifier: MIT
#include <mmio.h>
#include <qos.h>
#include <stdio.h>

enum { N = 64, T = 16, NT = N / T, GUARD = 16 };
typedef volatile uint32_t word;
typedef struct {
    word before[GUARD], data[N][N], after[GUARD];
} matrix;
typedef struct {
    word before[GUARD], data[T][T], after[GUARD];
} tile;
static matrix a __attribute__((aligned(64)));
static matrix b __attribute__((aligned(64)));
static matrix c __attribute__((aligned(64)));
static tile left[2] __attribute__((aligned(64)));
static tile right[2] __attribute__((aligned(64)));
static tile out __attribute__((aligned(64)));
static const uint32_t guard = 0xdeadbeefu;

static int guards(word *before, word *after, int init)
{
    for (unsigned i = 0; i < GUARD; i++) {
        if (init)
            before[i] = after[i] = guard;
        if (before[i] != guard || after[i] != guard)
            return 0;
    }
    return 1;
}

static int check_memory(int init)
{
    matrix *inputs[] = {&a, &b};
    tile *tiles[] = {&left[0], &left[1], &right[0], &right[1], &out};
    uint32_t x = 1;
    for (unsigned m = 0; m < 2; m++) {
        matrix *p = inputs[m];
        if (!guards(p->before, p->after, init))
            return 0;
        for (unsigned i = 0; i < N; i++)
            for (unsigned j = 0; j < N; j++) {
                x = x * 1664525u + 1013904223u;
                if (init)
                    p->data[i][j] = x;
                if (p->data[i][j] != x)
                    return 0;
            }
    }
    for (unsigned i = 0; i < sizeof tiles / sizeof tiles[0]; i++)
        if (!guards(tiles[i]->before, tiles[i]->after, init))
            return 0;
    return guards(c.before, c.after, init);
}

static int start(word *src, word *dst, unsigned rows, unsigned cols,
                 unsigned src_step, unsigned dst_step)
{
    if (qos_read(QOS_REG_STATUS))
        return 0;
    qos_write(QOS_REG_SRC, (uintptr_t) src);
    qos_write(QOS_REG_DST, (uintptr_t) dst);
    qos_write(QOS_REG_ROWS, rows);
    qos_write(QOS_REG_COLS, cols);
    qos_write(QOS_REG_SRC_STRIDE, src_step * 4);
    qos_write(QOS_REG_DST_STRIDE, dst_step * 4);
    qos_write(QOS_REG_GAP, 0);
    qos_write(QOS_REG_CTRL, QOS_START);
    return 1;
}

static int finish(void)
{
    for (unsigned n = 0; n < 20000; n++) {
        unsigned s = qos_read(QOS_REG_STATUS);
        if (s & QOS_ERR)
            return 0;
        if (s == QOS_DONE) {
            qos_write(QOS_REG_STATUS, QOS_DONE);
            return !qos_read(QOS_REG_STATUS);
        }
    }
    return 0;
}

static int load_a(unsigned i, unsigned k)
{
    return start(&a.data[i][k*T], &left[k%2].data[0][0], T, T, N, T);
}

static int load_b(unsigned j, unsigned k)
{
    return start(&b.data[k*T][j], &right[k%2].data[0][0], T, T, N, T);
}

static void compute(unsigned k, unsigned first)
{
    for (unsigned i = first; i < first + T/2; i++)
        for (unsigned j = 0; j < T; j++) {
            uint32_t sum = k ? out.data[i][j] : 0;
            for (unsigned t = 0; t < T; t++)
                sum += left[k%2].data[i][t] * right[k%2].data[t][j];
            out.data[i][j] = sum;
        }
}

static int run(unsigned overlap, uint32_t *result)
{
    for (unsigned i = 0; i < N; i++)
        for (unsigned j = 0; j < N; j++)
            c.data[i][j] = guard;
    bench_mark_start();
    for (unsigned i = 0; i < N; i += T)
        for (unsigned j = 0; j < N; j += T) {
            for (unsigned k = 0; k < NT; k++) {
                if (!overlap || k == 0) {
                    if (!load_a(i, k) || !finish() || !load_b(j, k) || !finish())
                        return 0;
                }
                // One DMA engine. Overlap the next A and B loads with
                // separate halves of the current tile, waiting for each DONE.
                unsigned next = overlap && k + 1 < NT;
                if (next && !load_a(i, k+1))
                    return 0;
                compute(k, 0);
                if (next && (!finish() || !load_b(j, k+1)))
                    return 0;
                compute(k, T/2);
                if (next && !finish())
                    return 0;
            }
            if (!start(&out.data[0][0], &c.data[i][j], T, T, T, N) || !finish())
                return 0;
        }
    bench_mark_stop();
    if (!check_memory(0))
        return 0;
    uint32_t checksum = 0;
    for (unsigned i = 0; i < N; i++)
        for (unsigned j = 0; j < N; j++) {
            uint32_t v = c.data[i][j];
            checksum += v;
            printf("perf: cell %u %u %u %u\n", overlap, i, j, (unsigned) v);
        }
    printf("perf: gemm mode=%u checksum=%u\n", overlap, (unsigned) checksum);
    *result = checksum;
    return checksum == 1758527488u;
}

int main(void)
{
    __asm__ volatile("csrci mstatus, 8" ::: "memory");
    uint32_t serial, prefetch;
    if (!check_memory(1) || !run(0, &serial) || !run(1, &prefetch) || serial != prefetch)
        return 1;
    printf("checksum=%u\n", (unsigned) prefetch);
    return 0;
}
