"""Offline lossless Frame Sync + 0B:86 builder for Razer Viper Mini SE (009F/009E, v1.05.00_r1).

Compiles framesync_vmse.c with ARM GCC 14.2.1 (-Wall -Wextra -Werror), performs 100% lossless
compression of the PAW3950 Init table + M0..M3 mode tables + 5 verified duplicate/loop blocks,
installs the full hardware Frame Sync engine (GPIOTE P0.11 + PPI CH8 + TIMER4 CC1/CC2) and
unified 0B:86 persistent livehook, and preserves exact Dev2 image length (81,156 B).

Strictly offline: never runs any vendor updater and never touches hardware.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from sfx_utils import (
    ZIP_LEN_OFFSET,
    ZIP_START_OFFSET,
    decode_ihex,
    parse_dotnet_resources,
    resolve_out_dir,
    resolve_stock_exe,
)

BASE = 0x00010000
SIZE = 0x13D04
SP_INIT = 0x20004C88

STOCK_SPI_READ = 0x00021414
STOCK_SPI_WRITE = 0x0002147C
STOCK_DELAY_MS = 0x0001B518
STOCK_0B_HANDLER = 0x0001F484
STOCK_MOTION_BURST_POLL = 0x000212F8
MODE_SUB_FN = 0x00020A9A

HOOK_0B_CALL_SITE = 0x0001F14E
HOOK_BURST_CALL_SITE = 0x0001D2C2

INIT_START = 0x000124D0
INIT_END = 0x00012ACC
TBL_BLOB_VA = 0x000124E4

MODE_TABLES = [
    (0x00012E30, 0x000130EA, 0x000130DA, 0x000130E6),  # M0
    (0x000130EA, 0x000133A4, 0x00013394, 0x000133A0),  # M1
    (0x000133A4, 0x00013678, 0x00013668, 0x00013674),  # M2
    (0x00013678, 0x00013950, 0x00013940, 0x0001394C),  # M3
]

MODE_STUB_VAS = [0x00012E30, 0x00012E38, 0x00012E40, 0x00012E48]

# All 7 external BL sites calling M0..M3 (Ghidra & binary verified)
MODE_CALLERS = [
    (0x0001398C, 1, 0x000130EA),
    (0x00013998, 0, 0x00012E30),
    (0x000139A6, 2, 0x000133A4),
    (0x00013A06, 1, 0x000130EA),
    (0x00013A10, 0, 0x00012E30),
    (0x00013A36, 3, 0x00013678),
    (0x00013A44, 2, 0x000133A4),
]

ELF_SLOTS = {
    ".text.main": (0x00012E50, 2816),
    ".text.init": (0x0001280C, 704),
    ".text.vec":  (0x00010100, 256),
    ".text.d1":   (0x0001DEF0, 156),
    ".text.d2":   (0x0001ACCC, 144),
    ".text.d3":   (0x00010A80, 68),
    ".text.d4":   (0x0001AF94, 56),
    ".text.d5":   (0x0001AEF4, 38),
    ".text.d6":   (0x0001AC70, 24),
}

OFFICIAL_FILENAME = "ViperMiniSignatureEdition_009F009E_FirmwareUpdater_v1.05.00_r1.exe"
UPGRADE_GATE_VER = "1.99.00"
ROLLBACK_GATE_VER = "9.99.99"
STOCK_VER = "1.05.00"
INTERNAL_VER_VA = 0x0002300E       # copied to RAM 0x200316A6 on boot; read by 00:81 & 00:87
INTERNAL_VER_STOCK = bytes([1, 5, 0])
INTERNAL_VER_PATCHED = bytes([1, 99, 0])  # v1.99.00 matches UPGRADE_GATE_VER
TXPOWER_PATCH_VAS = (0x00017CFC, 0x00021BF4)  # movs r1, #4 (04 21) -> #8 (08 21) for +8 dBm RADIO->TXPOWER


def encode_bl(src: int, dst: int) -> bytes:
    off = dst - (src + 4)
    assert -(1 << 24) <= off < (1 << 24) and (off & 1) == 0
    s = (off >> 24) & 1
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (1 ^ i1) ^ s
    j2 = (1 ^ i2) ^ s
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    return struct.pack("<HH", 0xF000 | (s << 10) | imm10, 0xD000 | (j1 << 13) | (j2 << 11) | imm11)


def encode_bw(src: int, dst: int) -> bytes:
    off = dst - (src + 4)
    assert -(1 << 24) <= off < (1 << 24) and (off & 1) == 0
    s = (off >> 24) & 1
    i1 = (off >> 23) & 1
    i2 = (off >> 22) & 1
    j1 = (1 ^ i1) ^ s
    j2 = (1 ^ i2) ^ s
    imm10 = (off >> 12) & 0x3FF
    imm11 = (off >> 1) & 0x7FF
    return struct.pack("<HH", 0xF000 | (s << 10) | imm10, 0x9000 | (j1 << 13) | (j2 << 11) | imm11)


def encode_b16(src: int, dst: int) -> bytes:
    off = (dst - (src + 4)) // 2
    assert -1024 <= off <= 1023, f"b16 out of range: {src:#x} -> {dst:#x}"
    return struct.pack("<H", 0xE000 | (off & 0x7FF))


def encode_beq16(src: int, dst: int) -> bytes:
    off = (dst - (src + 4)) // 2
    assert -128 <= off <= 127, f"beq16 out of range: {src:#x} -> {dst:#x}"
    return struct.pack("<H", 0xD000 | (off & 0xFF))


def encode_cbz(src: int, rn: int, dst: int) -> bytes:
    off = dst - (src + 4)
    assert 0 <= off <= 126 and (off & 1) == 0, f"cbz out of range: {src:#x} -> {dst:#x}"
    i = (off >> 6) & 1
    imm5 = (off >> 1) & 0x1F
    return struct.pack("<H", 0xB100 | (i << 9) | (imm5 << 3) | (rn & 7))


def encode_adr16(src: int, rd: int, dst: int) -> bytes:
    pc = (src + 4) & ~3
    diff = dst - pc
    assert 0 <= diff <= 1020 and (diff & 3) == 0, f"adr16 out of range: {src:#x} -> {dst:#x}"
    return struct.pack("<H", 0xA000 | ((rd & 7) << 8) | (diff >> 2))


def encode_adrw_sub(src: int, rd: int, dst: int) -> bytes:
    """Thumb-2 ADR.W Rd, label (SUBW Rd, PC, #imm12) for negative PC-relative offsets."""
    pc = (src + 4) & ~3
    imm = pc - dst
    assert 0 <= imm <= 4095, f"adrw_sub out of range: {src:#x} -> {dst:#x} (imm={imm})"
    i = (imm >> 11) & 1
    imm3 = (imm >> 8) & 7
    imm8 = imm & 0xFF
    hw1 = 0xF2AF | (i << 10)
    hw2 = (imm3 << 12) | ((rd & 0xF) << 8) | imm8
    return struct.pack("<HH", hw1, hw2)


def encode_movw(rd: int, imm16: int) -> bytes:
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 7
    imm8 = imm16 & 0xFF
    hw1 = 0xF240 | (i << 10) | imm4
    hw2 = (imm3 << 12) | ((rd & 0xF) << 8) | imm8
    return struct.pack("<HH", hw1, hw2)


def encode_movt(rd: int, imm16: int) -> bytes:
    imm4 = (imm16 >> 12) & 0xF
    i = (imm16 >> 11) & 1
    imm3 = (imm16 >> 8) & 7
    imm8 = imm16 & 0xFF
    hw1 = 0xF2C0 | (i << 10) | imm4
    hw2 = (imm3 << 12) | ((rd & 0xF) << 8) | imm8
    return struct.pack("<HH", hw1, hw2)


def load_stock_dev2(official_exe: Path) -> bytes:
    raw = official_exe.read_bytes()
    zlen, = struct.unpack_from("<Q", raw, ZIP_LEN_OFFSET)
    zf = zipfile.ZipFile(io.BytesIO(raw[ZIP_START_OFFSET : ZIP_START_OFFSET + zlen]), "r")
    ents = parse_dotnet_resources(zf.read("DeviceUpdater.resources"))
    dev2 = decode_ihex(ents, "Dev2FWLine")
    assert len(dev2) == SIZE, f"Unexpected Dev2 size: {len(dev2):#x}"
    return dev2


def _trace_stock_init(stock_img: bytes) -> list[tuple[str, int, int]]:
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x00000000, 0x40000)
    uc.mem_map(0x20000000, 0x40000)
    uc.mem_write(BASE, stock_img)
    uc.reg_write(UC_ARM_REG_SP, SP_INIT)
    stop = 0x2000FF00
    uc.reg_write(UC_ARM_REG_LR, stop | 1)
    ops: list[tuple[str, int, int]] = []

    def hk(u, addr, _sz, _):
        if addr == stop:
            u.emu_stop()
            return
        if addr == STOCK_SPI_WRITE:
            ops.append(("W", u.reg_read(UC_ARM_REG_R0) & 0xFF, u.reg_read(UC_ARM_REG_R1) & 0xFF))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == STOCK_DELAY_MS:
            ops.append(("D", u.reg_read(UC_ARM_REG_R0) & 0xFF, 0))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return

    uc.hook_add(UC_HOOK_CODE, hk)
    uc.emu_start(INIT_START | 1, stop, count=50000)
    assert ops[-1] == ("D", 1, 0), f"Unexpected Init tail: {ops[-1]}"
    return ops[:-1]


