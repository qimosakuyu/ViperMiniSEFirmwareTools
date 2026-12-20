/* Viper Mini Signature Edition (009F/009E, v1.05.00_r1 Dev2) post-mode-tail persistent replay.
 * Installed in compacted M1 cave. All 4 mode tables (M0..M3) tail-call post_mode_tail(reg, val)
 * instead of STOCK_SPI_WRITE(0x02, 0x00).
 * 1. Calls STOCK_SPI_WRITE(reg, val) first (exact stock tail write).
 * 2. If PERSIST_RAM has valid double-magic and 0 < count <= 16, replays all (bank, reg, val) entries
 *    using Viper V3 Pro v1.16.00 r4 masked RMW rules for shared-bit registers:
 *      05:44 mask 0x40 (CPI downshift bit 6)
 *      0D:48 mask 0x01 (Motion Sync bit 0)
 *      06:6B mask 0x3F (Deadzone bits 0..5)
 *      0D:4F mask 0x83 (High-DPI bits 0,1,7)
 *      00:40 mask 0x80 (Sensor sleep bit 7)
 * 3. Always restores Bank 0 before returning.
 * Offline Unicorn simulation only. No hardware/flashing claims.
 */
#include <stdint.h>

#define PERSIST_RAM_BASE ((volatile uint32_t *)0x2003F000u)
#define PERSIST_MAGIC1   0x564D5345u /* "VMSE" */
#define PERSIST_MAGIC2   0xA9B2ACBAu /* ~PERSIST_MAGIC1 */
#define PERSIST_MAX      16u

typedef uint32_t (*spi_read_fn)(uint32_t reg);
typedef void (*spi_write_fn)(uint32_t reg, uint32_t val);

#define STOCK_SPI_READ   ((spi_read_fn)0x00021415u)
#define STOCK_SPI_WRITE  ((spi_write_fn)0x0002147Du)

void post_mode_tail(uint32_t tail_reg, uint32_t tail_val) {
    STOCK_SPI_WRITE(tail_reg, tail_val);

    volatile uint32_t *ram = PERSIST_RAM_BASE;
    if (ram[0] != PERSIST_MAGIC1 || ram[1] != PERSIST_MAGIC2) {
        return;
    }
    uint32_t cnt = ram[2];
    if (cnt == 0u || cnt > PERSIST_MAX) {
        return;
    }

    for (uint32_t i = 0u; i < cnt; i++) {
        uint32_t entry = ram[3u + i];
        uint8_t bank = (uint8_t)((entry >> 16) & 0xFFu);
        uint8_t reg  = (uint8_t)((entry >> 8) & 0xFFu);
        uint8_t val  = (uint8_t)(entry & 0xFFu);

        if (bank > 0x18u || reg >= 0x7Fu) {
            continue;
        }
        if (bank != 0u) {
            STOCK_SPI_WRITE(0x7Fu, bank);
        }

        uint8_t mask = 0u;
        if (bank == 0x05u && reg == 0x44u) {
            mask = 0x40u;
        } else if (bank == 0x0Du && reg == 0x48u) {
            mask = 0x01u;
        } else if (bank == 0x06u && reg == 0x6Bu) {
            mask = 0x3Fu;
        } else if (bank == 0x0Du && reg == 0x4Fu) {
            mask = 0x83u;
        } else if (bank == 0x00u && reg == 0x40u) {
            mask = 0x80u;
        }

        if (mask != 0u) {
            uint8_t cur = (uint8_t)STOCK_SPI_READ(reg);
            uint8_t merged = (uint8_t)((cur & (uint8_t)(~mask)) | (val & mask));
            STOCK_SPI_WRITE(reg, merged);
        } else {
            STOCK_SPI_WRITE(reg, val);
        }

        if (bank != 0u) {
            STOCK_SPI_WRITE(0x7Fu, 0u);
        }
    }
}
