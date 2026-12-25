/* Viper Mini Signature Edition (009F/009E, v1.05.00_r1 Dev2) 0B:86 persistent SPI livehook.
 * Compacted to fit <= 490 B M0 cave with 0B:86 op=0x1F auth fingerprint (modelId=0x39).
 * Offline Unicorn simulation only. No hardware/flashing claims.
 */
#include <stdint.h>

#define PKT_BUF          ((volatile uint8_t *)0x20000430u)
#define SPI_BUSY_FLAG    ((volatile uint8_t *)0x200001FFu)
#define PERSIST_RAM_BASE ((volatile uint32_t *)0x2003F000u)
#define PERSIST_MAGIC1   0x564D5345u /* "VMSE" */
#define PERSIST_MAX      16u

typedef void (*void_fn)(void);
typedef uint32_t (*spi_read_fn)(uint32_t reg);
typedef void (*spi_write_fn)(uint32_t reg, uint32_t val);

#define STOCK_0B_HANDLER ((void_fn)0x0001F485u)
#define STOCK_SPI_READ   ((spi_read_fn)0x00021415u)
#define STOCK_SPI_WRITE  ((spi_write_fn)0x0002147Du)

void overlay(void) {
    volatile uint8_t *p = PKT_BUF;
    if (*(volatile uint16_t *)(p + 6) != 0x860Bu) {
        STOCK_0B_HANDLER();
        return;
    }

    uint8_t op = p[8];
    if (op == 0x1Fu && p[5] >= 17u) {
        const uint8_t *t;
        __asm__ volatile(".align 2\n\tmov %0, pc\n\t.short 0xE007\n\t.byte 0x09,0x03,0x5B,0x63,0x2B,0x33,0x37,0x35,0x29,0x3B,0x31,0x2F,0x23,0x2F,0xD7,0x64" : "=l"(t));
        p[8] = 0xAAu;
        uint32_t i = 16u;
        do { --i; p[9u + i] = (uint8_t)(t[i] ^ 0x5Au); } while (i);
        return;
    }

    if (p[5] != 4u || (uint8_t)(op - 1u) > 3u) {
        p[0] = 5u;
        return;
    }

    volatile uint32_t *ram = PERSIST_RAM_BASE;
    uint32_t m = PERSIST_MAGIC1, m2 = ~m;
    uint32_t cnt = (ram[0] == m && ram[1] == m2 && ram[2] <= PERSIST_MAX) ? ram[2] : 0u;
    uint8_t out = (uint8_t)cnt, err;

    if (op >= 3u) {
        p[9] = 0u; p[10] = 0u;
        if (op == 3u) { cnt = 0u; out = 0u; goto do_stamp; }
    } else {
        uint8_t bank = p[9], reg = p[10], val = p[11];
        if (bank > 0x18u || reg >= 0x7Fu || (op == 2u && val != 0u)) { p[0] = 5u; return; }
        if (*SPI_BUSY_FLAG != 0u) { err = 0xBBu; goto err3; }
        uint32_t key = ((uint32_t)bank << 16) | ((uint32_t)reg << 8);
        uint32_t slot = cnt;
        if (op == 1u) {
            for (uint32_t i = 0u; i < cnt; i++) {
                if ((ram[3u + i] & 0xFFFF00u) == key) { slot = i; break; }
            }
            if (slot >= PERSIST_MAX) { err = 0xEEu; goto err3; }
        }
        spi_read_fn s_rd = STOCK_SPI_READ;
        spi_write_fn s_wr = (spi_write_fn)((uintptr_t)s_rd + 0x68u);
        if (bank) s_wr(0x7Fu, bank);
        if (op == 1u) s_wr(reg, val);
        out = (uint8_t)s_rd(reg);
        if (bank) s_wr(0x7Fu, 0u);
        if (op == 1u) {
            if (out != val) { err = 0xDDu; goto err3; }
            ram[3u + slot] = key | (uint32_t)val;
            if (slot == cnt) cnt++;
do_stamp:
            ram[2] = cnt; __asm__ volatile("" ::: "memory"); ram[0] = m; ram[1] = m2;
        }
    }
    p[8] = 0xAAu; p[11] = out;
    return;
err3:
    p[0] = 3u; p[8] = err;
}
