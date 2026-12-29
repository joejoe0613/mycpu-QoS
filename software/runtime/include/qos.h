// SPDX-License-Identifier: MIT
#ifndef MYCPU_QOS_H
#define MYCPU_QOS_H

#include <stdint.h>

/* Physical base and byte offsets. Use aligned 32-bit accesses. */
#define QOS_BASE 0x10002000u
#define QOS_REG_CTRL 0x000u
#define QOS_REG_STATUS 0x004u
#define QOS_REG_SRC 0x008u
#define QOS_REG_DST 0x00cu
#define QOS_REG_ROWS 0x010u
#define QOS_REG_COLS 0x014u
#define QOS_REG_SRC_STRIDE 0x018u
#define QOS_REG_DST_STRIDE 0x01cu
#define QOS_REG_GAP 0x020u
#define QOS_REG_QOS_CTRL 0x100u
#define QOS_REG_QOS_STATUS 0x104u
#define QOS_REG_WIN_PERIOD 0x108u
#define QOS_REG_WIN_START 0x10cu
#define QOS_REG_WIN_LEN 0x110u
#define QOS_REG_LAT_MAX 0x114u
#define QOS_REG_GUARD 0x118u
#define QOS_REG_BUDGET_R 0x11cu
#define QOS_REG_BUDGET_W 0x120u
#define QOS_REG_LEN_LIMIT 0x124u

/* CTRL and STATUS. Write the desired REPEAT/IRQ levels with START. */
#define QOS_START 0x1u
#define QOS_STOP 0x2u
#define QOS_REPEAT 0x4u
#define QOS_IRQ_ENABLE 0x8u
#define QOS_BUSY 0x1u
#define QOS_DONE 0x2u
#define QOS_ERR 0x4u

/* QOS_CTRL and QOS_STATUS. Apply snapshots the current enable bits. */
#define QOS_WIN_ENABLE 0x1u
#define QOS_APPLY 0x2u
#define QOS_READ_ENABLE 0x4u
#define QOS_WRITE_ENABLE 0x8u
#define QOS_ACTIVE 0x1u
#define QOS_CFG_ERR 0x2u
#define QOS_PENDING 0x4u

static inline uint32_t qos_read(uint32_t offset)
{
    return *(volatile uint32_t *)(uintptr_t)(QOS_BASE + offset);
}

static inline void qos_write(uint32_t offset, uint32_t value)
{
    *(volatile uint32_t *)(uintptr_t)(QOS_BASE + offset) = value;
}

#endif
