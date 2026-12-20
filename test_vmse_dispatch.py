"""Stage 10 Viper Mini Signature Edition (009F/009E, v1.05.00_r1 Dev2) offline Unicorn verification.
Verifies:
  - Case 0: All 4 modes (M0..M3) SPI traces 100% byte-for-byte identical to unmodified stock
            under BOTH 0x00 and 0xFF initial sensor states (M0/M1 compacted, M2/M3 untouched stock + tail hook)
  - Case 1: 0B:86 op=1 WRITE via 0x0001F0CC (status=2, 0xAA, valid XOR, VMSE RAM persisted)
  - Case 2: 0B:86 op=2 READ (bank 7 + bank 0 no-bank-switch, never persisted)
  - Case 3: 0B:86 SPI_BUSY gate (status=3, 0xBB, valid XOR, 0 SPI TX)
  - Case 4: 8 invalid 0B:86 inputs rejected (status=5, 0 SPI TX)
  - Case 5: bad XOR packet rejected at 0x0001F0EA (status=3, 0 SPI TX)
  - Case 6: 0B:86 op=4 QUERY & op=3 CLEAR (status=2, 0xAA, 0 SPI TX)
  - Case 7: All 4 modes (M0..M3) -> post_mode_tail replay 6 overrides with exact masked RMW
  - Case 8: op=3 CLEAR disables replay cleanly (M1 restores exact stock sensor state)
  - Case 9: 16-slot full table returns status=3/0xEE while existing-key upsert succeeds
  - Case 10: 5 stock 0x0B commands pass through cleanly to 0x0001F485
Offline Unicorn simulation only. No real hardware or flashing claims.
"""
from __future__ import annotations

import argparse
import hashlib
import io
from pathlib import Path
import struct
import subprocess
import sys
import zipfile

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_SP,
)

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from sfx_utils import (
    ZIP_LEN_OFFSET,
    ZIP_START_OFFSET,
    decode_ihex,
    parse_dotnet_resources,
    resolve_stock_exe,
    resolve_tool,
)

OFFICIAL_EXE = resolve_stock_exe("VMSE_STOCK", "ViperMiniSignatureEdition_009F009E_FirmwareUpdater_v1.05.00_r1.exe")
ZIG_EXE = resolve_tool("ZIG_EXE", "zig")

BASE = 0x00010000
SIZE = 0x13D04
SP_INIT = 0x20004C88

DISPATCH_ENTRY = 0x0001F0CC
REQ_FLAG = 0x20000034
PKT_BUF = 0x20000430
SPI_BUSY = 0x200001FF

HOOK_CALL_SITE = 0x0001F14E
STOCK_0B_HANDLER = 0x0001F484

STOCK_SPI_READ = 0x00021414
STOCK_SPI_WRITE = 0x0002147C
MODE_SUB_FN = 0x00020A9A

MODE_TABLES = [
    (0x00012E30, 0x000130EA, 0x000130DA, 0x000130E6),  # M0: start, end, sub_call, tail_bw
    (0x000130EA, 0x000133A4, 0x00013394, 0x000133A0),  # M1
    (0x000133A4, 0x00013678, 0x00013668, 0x00013674),  # M2 (untouched except tail_bw)
    (0x00013678, 0x00013950, 0x00013940, 0x0001394C),  # M3 (untouched except tail_bw)
]

PERSIST_RAM = 0x2003F000
MAGIC1 = 0x564D5345
MAGIC2 = 0xA9B2ACBA


def load_dev2() -> bytes:
    raw = OFFICIAL_EXE.read_bytes()
    zlen, = struct.unpack_from("<Q", raw, ZIP_LEN_OFFSET)
    zf = zipfile.ZipFile(io.BytesIO(raw[ZIP_START_OFFSET : ZIP_START_OFFSET + zlen]), "r")
    ents = parse_dotnet_resources(zf.read("DeviceUpdater.resources"))
    dev2 = decode_ihex(ents, "Dev2FWLine")
    assert len(dev2) == SIZE, f"Unexpected Dev2 size: {len(dev2):#x}"
    return dev2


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
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0xD000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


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
    hw1 = 0xF000 | (s << 10) | imm10
    hw2 = 0x9000 | (j1 << 13) | (j2 << 11) | imm11
    return struct.pack("<HH", hw1, hw2)