def _trace_stock_mode(stock_img: bytes, mode_idx: int) -> list[tuple[int, int]]:
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x00000000, 0x40000)
    uc.mem_map(0x20000000, 0x40000)
    uc.mem_write(BASE, stock_img)
    uc.reg_write(UC_ARM_REG_SP, SP_INIT)
    stop = 0x2000FF00
    uc.reg_write(UC_ARM_REG_LR, stop | 1)
    log: list[tuple[int, int]] = []

    def hk(u, addr, _sz, _):
        if addr == stop or addr == MODE_SUB_FN:
            u.emu_stop()
            return
        if addr == STOCK_SPI_WRITE:
            log.append((u.reg_read(UC_ARM_REG_R0) & 0xFF, u.reg_read(UC_ARM_REG_R1) & 0xFF))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == STOCK_SPI_READ:
            u.reg_write(UC_ARM_REG_R0, 0)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return

    uc.hook_add(UC_HOOK_CODE, hk)
    uc.emu_start(MODE_TABLES[mode_idx][0] | 1, stop, count=50000)
    return log


def build_lossless_blob(stock_img: bytes) -> tuple[bytes, dict[str, int]]:
    def encode_tokens(ops: list[tuple[str, int, int]]) -> list[bytes]:
        toks = []
        for k, a, b in ops:
            if k == "W":
                if a == 0x7F and b < 0x20:
                    toks.append(bytes([0x80 | b]))
                else:
                    toks.append(bytes([a, b]))
            elif k == "D":
                toks.append(bytes([0xFD, a]))
            elif k == "RD40":
                toks.append(bytes([0xFC]))
            elif k == "RMW40":
                toks.append(bytes([0xFE, a]))
        return toks

    streams: dict[str, list[bytes]] = {"INIT": encode_tokens(_trace_stock_init(stock_img))}
    for i in range(4):
        log = _trace_stock_mode(stock_img, i)
        if i in (2, 3):
            ops = [("RD40", 0, 0)] + [("W", r, v) for r, v in log[:-1]] + [("RMW40", i - 2, 0)]
        else:
            ops = [("W", r, v) for r, v in log]
        streams[f"M{i}"] = encode_tokens(ops)

    # Shared 11-write block at 0x0001DECE / 0x0001DF2A
    streams["D1"] = encode_tokens([
        ("W", 0x7F, 5), ("W", 0x44, 0x45), ("W", 0x7F, 0x0D), ("W", 0x48, 0xCC),
        ("W", 0x7F, 5), ("W", 0x46, 0xFB), ("W", 0x7F, 0), ("W", 0x54, 0),
        ("W", 0x7F, 6), ("W", 0x71, 0x95), ("W", 0x7F, 0),
    ])

    blob = bytearray()
    pure: list[bool] = []
    offsets: dict[str, int] = {}
    for name in ("INIT", "M0", "M2", "M1", "M3", "D1"):
        toks = streams[name]
        raw_seq = b"".join(toks)
        bounds = set()
        pos_b = 0
        for t in toks:
            bounds.add(pos_b)
            pos_b += len(t)
        bounds.add(pos_b)
        offsets[name] = len(blob)
        i = 0
        while i < len(raw_seq):
            best_len = 0
            best_off = 0
            max_b = min(255, len(raw_seq) - i)
            if max_b >= 6:
                for pos in range(0, len(blob) - 5):
                    if not pure[pos]:
                        continue
                    l = 0
                    while l < max_b and pos + l < len(blob) and pure[pos + l] and blob[pos + l] == raw_seq[i + l]:
                        l += 1
                    while l >= 6 and (i + l) not in bounds:
                        l -= 1
                    if l >= 6 and l > best_len:
                        best_len = l
                        best_off = pos
            if best_len >= 6:
                blob.extend([0xFB, best_off & 0xFF, (best_off >> 8) & 0xFF, best_len])
                pure.extend([False] * 4)
                i += best_len
            else:
                tlen = 1 if ((0x80 <= raw_seq[i] < 0xA0) or raw_seq[i] == 0xFC) else 2
                blob.extend(raw_seq[i : i + tlen])
                pure.extend([True] * tlen)
                i += tlen
        blob.append(0xFF)
        pure.append(False)

    assert TBL_BLOB_VA + len(blob) <= ELF_SLOTS[".text.init"][0], (
        f"Blob overflow: {TBL_BLOB_VA + len(blob):#x} > {ELF_SLOTS['.text.init'][0]:#x}"
    )
    return bytes(blob), offsets


