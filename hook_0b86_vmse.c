/* Viper Mini Signature Edition (009F/009E, v1.05.00_r1 Dev2) 0B:86 persistent SPI livehook.
 * Installed in compacted M0 cave via 4-byte BL patch at 0x0001F14E (replacing bl 0x0001F484).
 * Protocol matches Viper V3 Pro v1.16.00 r4 / RazerConfig v1.0.6:
 *   op=1 (WRITE): write bank/reg/val via stock SPI + upsert into PERSIST_RAM (0x2003F000, 16 slots)
 *   op=2 (READ):  read bank/reg via stock SPI (no persistence)
 *   op=3 (CLEAR): clear PERSIST_RAM count=0 (0 SPI TX)
 *   op=4 (QUERY): return current persisted entry count in pkt[11] (0 SPI TX)
 * Offline Unicorn simulation only. No hardware/flashing claims.
 */
#include <stdint.h>

#define PKT_BUF          ((volatile uint8_t *)0x20000430u)
#define SPI_BUSY_FLAG    ((volatile uint8_t *)0x200001FFu)
#define PERSIST_RAM_BASE ((volatile uint32_t *)0x2003F000u)
#define PERSIST_MAGIC1   0x564D5345u /* "VMSE" */
#define PERSIST_MAGIC2   0xA9B2ACBAu /* ~PERSIST_MAGIC1 */
#define PERSIST_MAX      16u

typedef void (*void_fn)(void);
typedef uint32_t (*spi_read_fn)(uint32_t reg);
typedef void (*spi_write_fn)(uint32_t reg, uint32_t val);

#define STOCK_0B_HANDLER ((void_fn)0x0001F485u)
#define STOCK_SPI_READ   ((spi_read_fn)0x00021415u)
#define STOCK_SPI_WRITE  ((spi_write_fn)0x0002147Du)

static uint32_t persist_valid(volatile uint32_t *ram) {
    return (ram[0] == PERSIST_MAGIC1 && ram[1] == PERSIST_MAGIC2 && ram[2] <= PERSIST_MAX);
}

void overlay(void) {
    volatile uint8_t *pkt = PKT_BUF;
    if (pkt[6] != 0x0Bu || pkt[7] != 0x86u) {
        STOCK_0B_HANDLER();
        return;
    }

    uint8_t data_size = pkt[5];
    uint8_t op   = pkt[8];
    uint8_t bank = pkt[9];
    uint8_t reg  = pkt[10];
    uint8_t val  = pkt[11];

    if (data_size != 4u || op < 1u || op > 4u) {
        pkt[0] = 5u;
        return;
    }

    volatile uint32_t *ram = PERSIST_RAM_BASE;

    if (op == 3u) {
        ram[0] = PERSIST_MAGIC1;
        ram[1] = PERSIST_MAGIC2;
        ram[2] = 0u;
        pkt[8] = 0xAAu;
        pkt[9] = 0u;
        pkt[10] = 0u;
        pkt[11] = 0u;
        return;
    }

    if (op == 4u) {
        uint32_t cnt = persist_valid(ram) ? ram[2] : 0u;
        pkt[8] = 0xAAu;
        pkt[9] = 0u;
        pkt[10] = 0u;
        pkt[11] = (uint8_t)cnt;
        return;
    }

    if (bank > 0x18u || reg >= 0x7Fu) {
        pkt[0] = 5u;
        return;
    }

    if (*SPI_BUSY_FLAG != 0u) {
        pkt[0] = 3u;
        pkt[8] = 0xBBu;
        return;
    }

    if (op == 1u) {
        uint32_t key = ((uint32_t)bank << 16) | ((uint32_t)reg << 8);
        uint32_t cnt = persist_valid(ram) ? ram[2] : 0u;
        uint32_t slot = cnt;
        for (uint32_t i = 0u; i < cnt; i++) {
            if ((ram[3u + i] & 0xFFFF00u) == key) {
                slot = i;
                break;
            }
        }
        if (slot >= PERSIST_MAX) {
            pkt[0] = 3u;
            pkt[8] = 0xEEu;
            return;
        }
        if (bank != 0u) {
            STOCK_SPI_WRITE(0x7Fu, bank);
        }
        STOCK_SPI_WRITE(reg, val);
        uint8_t got = (uint8_t)STOCK_SPI_READ(reg);
        if (bank != 0u) {
            STOCK_SPI_WRITE(0x7Fu, 0u);
        }
        ram[0] = PERSIST_MAGIC1;
        ram[1] = PERSIST_MAGIC2;
        ram[3u + slot] = key | (uint32_t)val;
        if (slot == cnt) {
            ram[2] = cnt + 1u;
        }
        pkt[8] = 0xAAu;
        pkt[9] = bank;
        pkt[10] = reg;
        pkt[11] = got;
        return;
    }

    /* op == 2 (READ) */
    if (bank != 0u) {
        STOCK_SPI_WRITE(0x7Fu, bank);
    }
    uint8_t got = (uint8_t)STOCK_SPI_READ(reg);
    if (bank != 0u) {
        STOCK_SPI_WRITE(0x7Fu, 0u);
    }
    pkt[8] = 0xAAu;
    pkt[9] = bank;
    pkt[10] = reg;
    pkt[11] = got;
}