def compile_thumb(c_name: str, sym_name: bytes, out_name: str) -> bytes:
    src = HERE / c_name
    obj = HERE / f".{out_name}.o"
    out = HERE / out_name
    cmd = [
        str(ZIG_EXE), "cc",
        "-target", "thumb-freestanding-eabi",
        "-mcpu=cortex_m4",
        "-Oz", "-ffreestanding", "-fno-builtin", "-fno-exceptions", "-fno-unwind-tables",
        "-c", str(src), "-o", str(obj),
    ]
    subprocess.run(cmd, check=True)
    elf = obj.read_bytes()
    obj.unlink(missing_ok=True)
    e_shoff, = struct.unpack_from("<I", elf, 32)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from("<HHH", elf, 46)
    shdrs = [struct.unpack_from("<10I", elf, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    shstr = elf[shdrs[e_shstrndx][4] : shdrs[e_shstrndx][4] + shdrs[e_shstrndx][5]]

    def sname(off: int) -> bytes:
        return shstr[off : shstr.index(b"\x00", off)]

    text = None
    for sh in shdrs:
        nm = sname(sh[0])
        if nm == b".text":
            text = elf[sh[4] : sh[4] + sh[5]]
        elif nm.startswith(b".rel.text") and sh[5] > 0:
            raise AssertionError(f"Unexpected relocation in {c_name}")
    assert text and len(text) > 0
    sym_found = False
    for sh in shdrs:
        if sh[1] == 2:  # SHT_SYMTAB
            strtab = elf[shdrs[sh[6]][4] : shdrs[sh[6]][4] + shdrs[sh[6]][5]]
            for off in range(0, sh[5], 16):
                st_name, st_val, _, _, _, _ = struct.unpack_from("<IIIBBH", elf, sh[4] + off)
                if strtab[st_name : strtab.index(b"\x00", st_name)] == sym_name:
                    assert (st_val & ~1) == 0, f"{sym_name} not at offset 0: {st_val:#x}"
                    sym_found = True
    assert sym_found, f"Symbol {sym_name!r} not found"
    out.write_bytes(text)
    return text


def trace_mode_unicorn(
    img: bytes,
    mode_idx: int,
    stop_at_sub: bool = False,
    persist_bytes: bytes | None = None,
    sensor_init: dict | None = None,
) -> tuple[list[tuple[int, int]], dict]:
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x00000000, 0x40000)  # Flash (code)
    uc.mem_map(0x20000000, 0x40000)  # 256 KB nRF52840 SRAM
    uc.mem_write(BASE, img)
    if persist_bytes:
        uc.mem_write(PERSIST_RAM, persist_bytes)
    uc.reg_write(UC_ARM_REG_SP, SP_INIT)
    STOP_ADDR = 0x2000FF00
    uc.reg_write(UC_ARM_REG_LR, STOP_ADDR | 1)

    sensor = dict(sensor_init or {})
    cur_bank = [0]
    spi_log: list[tuple[int, int]] = []
    sub_addr = MODE_TABLES[mode_idx][2]

    def hook_code(u, addr, size, _):
        if addr == STOP_ADDR or (stop_at_sub and addr == MODE_SUB_FN):
            u.emu_stop()
            return
        if addr == STOCK_SPI_WRITE:
            reg = u.reg_read(UC_ARM_REG_R0) & 0xFF
            val = u.reg_read(UC_ARM_REG_R1) & 0xFF
            spi_log.append((reg, val))
            if reg == 0x7F:
                cur_bank[0] = val
            else:
                sensor[(cur_bank[0], reg)] = val
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == STOCK_SPI_READ:
            reg = u.reg_read(UC_ARM_REG_R0) & 0xFF
            val = sensor.get((cur_bank[0], reg), 0x00)
            u.reg_write(UC_ARM_REG_R0, val)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == MODE_SUB_FN:
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return

    uc.hook_add(UC_HOOK_CODE, hook_code)
    uc.emu_start(MODE_TABLES[mode_idx][0] | 1, STOP_ADDR, count=50000)
    return spi_log, sensor


def compact_m0_m1(stock_img: bytes) -> tuple[bytes, list[dict]]:
    """Compact M0 and M1 (pure static writes up to bl 0x20A9A, then SPI_WRITE(0x02, 0x00)).
    Leaves M2 and M3 untouched to preserve their stock SPI_READ RMW logic.
    """
    mut = bytearray(stock_img)
    windows = []
    for idx in (0, 1):
        start, end, _, _ = MODE_TABLES[idx]
        pairs, _ = trace_mode_unicorn(stock_img, idx, stop_at_sub=True)
        n = len(pairs)
        assert 1 <= n <= 255, f"M{idx}: unexpected pair count {n}"
        # Loop layout (starts at `start`, 2-byte aligned):
        #  +0: push {r4, r5, lr}       (2 B: B530)
        #  +2: adr r4, data            (2 B: A40x)
        #  +4: movs r5, #n             (2 B: 25nn)
        #  +6: ldrb r0, [r4, #0]       (2 B: 7820)
        #  +8: ldrb r1, [r4, #1]       (2 B: 7861)
        # +10: adds r4, #2             (2 B: 3402)
        # +12: bl STOCK_SPI_WRITE      (4 B)
        # +16: subs r5, #1             (2 B: 3D01)
        # +18: bne -14 (back to +6)    (2 B: D1F7)
        # +20: bl MODE_SUB_FN          (4 B)
        # +24: movs r0, #2             (2 B: 2002)
        # +26: movs r1, #0             (2 B: 2100)
        # +28: pop.w {r4, r5, lr}      (4 B: E8BD 4030)
        # +32: b.w <tail_target>       (4 B) -> patched to replay cave!
        # +36: (optional 2 B nop if (start+36)%4 != 0)
        # data_va = align4(start + 36)
        tail_bw_va = start + 32
        data_va = (start + 36 + 3) & ~3
        adr_pc = (start + 2 + 4) & ~3
        adr_imm = (data_va - adr_pc) >> 2
        assert 0 <= adr_imm <= 255
        buf = bytearray()
        buf += struct.pack("<H", 0xB530)              # push {r4, r5, lr}
        buf += struct.pack("<H", 0xA400 | adr_imm)    # adr r4, data
        buf += struct.pack("<H", 0x2500 | n)          # movs r5, #n
        buf += struct.pack("<H", 0x7820)              # ldrb r0, [r4, #0]
        buf += struct.pack("<H", 0x7861)              # ldrb r1, [r4, #1]
        buf += struct.pack("<H", 0x3402)              # adds r4, #2
        buf += encode_bl(start + 12, STOCK_SPI_WRITE) # bl STOCK_SPI_WRITE
        buf += struct.pack("<H", 0x3D01)              # subs r5, #1
        buf += struct.pack("<H", 0xD1F8)              # bne +6
        buf += encode_bl(start + 20, MODE_SUB_FN)     # bl MODE_SUB_FN
        buf += struct.pack("<H", 0x2002)              # movs r0, #2
        buf += struct.pack("<H", 0x2100)              # movs r1, #0
        buf += struct.pack("<HH", 0xE8BD, 0x4030)     # pop.w {r4, r5, lr}
        buf += encode_bw(tail_bw_va, STOCK_SPI_WRITE) # b.w STOCK_SPI_WRITE (will be redirected)
        if len(buf) + start < data_va:
            buf += struct.pack("<H", 0xBF00)          # nop
        for r, v in pairs:
            buf += bytes([r, v])
        cave_start = (start + len(buf) + 3) & ~3
        spare = end - cave_start
        assert spare >= 440, f"M{idx} spare too small: {spare}"
        mut[start - BASE : end - BASE] = bytes(end - start)
        mut[start - BASE : start - BASE + len(buf)] = buf
        windows.append({"mode": idx, "start": start, "end": end, "pairs": n, "tail_bw": tail_bw_va, "cave": cave_start, "spare": spare})
    return bytes(mut), windows


def build_patched_image(stock_img: bytes) -> tuple[bytes, list[dict], bytes, bytes]:
    hook_code = compile_thumb("hook_0b86_vmse.c", b"overlay", "hook_0b86_vmse.thumb")
    replay_code = compile_thumb("replay_vmse.c", b"post_mode_tail", "replay_vmse.thumb")
    compacted, windows = compact_m0_m1(stock_img)

    cave_hook = windows[0]["cave"]
    cave_hook_sz = windows[0]["spare"]
    cave_replay = windows[1]["cave"]
    cave_replay_sz = windows[1]["spare"]
    assert len(hook_code) <= cave_hook_sz, f"hook too big: {len(hook_code)} > {cave_hook_sz}"
    assert len(replay_code) <= cave_replay_sz, f"replay too big: {len(replay_code)} > {cave_replay_sz}"

    mut = bytearray(compacted)
    assert mut[HOOK_CALL_SITE - BASE : HOOK_CALL_SITE - BASE + 4] == encode_bl(HOOK_CALL_SITE, STOCK_0B_HANDLER)
    for tail_va in (windows[0]["tail_bw"], windows[1]["tail_bw"], MODE_TABLES[2][3], MODE_TABLES[3][3]):
        assert mut[tail_va - BASE : tail_va - BASE + 4] == encode_bw(tail_va, STOCK_SPI_WRITE), f"tail drift @ {tail_va:#x}"

    mut[cave_hook - BASE : cave_hook - BASE + len(hook_code)] = hook_code
    mut[cave_replay - BASE : cave_replay - BASE + len(replay_code)] = replay_code
    mut[HOOK_CALL_SITE - BASE : HOOK_CALL_SITE - BASE + 4] = encode_bl(HOOK_CALL_SITE, cave_hook)
    for tail_va in (windows[0]["tail_bw"], windows[1]["tail_bw"], MODE_TABLES[2][3], MODE_TABLES[3][3]):
        mut[tail_va - BASE : tail_va - BASE + 4] = encode_bw(tail_va, cave_replay)
    return bytes(mut), windows, hook_code, replay_code


def make_pkt(cmd_class: int, cmd_id: int, args: bytes, data_size: int | None = None, bad_xor: bool = False) -> bytes:
    pkt = bytearray(90)
    pkt[0] = 0x00
    pkt[1] = 0x1F
    pkt[5] = len(args) if data_size is None else data_size
    pkt[6] = cmd_class
    pkt[7] = cmd_id
    pkt[8 : 8 + len(args)] = args
    x = 0
    for b in pkt[2:88]:
        x ^= b
    pkt[88] = (x ^ 0xFF) if bad_xor else x
    return bytes(pkt)


def run_dispatch(img: bytes, pkt: bytes, persist_bytes: bytes | None = None, spi_busy: int = 0, sensor_init: dict | None = None) -> tuple[bytes, list[tuple[int, int]], bytes, dict, bool]:
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
    uc.mem_map(0x00000000, 0x40000)
    uc.mem_map(0x20000000, 0x40000)
    uc.mem_write(BASE, img)
    uc.mem_write(REQ_FLAG, b"\x01")
    uc.mem_write(PKT_BUF, pkt)
    uc.mem_write(SPI_BUSY, bytes([spi_busy]))
    if persist_bytes:
        uc.mem_write(PERSIST_RAM, persist_bytes)
    uc.reg_write(UC_ARM_REG_SP, SP_INIT)
    STOP_ADDR = 0x2000FF00
    uc.reg_write(UC_ARM_REG_LR, STOP_ADDR | 1)

    sensor = dict(sensor_init or {})
    cur_bank = [0]
    spi_log: list[tuple[int, int]] = []
    stock_0b_called = [False]

    def hook_code(u, addr, size, _):
        if addr == STOP_ADDR:
            u.emu_stop()
            return
        if addr == STOCK_0B_HANDLER:
            stock_0b_called[0] = True
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == STOCK_SPI_WRITE:
            reg = u.reg_read(UC_ARM_REG_R0) & 0xFF
            val = u.reg_read(UC_ARM_REG_R1) & 0xFF
            spi_log.append((reg, val))
            if reg == 0x7F:
                cur_bank[0] = val
            else:
                sensor[(cur_bank[0], reg)] = val
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return
        if addr == STOCK_SPI_READ:
            reg = u.reg_read(UC_ARM_REG_R0) & 0xFF
            val = sensor.get((cur_bank[0], reg), 0x00)
            u.reg_write(UC_ARM_REG_R0, val)
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return

    uc.hook_add(UC_HOOK_CODE, hook_code)
    uc.emu_start(DISPATCH_ENTRY | 1, STOP_ADDR, count=50000)
    resp = bytes(uc.mem_read(PKT_BUF, 90))
    ram = bytes(uc.mem_read(PERSIST_RAM, 128))
    assert bytes(uc.mem_read(REQ_FLAG, 1)) == b"\x00", "REQ_FLAG not cleared"
    return resp, spi_log, ram, sensor, stock_0b_called[0]


def verify_xor(resp: bytes) -> bool:
    x = 0
    for b in resp[2:88]:
        x ^= b
    return resp[88] == x


def main() -> None:
    global OFFICIAL_EXE, ZIG_EXE
    ap = argparse.ArgumentParser(description="Offline Unicorn verification for Viper Mini SE 0B:86")
    ap.add_argument("--official", default=None, help="Path to stock Viper Mini SE v1.05.00_r1 updater EXE")
    ap.add_argument("--zig", default=None, help="Path to zig executable (or set ZIG_EXE)")
    args = ap.parse_args()
    if args.official:
        OFFICIAL_EXE = Path(args.official)
    if args.zig:
        ZIG_EXE = Path(args.zig)
    stock = load_dev2()
    patched, windows, hook_code, replay_code = build_patched_image(stock)
    print(f"COMPILED hook_0b86_vmse.c (-Oz): {len(hook_code)}/{windows[0]['spare']} B @ 0x{windows[0]['cave']:X} sha256={hashlib.sha256(hook_code).hexdigest()}")
    print(f"COMPILED replay_vmse.c (-Oz): {len(replay_code)}/{windows[1]['spare']} B @ 0x{windows[1]['cave']:X} sha256={hashlib.sha256(replay_code).hexdigest()}")

    # Case 0: All 4 modes zero-drift vs stock under BOTH 0x00 and 0xFF sensor_init
    all_ff = {(b, r): 0xFF for b in range(25) for r in range(128)}
    for m in range(4):
        for init_s in ({}, all_ff):
            l_stk, s_stk = trace_mode_unicorn(stock, m, sensor_init=init_s)
            l_pat, s_pat = trace_mode_unicorn(patched, m, sensor_init=init_s)
            assert l_stk == l_pat and s_stk == s_pat, f"Mode M{m} drift!"
    print("PASS Case 0: All 4 modes (M0..M3) SPI traces 100% byte-for-byte identical to stock (0x00 & 0xFF init)")

    # Case 1: op=1 WRITE
    resp, lg, ram, sens, called = run_dispatch(patched, make_pkt(0x0B, 0x86, bytes([1, 7, 0x42, 0x55])))
    assert not called and resp[0] == 2 and verify_xor(resp) and resp[8:12] == bytes([0xAA, 7, 0x42, 0x55])
    assert lg == [(0x7F, 7), (0x42, 0x55), (0x7F, 0)] and sens[(7, 0x42)] == 0x55
    assert struct.unpack_from("<IIII", ram, 0) == (MAGIC1, MAGIC2, 1, 0x074255)
    print("PASS Case 1: 0B:86 op=1 WRITE 07:42=0x55 via 0x0001F0CC (status=2, 0xAA, valid XOR, VMSE RAM persisted)")

    # Case 2: op=2 READ
    r1, lg1, ram1, _, _ = run_dispatch(patched, make_pkt(0x0B, 0x86, bytes([2, 7, 0x42, 0])), sensor_init={(7, 0x42): 0x6A})
    assert r1[0] == 2 and verify_xor(r1) and r1[8:12] == bytes([0xAA, 7, 0x42, 0x6A]) and lg1 == [(0x7F, 7), (0x7F, 0)]
    assert struct.unpack_from("<I", ram1, 0)[0] == 0
    r2, lg2, _, _, _ = run_dispatch(patched, make_pkt(0x0B, 0x86, bytes([2, 0, 0x10, 0])), sensor_init={(0, 0x10): 0x3C})
    assert r2[0] == 2 and r2[8:12] == bytes([0xAA, 0, 0x10, 0x3C]) and lg2 == []
    print("PASS Case 2: 0B:86 op=2 READ (bank 7 + bank 0 no-bank-switch, never persisted)")

    # Case 3: SPI_BUSY
    rb, lgb, _, _, _ = run_dispatch(patched, make_pkt(0x0B, 0x86, bytes([1, 7, 0x42, 0x55])), spi_busy=1)
    assert rb[0] == 3 and verify_xor(rb) and rb[8] == 0xBB and lgb == []
    print("PASS Case 3: 0B:86 SPI_BUSY gate (status=3, 0xBB, valid XOR, 0 SPI TX)")

    # Case 4: 8 invalid inputs
    invalids = [
        (bytes([0, 0, 0, 0]), 4),
        (bytes([5, 0, 0, 0]), 4),
        (bytes([1, 0x19, 0x10, 1]), 4),
        (bytes([1, 0, 0x7F, 1]), 4),
        (bytes([1, 0, 0x80, 1]), 4),
        (bytes([2, 0xFF, 0x10, 0]), 4),
        (bytes([1, 0, 0x10, 1]), 3),
        (bytes([1, 0, 0x10, 1]), 5),
    ]
    for args, dsz in invalids:
        ri, lgi, _, _, _ = run_dispatch(patched, make_pkt(0x0B, 0x86, args, data_size=dsz))
        assert ri[0] == 5 and verify_xor(ri) and lgi == []
    print("PASS Case 4: 8 invalid 0B:86 inputs rejected (status=5, 0 SPI TX)")

    # Case 5: bad XOR
    rx, lgx, _, _, _ = run_dispatch(patched, make_pkt(0x0B, 0x86, bytes([1, 7, 0x42, 0x55]), bad_xor=True))
    assert rx[0] == 3 and lgx == []
    print("PASS Case 5: bad XOR packet rejected at 0x0001F0EA (status=3, 0 SPI TX)")

    # Case 6: QUERY & CLEAR
    rq, lgq, _, _, _ = run_dispatch(patched, make_pkt(0x0B, 0x86, bytes([4, 0, 0, 0])), persist_bytes=ram)
    assert rq[0] == 2 and rq[8:12] == bytes([0xAA, 0, 0, 1]) and lgq == []
    rc, lgc, ram_clr, _, _ = run_dispatch(patched, make_pkt(0x0B, 0x86, bytes([3, 0, 0, 0])), persist_bytes=ram)
    assert rc[0] == 2 and rc[8:12] == bytes([0xAA, 0, 0, 0]) and lgc == []
    rq2, _, _, _, _ = run_dispatch(patched, make_pkt(0x0B, 0x86, bytes([4, 0, 0, 0])), persist_bytes=ram_clr)
    assert rq2[11] == 0
    print("PASS Case 6: 0B:86 op=4 QUERY (1->0) & op=3 CLEAR (status=2, 0xAA, 0 SPI TX)")

    # Case 7: All 4 modes replay 6 overrides with exact masked RMW
    entries = [
        (0x06, 0x53, 0x01),
        (0x05, 0x44, 0x40),
        (0x0D, 0x48, 0x01),
        (0x06, 0x6B, 0x2A),
        (0x0D, 0x4F, 0x82),
        (0x00, 0x40, 0x80),
    ]
    ram_multi = bytearray(128)
    struct.pack_into("<III", ram_multi, 0, MAGIC1, MAGIC2, len(entries))
    for i, (b, r, v) in enumerate(entries):
        struct.pack_into("<I", ram_multi, 12 + i * 4, (b << 16) | (r << 8) | v)
    init_s = {(0x05, 0x44): 0x15, (0x0D, 0x48): 0xFE, (0x06, 0x6B): 0xC0, (0x0D, 0x4F): 0x7C, (0x00, 0x40): 0x11}
    for m in range(4):
        _, s_stk = trace_mode_unicorn(stock, m, sensor_init=init_s)
        _, s = trace_mode_unicorn(patched, m, persist_bytes=bytes(ram_multi), sensor_init=init_s)
        assert s[(0x06, 0x53)] == 0x01
        assert s[(0x05, 0x44)] == ((s_stk[(0x05, 0x44)] & ~0x40) | 0x40)
        assert s[(0x0D, 0x48)] == ((s_stk[(0x0D, 0x48)] & ~0x01) | 0x01)
        assert s[(0x06, 0x6B)] == ((s_stk[(0x06, 0x6B)] & ~0x3F) | 0x2A)
        assert s[(0x0D, 0x4F)] == ((s_stk[(0x0D, 0x4F)] & ~0x83) | 0x82)
        assert s[(0x00, 0x40)] == ((s_stk[(0x00, 0x40)] & ~0x80) | 0x80)
    print("PASS Case 7: All 4 modes (M0..M3) -> post_mode_tail replay 6 overrides with exact masked RMW")

    # Case 8: CLEAR disables replay
    _, s_stock = trace_mode_unicorn(stock, 1)
    _, s_clr = trace_mode_unicorn(patched, 1, persist_bytes=ram_clr)
    assert s_clr == s_stock
    print("PASS Case 8: op=3 CLEAR disables replay cleanly (M1 restores exact stock sensor state)")

    # Case 9: 16-slot full table & upsert
    ram16 = bytearray(128)
    struct.pack_into("<III", ram16, 0, MAGIC1, MAGIC2, 16)
    for i in range(16):
        struct.pack_into("<I", ram16, 12 + i * 4, (7 << 16) | ((0x10 + i) << 8) | i)
    rf, lgf, _, _, _ = run_dispatch(patched, make_pkt(0x0B, 0x86, bytes([1, 7, 0x50, 0x99])), persist_bytes=bytes(ram16))
    assert rf[0] == 3 and rf[8] == 0xEE and lgf == []
    ru, lgu, ram16u, _, _ = run_dispatch(patched, make_pkt(0x0B, 0x86, bytes([1, 7, 0x15, 0x77])), persist_bytes=bytes(ram16))
    assert ru[0] == 2 and ru[8:12] == bytes([0xAA, 7, 0x15, 0x77])
    assert struct.unpack_from("<I", ram16u, 12 + 5 * 4)[0] == 0x071577
    print("PASS Case 9: 16-slot full table returns status=3/0xEE (0 SPI TX) while existing-key upsert succeeds")

    # Case 10: stock 0x0B passthrough
    for cid in (0x01, 0x04, 0x05, 0x81, 0x85):
        r, lg, _, _, called = run_dispatch(patched, make_pkt(0x0B, cid, bytes([0, 0, 0, 0])))
        assert called and r[0] == 2 and lg == []
    print("PASS Case 10: 5 stock 0x0B commands pass through cleanly to 0x0001F485")
    print("PASS ALL STAGE 10 VMSE DISPATCH (11/11): 100% green (offline Unicorn simulation only, no real hardware)")


if __name__ == "__main__":
    main()
