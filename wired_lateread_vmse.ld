/* Tail-Flash XIP Linker Script for Viper Mini SE (009F/009E, v1.05.00_r1)
 * Wired USB 1 kHz SOF Adaptive Late-Read Engine.
 *
 * Verified Flash Map (nRF52840):
 *   0x00010000..0x00023D04 (81,156 B) : Stock + FrameSync Dev2 XIP image (untouched)
 *   0x00024000..0x0007EFFF (364 KB)   : Verified blank Flash safe zone (91 x 4 KB pages)
 *   0x0007F000..0x0007FFFF            : Razer NVM / settings (FORBIDDEN)
 *   0x000FF000..0x000FFFFF            : Bootloader settings (FORBIDDEN)
 */
MEMORY
{
    TAIL_FLASH (rx) : ORIGIN = 0x00024000, LENGTH = 8192
}

SECTIONS
{
    .text.wl_tail : ALIGN(4)
    {
        KEEP(*(.text.wl.entry))
        KEEP(*(.text.wlcmd.entry))
        KEEP(*(.text.wl))
        KEEP(*(.text.wlcmd))
        *(.text*)
        *(.rodata*)
    } > TAIL_FLASH

    /DISCARD/ :
    {
        *(.ARM.exidx*)
        *(.ARM.attributes*)
        *(.comment*)
    }
}
