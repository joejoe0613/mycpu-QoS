// SPDX-License-Identifier: MIT
// Independent scalar reference. Generate all of A, then all of B.
#include <inttypes.h>
#include <stdio.h>

enum { N = 64 };
static uint32_t a[N][N], b[N][N];

int main(void)
{
    uint32_t x = 1, checksum = 0;
    for (unsigned m = 0; m < 2; m++) {
        uint32_t (*matrix)[N] = m ? b : a;
        for (unsigned i = 0; i < N; i++)
            for (unsigned j = 0; j < N; j++) {
                x = x * 1664525u + 1013904223u;
                matrix[i][j] = x;
            }
    }
    for (unsigned i = 0; i < N; i++)
        for (unsigned j = 0; j < N; j++) {
            uint32_t sum = 0;
            for (unsigned k = 0; k < N; k++)
                sum += a[i][k] * b[k][j];
            checksum += sum;
        }
    printf("checksum=%" PRIu32 "\n", checksum);
    return 0;
}
