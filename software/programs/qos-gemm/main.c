// SPDX-License-Identifier: MIT
// Four output tiles. Strided external matrices and contiguous scratch tiles.
#include <mmio.h>
#include <qos.h>
#include <stdio.h>

enum { N = 16, T = 8, LD = 19, NT = 4 };
typedef volatile uint32_t word;
#define PAGE __attribute__((aligned(4096)))
static word a[N][LD] PAGE, b[N][LD] PAGE, c[N][LD] PAGE;
static word left[2][T][N] PAGE, right[2][N][T] PAGE, out[T][T] PAGE;
static const unsigned guard = 0xdeadbeefu;

static unsigned av(unsigned i, unsigned j) { return (i*7 + j*3 + 1) % 17; }
static unsigned bv(unsigned i, unsigned j) { return (i*5 + j*11 + 2) % 19; }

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

static int load_a(unsigned t)
{
    return start(&a[(t/2)*T][0], &left[t%2][0][0], T, N, LD, N);
}

static int load_b(unsigned t)
{
    return start(&b[0][(t%2)*T], &right[t%2][0][0], N, T, LD, T) && finish();
}

static void compute(unsigned slot)
{
    for (unsigned i = 0; i < T; i++)
        for (unsigned j = 0; j < T; j++) {
            unsigned sum = 0;
            for (unsigned k = 0; k < N; k++)
                sum += left[slot][i][k] * right[slot][k][j];
            out[i][j] = sum;
        }
}

static int run(unsigned overlap)
{
    for (unsigned i = 0; i < N; i++)
        for (unsigned j = 0; j < LD; j++)
            c[i][j] = guard;
    bench_mark_start();
    for (unsigned t = 0; t < NT; t++) {
        if ((!overlap || !t) && (!load_a(t) || !finish()))
            return 0;
        if (!load_b(t))
            return 0;
        // Only the inactive A bank may be written while this CPU tile runs.
        unsigned prefetch = overlap && t+1 < NT;
        if (prefetch && !load_a(t+1))
            return 0;
        compute(t%2);
        if (prefetch && !finish())
            return 0;
        if (!start(&out[0][0], &c[(t/2)*T][(t%2)*T], T, T, T, LD) || !finish())
            return 0;
    }
    bench_mark_stop();
    for (unsigned i = 0; i < N; i++)
        for (unsigned j = 0; j < LD; j++) {
            if (a[i][j] != (j < N ? av(i,j) : guard) ||
                b[i][j] != (j < N ? bv(i,j) : guard) ||
                (j >= N && c[i][j] != guard))
                return 0;
            if (j < N)
                printf("perf: cell %u %u %u %u\n", overlap, i, j, c[i][j]);
        }
    return 1;
}

int main(void)
{
    __asm__ volatile("csrci mstatus, 8" ::: "memory");
    for (unsigned i = 0; i < N; i++)
        for (unsigned j = 0; j < LD; j++) {
            a[i][j] = j < N ? av(i,j) : guard;
            b[i][j] = j < N ? bv(i,j) : guard;
        }
    if (!run(0) || !run(1))
        return 1;
    puts("PASS DMA transfers and guards");
    return 0;
}