def _find_arm_tool(name: str = "arm-none-eabi-gcc") -> str:
    if name == "arm-none-eabi-gcc":
        env_gcc = os.environ.get("ARM_NONE_EABI_GCC")
        if env_gcc and Path(env_gcc).is_file():
            return env_gcc
    env_dir = os.environ.get("ARM_GCC_DIR")
    if env_dir:
        base = Path(env_dir)
        for cand in (base / name, base / f"{name}.exe", base / "bin" / name, base / "bin" / f"{name}.exe"):
            if cand.is_file():
                return str(cand)
    hit = shutil.which(name)
    if hit:
        return hit
    if os.name == "nt":
        roots = [
            Path(p)
            for p in (
                os.environ.get("ProgramFiles(x86)"),
                os.environ.get("ProgramFiles"),
                os.environ.get("SystemDrive", "C:") + "/Tools",
            )
            if p
        ]
        for root in roots:
            if not root.is_dir():
                continue
            for pat in (
                f"Arm GNU Toolchain arm-none-eabi/*/bin/{name}.exe",
                f"xpack-arm-none-eabi-gcc*/bin/{name}.exe",
            ):
                for cand in sorted(root.glob(pat), reverse=True):
                    if cand.is_file():
                        return str(cand)
    raise FileNotFoundError(
        f"Tool not found: {name}. Install Arm GNU Toolchain on PATH or set ARM_GCC_DIR / ARM_NONE_EABI_GCC."
    )


