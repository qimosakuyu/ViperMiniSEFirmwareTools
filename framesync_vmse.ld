/* Linker script for Viper Mini SE (009F/009E, v1.05.00_r1) Full Frame Sync + 0B:86 + Lossless Table Exec.
 * Image total length 81,156 B (0x00010000..0x00023D04) unchanged.
 *   SLOT_MAIN : 0x00012E50..0x00013950 (2,816 B) — M0..M3 lossless compressed cave
 *   SLOT_INIT : 0x0001280C..0x00012ACC (  704 B) — Init table lossless compressed cave (blob @ 0x124E4..0x1280C)
 *   SLOT_VEC  : 0x00010100..0x00010200 (  256 B) — Post-vector-table zero gap (after IRQ47 SPIM3)
 *   SLOT_D1   : 0x0001DEF0..0x0001DF8C (  156 B) — 0x1DECE..0x1DF8C duplicate 11-write SPI block cave
 *   SLOT_D2   : 0x0001ACCC..0x0001AD5C (  144 B) — 0x1ACA2..0x1AD5C 15-pin GPIO init loop cave
 *   SLOT_D3   : 0x00010A80..0x00010AC4 (   68 B) — 0x10A70..0x10AC4 duplicate tail-call helper cave
 *   SLOT_D4   : 0x0001AF94..0x0001AFCC (   56 B) — 0x1AF6C..0x1AFCC 8-IRQ disable loop cave
 *   SLOT_D5   : 0x0001AEF4..0x0001AF1A (   38 B) — 0x1AED4..0x1AF1A 7-pin sleep sense loop cave
 *   SLOT_D6   : 0x0001AC70..0x0001AC88 (   24 B) — 0x1AC4E..0x1AC88 6-pin GPIO sense loop cave
 */
MEMORY
{
    SLOT_MAIN (rx) : ORIGIN = 0x00012E50, LENGTH = 2816
    SLOT_INIT (rx) : ORIGIN = 0x0001280C, LENGTH = 704
    SLOT_VEC  (rx) : ORIGIN = 0x00010100, LENGTH = 256
    SLOT_D1   (rx) : ORIGIN = 0x0001DEF0, LENGTH = 156
    SLOT_D2   (rx) : ORIGIN = 0x0001ACCC, LENGTH = 144
    SLOT_D3   (rx) : ORIGIN = 0x00010A80, LENGTH = 68
    SLOT_D4   (rx) : ORIGIN = 0x0001AF94, LENGTH = 56
    SLOT_D5   (rx) : ORIGIN = 0x0001AEF4, LENGTH = 38
    SLOT_D6   (rx) : ORIGIN = 0x0001AC70, LENGTH = 24
}

SECTIONS
{
    .text.main : ALIGN(4)
    {
        KEEP(*(.text.hot.entry))
        KEEP(*(.text.cmd.entry))
        KEEP(*(.text.hot))
        KEEP(*(.text.cmd))
        KEEP(*(.text.spi))
        KEEP(*(.text.pll))
        *(.rodata*)
    } > SLOT_MAIN

    .text.init : ALIGN(4)
    {
        KEEP(*(.text.aux.entry))
        KEEP(*(.text.aux))
    } > SLOT_INIT

    .text.vec : ALIGN(4)
    {
        KEEP(*(.text.vec))
    } > SLOT_VEC

    .text.d1 : ALIGN(4)
    {
        KEEP(*(.text.d1))
    } > SLOT_D1

    .text.d2 : ALIGN(4)
    {
        KEEP(*(.text.d2))
    } > SLOT_D2

    .text.d3 : ALIGN(4)
    {
        KEEP(*(.text.d3))
    } > SLOT_D3

    .text.d4 : ALIGN(4)
    {
        KEEP(*(.text.d4))
    } > SLOT_D4

    .text.d5 : ALIGN(4)
    {
        KEEP(*(.text.d5))
    } > SLOT_D5

    .text.d6 : ALIGN(4)
    {
        KEEP(*(.text.d6))
    } > SLOT_D6

    /DISCARD/ :
    {
        *(.ARM.exidx*)
        *(.ARM.attributes*)
        *(.comment*)
    }
}