def compile_framesync_elf() -> tuple[dict[str, bytes], dict[str, int], bytes]:
    gcc = _find_arm_tool("arm-none-eabi-gcc")

    with tempfile.TemporaryDirectory() as tmp:
        elf_path = Path(tmp) / "framesync_vmse.elf"
        cmd = [
            gcc, "-mcpu=cortex-m4", "-mthumb", "-Oz", "-fomit-frame-pointer",
            "-ffreestanding", "-fno-builtin", "-Wall", "-Wextra", "-Werror",
            "-T", str(HERE / "framesync_vmse.ld"), "-nostdlib",
            "-Wl,--gc-sections,-z,max-page-size=4096",
            str(HERE / "framesync_vmse.c"), "-o", str(elf_path),
        ]
        subprocess.run(cmd, check=True)
        raw = elf_path.read_bytes()

    assert raw[:4] == b"\x7fELF" and raw[4] == 1 and raw[5] == 1
    e_shoff, = struct.unpack_from("<I", raw, 32)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", raw, 46)
    shdrs = [struct.unpack_from("<10I", raw, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr_off = shdrs[e_shstrndx][4]

    def get_str(tbl: int, idx: int) -> str:
        end = raw.index(b"\x00", tbl + idx)
        return raw[tbl + idx : end].decode("ascii")

    sections: dict[str, bytes] = {}
    symbols: dict[str, int] = {}
    symtab_idx = strtab_idx = None
    for idx, sh in enumerate(shdrs):
        nm = get_str(shstr_off, sh[0])
        sh_type, sh_flags, sh_addr, sh_offset, sh_size = sh[1], sh[2], sh[3], sh[4], sh[5]
        if nm in ELF_SLOTS:
            exp_va, max_len = ELF_SLOTS[nm]
            assert sh_addr == exp_va, f"{nm} addr {sh_addr:#x} != {exp_va:#x}"
            assert 0 < sh_size <= max_len, f"{nm} size {sh_size} > {max_len}"
            sections[nm] = raw[sh_offset : sh_offset + sh_size]
        elif (sh_flags & 0x2) and sh_size > 0:
            raise AssertionError(f"Unexpected SHF_ALLOC section: {nm} ({sh_size} B)")
        elif sh_type == 2:
            symtab_idx, strtab_idx = idx, sh[6]

    assert len(sections) == len(ELF_SLOTS)
    assert symtab_idx is not None and strtab_idx is not None
    sym_off, sym_sz = shdrs[symtab_idx][4], shdrs[symtab_idx][5]
    str_off = shdrs[strtab_idx][4]
    for pos in range(sym_off, sym_off + sym_sz, 16):
        st_name, st_val, _, _, _, _ = struct.unpack_from("<IIIBBH", raw, pos)
        if st_name:
            symbols[get_str(str_off, st_name)] = st_val
    return sections, symbols, raw


def _build_loop_d1(tbl_d1_va: int, table_exec_va: int) -> bytes:
    """0x0001DECE..0x0001DEF0 (34 B): shared 11-write SPI block + 0x40 = 0x83 or 0x80."""
    base = 0x0001DECE
    code = bytearray()
    code += struct.pack("<H", 0x2083)                      # 1DECE: movs r0, #0x83
    code += encode_b16(base + len(code), 0x0001DED4)       # 1DED0: b 1DED4
    code += struct.pack("<H", 0x2080)                      # 1DED2: movs r0, #0x80  (beq target!)
    code += struct.pack("<H", 0xB403)                      # 1DED4: push {r0, r1}
    code += encode_movw(0, tbl_d1_va & 0xFFFF)             # 1DED6: movw r0, lo
    code += encode_movt(0, (tbl_d1_va >> 16) & 0xFFFF)     # 1DEDA: movt r0, hi
    code += encode_bl(base + len(code), table_exec_va)     # 1DEDE: bl vmse_table_exec
    code += struct.pack("<H", 0xBC06)                      # 1DEE2: pop {r1, r2} (r1 = 0x83/0x80)
    code += struct.pack("<H", 0x2040)                      # 1DEE4: movs r0, #0x40
    code += encode_bl(base + len(code), STOCK_SPI_WRITE)   # 1DEE6: bl SPI_WRITE
    code += struct.pack("<H", 0x7025)                      # 1DEEA: strb r5, [r4]
    code += encode_bw(base + len(code), 0x0001DE5E)        # 1DEEC: b.w 0x1DE5E
    assert len(code) == 34 and base + len(code) == 0x0001DEF0
    return bytes(code)


def _build_loop_d2() -> bytes:
    """0x0001ACA2..0x0001ACCC (42 B): 15-pin gpio_cfg_out(0x1C1D2) + gpio_outclr(0x1C28A) + return."""
    base = 0x0001ACA2
    pins_va = 0x0001ACBC
    done_va = 0x0001ACB8
    code = bytearray()
    code += encode_adr16(base + len(code), 4, pins_va)     # 1ACA2: adr r4, pins
    code += struct.pack("<H", 0x7820)                      # 1ACA4: ldrb r0, [r4, #0]
    code += struct.pack("<H", 0x28FF)                      # 1ACA6: cmp r0, #0xFF
    code += encode_beq16(base + len(code), done_va)        # 1ACA8: beq done
    code += encode_bl(base + len(code), 0x0001C1D2)        # 1ACAA: bl 0x1C1D2
    code += struct.pack("<H", 0x7820)                      # 1ACAE: ldrb r0, [r4, #0]
    code += struct.pack("<H", 0x3401)                      # 1ACB0: adds r4, #1
    code += encode_bl(base + len(code), 0x0001C28A)        # 1ACB2: bl 0x1C28A
    code += encode_b16(base + len(code), 0x0001ACA4)       # 1ACB6: b loop
    assert base + len(code) == done_va
    code += struct.pack("<HH", 0xE8BD, 0x801C)             # 1ACB8: pop.w {r2, r3, r4, pc}
    assert base + len(code) == pins_va
    code += bytes([9, 10, 14, 21, 33, 35, 36, 37, 38, 39, 42, 43, 44, 45, 46, 0xFF])
    assert base + len(code) == 0x0001ACCC
    return bytes(code)


def _build_loop_d3() -> bytes:
    """0x00010A70..0x00010A80 (16 B): call 0x10A24 then 0x11394(0x1C, 0x14)."""
    base = 0x00010A70
    code = bytearray()
    code += struct.pack("<H", 0xB508)                      # 10A70: push {r3, lr}
    code += encode_bl(base + len(code), 0x00010A24)        # 10A72: bl 0x10A24
    code += struct.pack("<H", 0x201C)                      # 10A76: movs r0, #0x1C
    code += struct.pack("<H", 0x2114)                      # 10A78: movs r1, #0x14
    code += encode_bl(base + len(code), 0x00011394)        # 10A7A: bl 0x11394
    code += struct.pack("<H", 0xBD08)                      # 10A7E: pop {r3, pc}
    assert base + len(code) == 0x00010A80
    return bytes(code)


def _build_loop_d4() -> bytes:
    """0x0001AF6C..0x0001AF94 (40 B): 8-IRQ disable+clear loop -> b 0x1AFCC."""
    base = 0x0001AF6C
    done_va = 0x0001AF84
    irqs_va = 0x0001AF88
    code = bytearray()
    code += struct.pack("<H", 0xB430)                      # 1AF6C: push {r4, r5}
    code += encode_adr16(base + len(code), 4, irqs_va)     # 1AF6E: adr r4, irqs
    code += struct.pack("<H", 0x7820)                      # 1AF70: ldrb r0, [r4, #0]
    code += encode_cbz(base + len(code), 0, done_va)       # 1AF72: cbz r0, done
    code += encode_bl(base + len(code), 0x00013E52)        # 1AF74: bl 0x13E52
    code += struct.pack("<H", 0x7820)                      # 1AF78: ldrb r0, [r4, #0]
    code += struct.pack("<H", 0x3401)                      # 1AF7A: adds r4, #1
    code += encode_bl(base + len(code), 0x00013E86)        # 1AF7C: bl 0x13E86
    code += encode_b16(base + len(code), 0x0001AF70)       # 1AF80: b loop
    code += struct.pack("<H", 0xBF00)                      # 1AF82: nop
    assert base + len(code) == done_va
    code += struct.pack("<H", 0xBC30)                      # 1AF84: pop {r4, r5}
    code += encode_b16(base + len(code), 0x0001AFCC)       # 1AF86: b 0x1AFCC
    assert base + len(code) == irqs_va
    code += bytes([1, 8, 9, 10, 11, 17, 28, 39, 0, 0, 0, 0])
    assert base + len(code) == 0x0001AF94
    return bytes(code)


def _build_loop_d5() -> bytes:
    """0x0001AED4..0x0001AEF4 (32 B): 7-pin gpio_cfg_in_sense2(pin, 0, 3) -> b 0x1AF1A."""
    base = 0x0001AED4
    done_va = 0x0001AEE8
    pins_va = 0x0001AEEC
    code = bytearray()
    code += struct.pack("<H", 0xB430)                      # 1AED4: push {r4, r5}
    code += encode_adr16(base + len(code), 4, pins_va)     # 1AED6: adr r4, pins
    code += struct.pack("<H", 0x7820)                      # 1AED8: ldrb r0, [r4, #0]
    code += encode_cbz(base + len(code), 0, done_va)       # 1AEDA: cbz r0, done
    code += struct.pack("<H", 0x3401)                      # 1AEDC: adds r4, #1
    code += struct.pack("<H", 0x2100)                      # 1AEDE: movs r1, #0
    code += struct.pack("<H", 0x2203)                      # 1AEE0: movs r2, #3
    code += encode_bl(base + len(code), 0x0001C222)        # 1AEE2: bl 0x1C222
    code += encode_b16(base + len(code), 0x0001AED8)       # 1AEE6: b loop
    assert base + len(code) == done_va
    code += struct.pack("<H", 0xBC30)                      # 1AEE8: pop {r4, r5}
    code += encode_b16(base + len(code), 0x0001AF1A)       # 1AEEA: b 0x1AF1A
    assert base + len(code) == pins_va
    code += bytes([0x1C, 3, 2, 8, 6, 0x29, 0x0B, 0])
    assert base + len(code) == 0x0001AEF4
    return bytes(code)


def _build_loop_d6() -> bytes:
    """0x0001AC4E..0x0001AC70 (34 B): 6-pin gpio_cfg_in_sense(pin, 0, 3) -> b 0x1AC8A."""
    base = 0x0001AC4E
    done_va = 0x0001AC64
    pins_va = 0x0001AC68
    code = bytearray()
    code += struct.pack("<H", 0xB430)                      # 1AC4E: push {r4, r5}
    code += encode_adr16(base + len(code), 4, pins_va)     # 1AC50: adr r4, pins
    code += struct.pack("<H", 0x7820)                      # 1AC52: ldrb r0, [r4, #0]
    code += encode_cbz(base + len(code), 0, done_va)       # 1AC54: cbz r0, done
    code += struct.pack("<H", 0x3401)                      # 1AC56: adds r4, #1
    code += struct.pack("<H", 0x2100)                      # 1AC58: movs r1, #0
    code += struct.pack("<H", 0x2203)                      # 1AC5A: movs r2, #3
    code += encode_bl(base + len(code), 0x0001C20E)        # 1AC5C: bl 0x1C20E
    code += encode_b16(base + len(code), 0x0001AC52)       # 1AC60: b loop
    code += struct.pack("<H", 0xBF00)                      # 1AC62: nop
    assert base + len(code) == done_va
    code += struct.pack("<H", 0xBC30)                      # 1AC64: pop {r4, r5}
    code += encode_b16(base + len(code), 0x0001AC8A)       # 1AC66: b 0x1AC8A
    assert base + len(code) == pins_va
    code += bytes([0x1C, 3, 2, 8, 6, 0x29, 0, 0])
    assert base + len(code) == 0x0001AC70
    return bytes(code)


def build_framesync_image(stock_img: bytes, *, txpower8: bool = False) -> tuple[bytes, dict]:
    assert len(stock_img) == SIZE
    blob, offsets = build_lossless_blob(stock_img)
    sections, symbols, _ = compile_framesync_elf()

    fn_table_exec = symbols["vmse_table_exec"] & ~1
    fn_mode_exec = symbols["vmse_mode_exec"] & ~1
    fn_0b86 = symbols["vmse_0b86_overlay"] & ~1
    fn_burst_hook = symbols["fs_post_burst_hook"] & ~1

    mut = bytearray(stock_img)

    # Verify original stock call sites before patching
    assert mut[HOOK_0B_CALL_SITE - BASE : HOOK_0B_CALL_SITE - BASE + 4] == encode_bl(HOOK_0B_CALL_SITE, STOCK_0B_HANDLER)
    assert mut[HOOK_BURST_CALL_SITE - BASE : HOOK_BURST_CALL_SITE - BASE + 4] == encode_bl(HOOK_BURST_CALL_SITE, STOCK_MOTION_BURST_POLL)
    for caller_va, _, old_dst in MODE_CALLERS:
        assert mut[caller_va - BASE : caller_va - BASE + 4] == encode_bl(caller_va, old_dst), f"mode caller drift @ {caller_va:#x}"
    assert mut[0x0001DEC6 - BASE : 0x0001DEC6 - BASE + 2] == encode_beq16(0x0001DEC6, 0x0001DF2A)
    assert mut[0x00010100 - BASE : 0x00010200 - BASE] == bytes(256)

    # Zero compressed regions before populating
    for s_va, e_va in [
        (INIT_START, INIT_END),
        (MODE_TABLES[0][0], MODE_TABLES[3][1]),
        (0x0001DECE, 0x0001DF8C),
        (0x0001ACA2, 0x0001AD5C),
        (0x00010A70, 0x00010AC4),
        (0x0001AF6C, 0x0001AFCC),
        (0x0001AED4, 0x0001AF1A),
        (0x0001AC4E, 0x0001AC8A),
    ]:
        mut[s_va - BASE : e_va - BASE] = bytes(e_va - s_va)

    # 1. Init entry stub (0x124D0..0x124E4, 20 B) + compressed blob @ 0x124E4
    init_stub = bytearray()
    init_stub += struct.pack("<H", 0xB510)                                 # 124D0: push {r4, lr}
    init_stub += encode_adr16(INIT_START + len(init_stub), 0, TBL_BLOB_VA) # 124D2: adr r0, TBL_BLOB_VA
    init_stub += encode_bl(INIT_START + len(init_stub), fn_table_exec)     # 124D4: bl vmse_table_exec
    init_stub += struct.pack("<H", 0x2001)                                 # 124D8: movs r0, #1
    init_stub += struct.pack("<HH", 0xE8BD, 0x4010)                        # 124DA: pop.w {r4, lr}
    init_stub += encode_bw(INIT_START + len(init_stub), STOCK_DELAY_MS)    # 124DE: b.w delay_ms(1)
    init_stub += struct.pack("<H", 0xBF00)                                 # 124E2: nop
    assert INIT_START + len(init_stub) == TBL_BLOB_VA
    mut[INIT_START - BASE : TBL_BLOB_VA - BASE] = init_stub
    mut[TBL_BLOB_VA - BASE : TBL_BLOB_VA - BASE + len(blob)] = blob

    # 2. 4x 8-byte mode stubs at 0x12E30..0x12E50 + redirect 7 caller BLs
    for idx in range(4):
        sva = MODE_STUB_VAS[idx]
        tva = TBL_BLOB_VA + offsets[f"M{idx}"]
        stub = encode_adrw_sub(sva, 0, tva) + encode_bw(sva + 4, fn_mode_exec)
        assert len(stub) == 8
        mut[sva - BASE : sva - BASE + 8] = stub
    for caller_va, midx, _ in MODE_CALLERS:
        mut[caller_va - BASE : caller_va - BASE + 4] = encode_bl(caller_va, MODE_STUB_VAS[midx])

    # 3. Install D1..D6 lossless loop replacements
    mut[0x0001DEC6 - BASE : 0x0001DEC6 - BASE + 2] = encode_beq16(0x0001DEC6, 0x0001DED2)
    d1_code = _build_loop_d1(TBL_BLOB_VA + offsets["D1"], fn_table_exec)
    mut[0x0001DECE - BASE : 0x0001DECE - BASE + len(d1_code)] = d1_code
    d2_code = _build_loop_d2()
    mut[0x0001ACA2 - BASE : 0x0001ACA2 - BASE + len(d2_code)] = d2_code
    d3_code = _build_loop_d3()
    mut[0x00010A70 - BASE : 0x00010A70 - BASE + len(d3_code)] = d3_code
    d4_code = _build_loop_d4()
    mut[0x0001AF6C - BASE : 0x0001AF6C - BASE + len(d4_code)] = d4_code
    d5_code = _build_loop_d5()
    mut[0x0001AED4 - BASE : 0x0001AED4 - BASE + len(d5_code)] = d5_code
    d6_code = _build_loop_d6()
    mut[0x0001AC4E - BASE : 0x0001AC4E - BASE + len(d6_code)] = d6_code
    # Preserve stock GPIO branch at 0x0001AC26 (stock: beq #0x1AD24 -> b #0x1AD5E)
    # by placing a 2B trampoline at 0x0001AC88 (unused 2B tail after 24B SLOT_D6)
    # and retargeting 0x0001AC26 -> beq #0x1AC88.
    if mut[0x0001AC26 - BASE : 0x0001AC26 - BASE + 2] != encode_beq16(0x0001AC26, 0x0001AD24):
        raise RuntimeError("Unexpected instruction at 0x0001AC26")
    mut[0x0001AC26 - BASE : 0x0001AC26 - BASE + 2] = encode_beq16(0x0001AC26, 0x0001AC88)
    mut[0x0001AC88 - BASE : 0x0001AC88 - BASE + 2] = encode_b16(0x0001AC88, 0x0001AD5E)

    # 4. Place compiled ELF sections into their verified slots
    for sec_name, sec_bytes in sections.items():
        va, max_len = ELF_SLOTS[sec_name]
        assert len(sec_bytes) <= max_len
        mut[va - BASE : va - BASE + len(sec_bytes)] = sec_bytes

    # 5. Install 0B:86 hook and motion_burst_poll Frame Sync hook
    mut[HOOK_0B_CALL_SITE - BASE : HOOK_0B_CALL_SITE - BASE + 4] = encode_bl(HOOK_0B_CALL_SITE, fn_0b86)
    mut[HOOK_BURST_CALL_SITE - BASE : HOOK_BURST_CALL_SITE - BASE + 4] = encode_bl(HOOK_BURST_CALL_SITE, fn_burst_hook)

    # 6. Bump internal firmware version (00:81 / 00:87) from v1.05.00 -> v1.99.00
    assert mut[INTERNAL_VER_VA - BASE : INTERNAL_VER_VA - BASE + 3] == INTERNAL_VER_STOCK
    mut[INTERNAL_VER_VA - BASE : INTERNAL_VER_VA - BASE + 3] = INTERNAL_VER_PATCHED

    # 7. Optional +8 dBm RADIO->TXPOWER unlock (stock +4 dBm -> +8 dBm)
    if txpower8:
        for va in TXPOWER_PATCH_VAS:
            assert mut[va - BASE : va - BASE + 2] == b"\x04\x21", f"TXPOWER drift @ {va:#x}"
            mut[va - BASE : va - BASE + 2] = b"\x08\x21"

    assert len(mut) == SIZE
    meta = {
        "blob_len": len(blob),
        "blob_offsets": offsets,
        "section_sizes": {k: len(v) for k, v in sections.items()},
        "total_code_bytes": sum(len(v) for v in sections.values()),
        "symbols": {k: symbols[k] for k in ("fs_post_burst_hook", "fs_cmd_handler", "vmse_0b86_overlay", "vmse_table_exec", "vmse_mode_exec", "fs_invalidate_cur_p")},
        "dev2_sha256": hashlib.sha256(mut).hexdigest(),
    }
    return bytes(mut), meta


def main() -> None:
    ap = argparse.ArgumentParser(description="Build Viper Mini SE full hardware Frame Sync firmware EXE")
    ap.add_argument("--official", default=None, help="Path to stock Viper Mini SE v1.05.00_r1 updater EXE")
    ap.add_argument("--out-dir", default=None, help="Output directory (default: ./out)")
    ap.add_argument("--txpower8", action="store_true", help="Unlock nRF52840 RADIO->TXPOWER from +4 dBm to +8 dBm")
    args = ap.parse_args()

    from build_vmse_exe_offline import build_sfx

    official_exe = resolve_stock_exe("VMSE_STOCK", OFFICIAL_FILENAME, args.official)
    out_dir = resolve_out_dir(HERE, args.out_dir)
    got_sha = hashlib.sha256(official_exe.read_bytes()).hexdigest().lower()
    exp_sha = "eeb7aa01cb2dbdd01f584ff487e246abf402588a009dc5c699b7d6bf788c60a0"
    if not (got_sha == exp_sha):
        raise RuntimeError(f"Official EXE SHA-256 mismatch: got {got_sha}, expected {exp_sha}")
    stock_dev2 = load_stock_dev2(official_exe)
    patched_dev2, meta = build_framesync_image(stock_dev2, txpower8=args.txpower8)
    print("BUILD META:", meta)

    tag = "_MaxRF8dBm" if args.txpower8 else ""
    fs_out = out_dir / f"ViperMiniSE_009F009E_FrameSync{tag}_v{UPGRADE_GATE_VER}.exe"
    rb_out = out_dir / f"ViperMiniSE_009F009E_Rollback_v{STOCK_VER}.exe"
    r_fs = build_sfx(official_exe, fs_out, patched_dev2, UPGRADE_GATE_VER)
    r_rb = build_sfx(official_exe, rb_out, None, ROLLBACK_GATE_VER)
    print("FRAMESYNC:", r_fs)
    print("ROLLBACK :", r_rb)
    print("VMSE_FRAMESYNC_EXE_VERIFIED_OK")


if __name__ == "__main__":
    main()
