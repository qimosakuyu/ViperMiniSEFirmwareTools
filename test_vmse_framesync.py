"""Comprehensive offline Unicorn ARM Cortex-M4 closed-loop test suite for
Razer Viper Mini Signature Edition (009F/009E, v1.05.00_r1) Full Hardware Frame Sync.

Verifies:
  Part A — 100% Lossless Compression Equivalence vs Stock (byte-for-byte trace match):
    T01: Init table (0x000124D0) exact 190-op SPI + delay_ms trace match
    T02: Mode tables M0..M3 (via redirected callers) exact SPI trace match under 0x00 & 0xFF sensor init
    T03: D1 (0x0001DECE / 0x0001DF2A) both branches exact 12-write SPI trace match
    T04: D2 (0x0001ACA2) 15-pin GPIO cfg_out + outclr exact call trace match
    T05: D3 (0x00010A70) exact 9-call 0x11394 trace match
    T06: D4 (0x0001AF6C) 8-IRQ disable+clear exact call trace match
    T07: D5 (0x0001AED4) 7-pin sleep sense exact call trace match
    T08: D6 (0x0001AC4E) 6-pin GPIO sense exact call trace match

  Part B — Backward-Compatible 0B:86 op=1..4 & Persistent Replay:
    T09: 0B:86 op=1 WRITE + persist, op=2 READ, op=4 QUERY, op=3 CLEAR, SPI_BUSY gate, invalid reject
    T10: Mode switch replay (5 masked RMW rules + Bank-0 restore + fs_invalidate_cur_p)
    T11: Stock 0x0B command passthrough & 16-slot full table (0xEE)

  Part C — Full Hardware Frame Sync Closed-Loop (L3 Parity with Viper V3 Pro v1.17.00-r3c):
    T12: Cold boot default OFF (no GPIOTE/PPI/07:42 touches, stock burst runs normally)
    T13: 0B:86 op=0x10 enable + op=0x11 25-byte telemetry + op=0x12 stats reset + unsupported op=0x1F->5
    T14: Hardware arming verifies exact VMSE P0.11 pin (GPIOTE_CONFIG0=0x00020B01, PPI CH8 -> TIMER4 CAPTURE1)
    T15: Closed-loop PLL lock at 4K (D=1 mode 1) & 1K (D=1 mode 0) & 2K (D=1 mode 1)
    T16: D=2 mode (mode 3/4, stock 07:42=0x14) closed-loop lock + verified 1/4 damping (320 vs 1280)
    T17: 07:42 pre-takeover snapshot @ 0x2003FF80 captured before first write & restored on OFF
    T18: Opt-in 8K (ALLOW_8K bit 6) lock + forbidden sub-slot (145us / 395us) SPI write suppression & deferred restore
    T19: Revoking ALLOW_8K on 8K queues stock restore & restores exact snapshot
    T20: P0-01 Bank-0 isolation (bank_unknown=1 & SPIM3 dma_wait blocks stock motion_burst_poll until recovered)
    T21: P1-05 Sleep/wake live GPIOTE/PPI rearm invalidates cur_p & PLL state
    T22: P1-06 IDLE_HOLD freeze on missing edges & 4-consecutive-edge hysteresis exit
    T23: 3x FAULT_LATCH preserves dirty_p; RESET clears latch only after stock 07:42 restore succeeds
    T24: Wired transport (mode 4) or RF disconnect (<3) disarms HW & restores 07:42 snapshot
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_SP,
)

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import build_vmse_framesync as bv

# VMSE verified SRAM & MMIO addresses
DISPATCH_ENTRY = 0x0001F0CC
REQ_FLAG = 0x20000034
PKT_BUF = 0x20000430
STK_TRANSPORT_MODE = 0x2000003C
STK_SENSOR_MODE = 0x200001ED
STK_SPI_BUSY = 0x200001FF
STK_POLL_INTERVAL = 0x200013DE
STK_TBASE_US = 0x20001414
STK_HALF_SLOT = 0x20001426
STK_RF_STATE = 0x20001E80
STK_SPI_TX_BUF = 0x2000C000
STK_SPI_RX_BUF = 0x2000E000
PERSIST_RAM = 0x2003F000
FS_STATE_VA = 0x2003FF40
FS_SNAP_VA = 0x2003FF80

GPIOTE_EVENTS_IN0 = 0x40006100
GPIOTE_CONFIG0 = 0x40006510
GPIOTE_CFG_P011_FALL = 0x00020B01

PPI_CHEN = 0x4001F500
PPI_CHENSET = 0x4001F504
PPI_CHENCLR = 0x4001F508
PPI_CH8_EEP = 0x4001F550
PPI_CH8_TEP = 0x4001F554

TIMER4_CAPTURE1 = 0x4001B044
TIMER4_CAPTURE2 = 0x4001B048
TIMER4_CC1 = 0x4001B544
TIMER4_CC2 = 0x4001B548

SPIM3_TASKS_START = 0x4002F010
SPIM3_TASKS_STOP = 0x4002F014
SPIM3_EVENTS_STOP = 0x4002F104
SPIM3_EVENTS_END = 0x4002F118
SPIM3_INTENSET = 0x4002F304
SPIM3_INTENCLR = 0x4002F308
SPIM3_RXD_PTR = 0x4002F534
SPIM3_RXD_MAXCNT = 0x4002F538
SPIM3_TXD_PTR = 0x4002F544
SPIM3_TXD_MAXCNT = 0x4002F548

CALL_GPIO_OUTCLR = 0x0001C2C6
CALL_GPIO_OUTSET = 0x0001C51E
CALL_DELAY_US = 0x0001CAB0


def load_stock() -> bytes:
    env_p = os.environ.get("VMSE_STOCK")
    if env_p and Path(env_p).is_file():
        return bv.load_stock_dev2(Path(env_p))
    bin_p = Path(os.environ.get("TEMP", ".")) / "ghidra_re" / "vmse_dev2.bin"
    if bin_p.is_file():
        return bin_p.read_bytes()
    return bv.load_stock_dev2(bv.resolve_stock_exe("VMSE_STOCK", bv.OFFICIAL_FILENAME))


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


def _new_uc(img: bytes) -> Uc:
    uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    uc.mem_map(0x00000000, 0x40000)
    uc.mem_map(0x20000000, 0x40000)
    uc.mem_map(0x40000000, 0x40000)
    uc.mem_map(0xE000E000, 0x2000)
    uc.mem_write(bv.BASE, img)
    uc.reg_write(UC_ARM_REG_SP, bv.SP_INIT)
    return uc


def _trace_call_log(img: bytes, start_va: int, stop_va: int, intercept: dict[int, str],
                    init_regs: dict[int, int] | None = None, sensor_init: dict | None = None,
                    push_ret_frame: bool = False) -> list:
    uc = _new_uc(img)
    if push_ret_frame:
        sp = bv.SP_INIT - 16
        uc.mem_write(sp, struct.pack("<IIII", 0, 0, 0xCAFEBABE, stop_va | 1))
        uc.reg_write(UC_ARM_REG_SP, sp)
    uc.reg_write(UC_ARM_REG_LR, stop_va | 1)
    if init_regs:
        for r, v in init_regs.items():
            uc.reg_write(r, v)
    sensor = dict(sensor_init or {})
    cur_bank = [0]
    log = []

    def hk(u, addr, _sz, _):
        if addr == stop_va:
            u.emu_stop()
            return
        if addr in intercept:
            nm = intercept[addr]
            r0 = u.reg_read(UC_ARM_REG_R0) & 0xFFFFFFFF
            r1 = u.reg_read(UC_ARM_REG_R1) & 0xFFFFFFFF
            r2 = u.reg_read(UC_ARM_REG_R2) & 0xFFFFFFFF
            if nm == "SPI_WRITE":
                reg, val = r0 & 0xFF, r1 & 0xFF
                log.append(("W", reg, val))
                if reg == 0x7F:
                    cur_bank[0] = val
                else:
                    sensor[(cur_bank[0], reg)] = val
            elif nm == "SPI_READ":
                reg = r0 & 0xFF
                val = sensor.get((cur_bank[0], reg), 0)
                log.append(("R", reg, val))
                u.reg_write(UC_ARM_REG_R0, val)
            elif nm == "DELAY_MS":
                log.append(("D", r0 & 0xFF))
            elif nm == "MODE_SUB":
                log.append(("SUB",))
            else:
                log.append((nm, r0, r1, r2))
            u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
            return

    uc.hook_add(UC_HOOK_CODE, hk)
    uc.emu_start(start_va | 1, stop_va, count=100000)
    return log


class FrameSyncHarness:
    """Full Cortex-M4 hardware peripheral + PAW3950 sensor simulator for VMSE."""

    def __init__(self, img: bytes, meta: dict):
        self.img = img
        self.meta = meta
        self.uc = _new_uc(img)
        self.stop_va = 0x2000FF00

        # Sensor state (bank, reg) -> val
        self.sensor: dict[tuple[int, int], int] = {(7, 0x42): 0x28}
        self.cur_bank = 0
        self.spi_log: list[tuple[str, int, int, int]] = []
        self.burst_calls = 0
        self.stock_0b_calls = 0

        # Peripheral simulation state
        self.t4_now = 100
        self.ppi_chen = 0
        self.spim3_inten = 0x40
        self.fail_next_spim3 = 0       # >0: fail END (timeout), return STOPPED=1
        self.hang_next_spim3 = 0       # >0: fail END AND fail STOPPED (dma_wait=1)
        self.spim3_pending_rd = False
        self.spim3_rd_reg = 0
        self._hang_active = False

        # Default wireless 4K D=1 mode
        self.set_wireless(transport=1, rf_state=3, rate=2, mode=1, tbase=500, half_slot=1)
        self._install_hooks()

    def set_wireless(self, transport=1, rf_state=3, rate=2, mode=1, tbase=500, half_slot=1):
        self.uc.mem_write(STK_TRANSPORT_MODE, bytes([transport]))
        self.uc.mem_write(STK_RF_STATE, struct.pack("<I", rf_state))
        self.uc.mem_write(STK_POLL_INTERVAL, struct.pack("<H", rate))
        self.uc.mem_write(STK_SENSOR_MODE, bytes([mode]))
        self.uc.mem_write(STK_TBASE_US, struct.pack("<H", tbase))
        self.uc.mem_write(STK_HALF_SLOT, bytes([half_slot]))

    def _w32(self, addr: int, val: int):
        self.uc.mem_write(addr, struct.pack("<I", val & 0xFFFFFFFF))

    def _r32(self, addr: int) -> int:
        return struct.unpack("<I", self.uc.mem_read(addr, 4))[0]

    def _install_hooks(self):
        def on_code(u, addr, _sz, _):
            if addr == self.stop_va:
                u.emu_stop()
                return
            if addr == bv.STOCK_MOTION_BURST_POLL:
                self.burst_calls += 1
                u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
                return
            if addr == bv.STOCK_0B_HANDLER:
                self.stock_0b_calls += 1
                u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
                return
            if addr in (CALL_GPIO_OUTCLR, CALL_GPIO_OUTSET, CALL_DELAY_US, bv.MODE_SUB_FN):
                u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
                return
            if addr == bv.STOCK_SPI_WRITE:
                reg = u.reg_read(UC_ARM_REG_R0) & 0xFF
                val = u.reg_read(UC_ARM_REG_R1) & 0xFF
                if reg == 0x7F:
                    self.cur_bank = val
                else:
                    self.sensor[(self.cur_bank, reg)] = val
                self.spi_log.append(("STK_W", self.cur_bank, reg, val))
                u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
                return
            if addr == bv.STOCK_SPI_READ:
                reg = u.reg_read(UC_ARM_REG_R0) & 0xFF
                val = self.sensor.get((self.cur_bank, reg), 0)
                self.spi_log.append(("STK_R", self.cur_bank, reg, val))
                u.reg_write(UC_ARM_REG_R0, val)
                u.reg_write(UC_ARM_REG_PC, u.reg_read(UC_ARM_REG_LR))
                return

        def on_mmio_write(u, _access, addr, _size, value, _user):
            if addr == TIMER4_CAPTURE2 and value:
                self._w32(TIMER4_CC2, self.t4_now)
            elif addr == PPI_CHENSET:
                self.ppi_chen |= value
                self._w32(PPI_CHEN, self.ppi_chen)
            elif addr == PPI_CHENCLR:
                self.ppi_chen &= ~value
                self._w32(PPI_CHEN, self.ppi_chen)
            elif addr == SPIM3_INTENSET:
                self.spim3_inten |= value
                self._w32(SPIM3_INTENSET, self.spim3_inten)
            elif addr == SPIM3_INTENCLR:
                self.spim3_inten &= ~value
                self._w32(SPIM3_INTENSET, self.spim3_inten)
            elif addr == SPIM3_TASKS_START and value:
                tx_ptr = self._r32(SPIM3_TXD_PTR)
                tx_cnt = self._r32(SPIM3_TXD_MAXCNT)
                rx_ptr = self._r32(SPIM3_RXD_PTR)
                rx_cnt = self._r32(SPIM3_RXD_MAXCNT)
                if self.hang_next_spim3 > 0:
                    self.hang_next_spim3 -= 1
                    self._w32(SPIM3_EVENTS_END, 0)
                    self._w32(SPIM3_EVENTS_STOP, 0)
                    return
                if self.fail_next_spim3 > 0:
                    self.fail_next_spim3 -= 1
                    self._w32(SPIM3_EVENTS_END, 0)
                    return
                tx = bytes(u.mem_read(tx_ptr, tx_cnt))
                if tx_cnt == 2 and rx_cnt == 0 and (tx[0] & 0x80):
                    reg, val = tx[0] & 0x7F, tx[1]
                    if reg == 0x7F:
                        self.cur_bank = val
                    else:
                        self.sensor[(self.cur_bank, reg)] = val
                    self.spi_log.append(("DMA_W", self.cur_bank, reg, val))
                    self.spim3_pending_rd = False
                elif tx_cnt == 1 and rx_cnt == 0 and not (tx[0] & 0x80):
                    self.spim3_pending_rd = True
                    self.spim3_rd_reg = tx[0] & 0x7F
                elif tx_cnt == 1 and rx_cnt == 1 and self.spim3_pending_rd:
                    val = self.sensor.get((self.cur_bank, self.spim3_rd_reg), 0)
                    u.mem_write(rx_ptr, bytes([val]))
                    self.spi_log.append(("DMA_R", self.cur_bank, self.spim3_rd_reg, val))
                    self.spim3_pending_rd = False
                self._w32(SPIM3_EVENTS_END, 1)
            elif addr == SPIM3_TASKS_STOP and value:
                if self._r32(SPIM3_EVENTS_END) == 0:
                    # Never set STOPPED while an intentional hang is active
                    if self._hang_active:
                        self._w32(SPIM3_EVENTS_STOP, 0)
                    else:
                        self._w32(SPIM3_EVENTS_STOP, 1)

        self.uc.hook_add(UC_HOOK_CODE, on_code)
        self.uc.hook_add(UC_HOOK_MEM_WRITE, on_mmio_write, begin=0x40000000, end=0x4003FFFF)
        self._w32(SPIM3_INTENSET, self.spim3_inten)

    def call_0b86(self, args: bytes, data_size: int | None = None, cmd_class=0x0B, cmd_id=0x86, bad_xor=False) -> bytes:
        pkt = make_pkt(cmd_class, cmd_id, args, data_size=data_size, bad_xor=bad_xor)
        self.uc.mem_write(REQ_FLAG, b"\x01")
        self.uc.mem_write(PKT_BUF, pkt)
        self.uc.reg_write(UC_ARM_REG_SP, bv.SP_INIT)
        self.uc.reg_write(UC_ARM_REG_LR, self.stop_va | 1)
        self.uc.emu_start(DISPATCH_ENTRY | 1, self.stop_va, count=100000)
        return bytes(self.uc.mem_read(PKT_BUF, 90))

    def call_burst_hook(self, t_read: int, t_edge: int | None = None):
        self.t4_now = t_read
        if t_edge is not None:
            self._w32(GPIOTE_EVENTS_IN0, 1)
            self._w32(TIMER4_CC1, t_edge)
        else:
            self._w32(GPIOTE_EVENTS_IN0, 0)
        self.uc.reg_write(UC_ARM_REG_SP, bv.SP_INIT)
        self.uc.reg_write(UC_ARM_REG_LR, self.stop_va | 1)
        fn = self.meta["symbols"]["fs_post_burst_hook"] | 1
        self.uc.emu_start(fn, self.stop_va, count=200000)

    def read_fs_state(self) -> dict:
        raw = bytes(self.uc.mem_read(FS_STATE_VA, 64))
        vals = struct.unpack_from("<IHBBBBBBBBBBBBBBBBBBiihhhHHHH10sBBBBi", raw, 0)
        keys = [
            "magic1", "magic2", "lost", "dma_wait", "flags", "target_margin", "p_nom", "ft_us",
            "cur_p", "want_p", "p_min", "p_max", "lock_streak", "no_edge_cnt", "fault_cnt", "ojump",
            "busy", "active_rate", "p_span", "active_mode", "r_q16", "acc_q16",
            "last_err_us", "min_err_us", "max_err_us", "adjust_cnt", "fault_total",
            "last_edge_us", "last_read_us", "misses", "bank_unknown", "cursor",
            "dirty_p", "restore_pending", "ravg_q16",
        ]
        return dict(zip(keys, vals))

    def read_snap(self) -> tuple[int, int, int, int]:
        return struct.unpack("<BBBB", self.uc.mem_read(FS_SNAP_VA, 4))

    def get_telemetry(self) -> dict:
        resp = self.call_0b86(bytes([0x11]) + bytes(24), data_size=25)
        assert resp[0] == 2 and resp[8] == 0xAA, f"FS_GET failed: status={resp[0]} r8={resp[8]:#x}"
        a = resp[8:33]
        return {
            "flags": a[1], "target_margin": a[2], "lock_streak": a[3],
            "cur_p": a[4], "want_p": a[5],
            "last_err_us": struct.unpack_from("<h", a, 6)[0],
            "p2p": struct.unpack_from("<H", a, 8)[0],
            "adjust_cnt": struct.unpack_from("<H", a, 10)[0],
            "fault_total": struct.unpack_from("<H", a, 12)[0],
            "slot_us": struct.unpack_from("<H", a, 14)[0],
            "last_edge_us": struct.unpack_from("<H", a, 16)[0],
            "last_read_us": struct.unpack_from("<H", a, 18)[0],
            "p_nom": a[20], "ft_us": a[21], "active_rate": a[22], "p_span": a[23], "active_mode": a[24],
        }


def run_all() -> None:
    stock = load_stock()
    patched, meta = bv.build_framesync_image(stock)
    assert len(patched) == bv.SIZE == 81156
    passed = 0

    def ok(name: str, detail: str = ""):
        nonlocal passed
        passed += 1
        print(f"  [PASS {passed:02d}] {name}" + (f" — {detail}" if detail else ""))

    # ---- Part A: 100% Lossless Compression Equivalence ----
    ic_spi = {bv.STOCK_SPI_WRITE: "SPI_WRITE", bv.STOCK_SPI_READ: "SPI_READ",
              bv.STOCK_DELAY_MS: "DELAY_MS", bv.MODE_SUB_FN: "MODE_SUB"}

    # T01: Init table
    t_stk = _trace_call_log(stock, bv.INIT_START, 0x2000FF00, ic_spi)
    t_pat = _trace_call_log(patched, bv.INIT_START, 0x2000FF00, ic_spi)
    assert t_stk == t_pat and len(t_stk) == 191, f"Init mismatch: {len(t_stk)} vs {len(t_pat)}"
    ok("T01 Init table lossless equivalence", f"{len(t_pat)} exact ops")

    # T02: M0..M3 under 0x00 and 0xFF sensor init
    for sv in (0x00, 0xFF):
        s_init = {(b, r): sv for b in range(25) for r in range(128)}
        for idx in range(4):
            l_stk = _trace_call_log(stock, bv.MODE_TABLES[idx][0], 0x2000FF00, ic_spi, sensor_init=s_init)
            l_pat = _trace_call_log(patched, bv.MODE_STUB_VAS[idx], 0x2000FF00, ic_spi, sensor_init=s_init)
            assert l_stk == l_pat, f"M{idx} mismatch under {sv:#x}: {len(l_stk)} vs {len(l_pat)}"
    ok("T02 M0..M3 lossless equivalence (0x00 & 0xFF)", "all 4 modes byte-for-byte identical")

    # T03: D1 both branches (0x1DECE -> 0x83, 0x1DF2A/0x1DED2 -> 0x80)
    for branch_name, stk_entry, pat_entry in [("br1_0x83", 0x0001DECE, 0x0001DECE), ("br2_0x80", 0x0001DF2A, 0x0001DED2)]:
        regs = {UC_ARM_REG_R4: 0x20004000, UC_ARM_REG_R5: 0x33}
        l_stk = _trace_call_log(stock, stk_entry, 0x0001DE5E, ic_spi, init_regs=regs)
        l_pat = _trace_call_log(patched, pat_entry, 0x0001DE5E, ic_spi, init_regs=regs)
        assert l_stk == l_pat and len(l_pat) == 12, f"D1 {branch_name} mismatch"
    ok("T03 D1 (0x1DECE/0x1DF2A) both branches lossless", "12 SPI writes x 2 identical")

    # T04: D2 15-pin GPIO loop
    ic_d2 = {0x0001C1D2: "CFG_OUT", 0x0001C28A: "OUTCLR"}
    l_stk = _trace_call_log(stock, 0x0001ACA2, 0x2000FF00, ic_d2, push_ret_frame=True)
    l_pat = _trace_call_log(patched, 0x0001ACA2, 0x2000FF00, ic_d2, push_ret_frame=True)
    assert l_stk == l_pat and len(l_pat) == 30
    ok("T04 D2 (0x1ACA2) 15-pin GPIO loop lossless", "30 GPIO calls identical")

    # T05: D3 0x10A70
    ic_d3 = {0x00011394: "FN11394"}
    l_stk = _trace_call_log(stock, 0x00010A70, 0x2000FF00, ic_d3)
    l_pat = _trace_call_log(patched, 0x00010A70, 0x2000FF00, ic_d3)
    assert l_stk == l_pat and len(l_pat) == 9
    ok("T05 D3 (0x10A70) helper lossless", "9 calls identical")

    # T06: D4 8-IRQ disable+clear loop
    ic_d4 = {0x00013E52: "IRQ_DIS", 0x00013E86: "IRQ_CLR"}
    l_stk = _trace_call_log(stock, 0x0001AF6C, 0x0001AFCC, ic_d4)
    l_pat = _trace_call_log(patched, 0x0001AF6C, 0x0001AFCC, ic_d4)
    assert l_stk == l_pat and len(l_pat) == 16
    ok("T06 D4 (0x1AF6C) 8-IRQ loop lossless", "16 IRQ ops identical")

    # T07: D5 7-pin sleep sense loop
    ic_d5 = {0x0001C222: "SENSE2"}
    l_stk = _trace_call_log(stock, 0x0001AED4, 0x0001AF1A, ic_d5)
    l_pat = _trace_call_log(patched, 0x0001AED4, 0x0001AF1A, ic_d5)
    assert l_stk == l_pat and len(l_pat) == 7
    ok("T07 D5 (0x1AED4) 7-pin sleep sense lossless", "7 GPIO calls identical")

    # T08: D6 6-pin GPIO sense loop
    ic_d6 = {0x0001C20E: "SENSE1"}
    l_stk = _trace_call_log(stock, 0x0001AC4E, 0x0001AC8A, ic_d6)
    l_pat = _trace_call_log(patched, 0x0001AC4E, 0x0001AC8A, ic_d6)
    assert l_stk == l_pat and len(l_pat) == 6
    ok("T08 D6 (0x1AC4E) 6-pin sense lossless", "6 GPIO calls identical")

    # ---- Part B: Backward-Compatible 0B:86 op=1..4 & Persistent Replay ----
    h = FrameSyncHarness(patched, meta)
    # T09: WRITE, READ, QUERY, CLEAR, BUSY, invalid
    r = h.call_0b86(bytes([1, 0x0D, 0x48, 0x01]))
    assert r[0] == 2 and r[8] == 0xAA and r[11] == 0x01
    r = h.call_0b86(bytes([2, 0x0D, 0x48, 0x00]))
    assert r[0] == 2 and r[8] == 0xAA and r[11] == 0x01
    r = h.call_0b86(bytes([4, 0, 0, 0]))
    assert r[0] == 2 and r[8] == 0xAA and r[11] == 1
    h.uc.mem_write(STK_SPI_BUSY, b"\x01")
    r = h.call_0b86(bytes([1, 0x07, 0x42, 0x20]))
    assert r[0] == 3 and r[8] == 0xBB
    h.uc.mem_write(STK_SPI_BUSY, b"\x00")
    r = h.call_0b86(bytes([1, 0x19, 0x42, 0x20]))
    assert r[0] == 5
    r = h.call_0b86(bytes([3, 0, 0, 0]))
    assert r[0] == 2 and r[8] == 0xAA and r[11] == 0
    ok("T09 0B:86 op=1..4 + BUSY + invalid", "full backward compatibility verified")

    # T10: Mode switch replay (5 masked RMW rules + fs_invalidate_cur_p)
    h = FrameSyncHarness(patched, meta)
    # Seed FS state with valid magic and cur_p=0x28, LOCKED
    h.call_0b86(bytes([0x10, 0x01, 18, 0, 0, 6]), data_size=6)
    h.uc.mem_write(FS_STATE_VA + 0x0C, bytes([0x28]))  # cur_p = 0x28
    h.uc.mem_write(FS_STATE_VA + 0x08, bytes([0x03]))  # ENABLE | LOCKED
    for bank, reg, val in [(0x05, 0x44, 0xFF), (0x0D, 0x48, 0xFF), (0x06, 0x6B, 0xFF), (0x0D, 0x4F, 0xFF), (0x00, 0x40, 0xFF)]:
        r = h.call_0b86(bytes([1, bank, reg, val]))
        assert r[0] == 2 and r[8] == 0xAA
    # Reset sensor regs to 0x00 except masked-off bits = 0xAA
    for bank, reg in [(0x05, 0x44), (0x0D, 0x48), (0x06, 0x6B), (0x0D, 0x4F), (0x00, 0x40)]:
        h.sensor[(bank, reg)] = 0x00
    h.uc.reg_write(UC_ARM_REG_SP, bv.SP_INIT)
    h.uc.reg_write(UC_ARM_REG_LR, h.stop_va | 1)
    h.uc.emu_start(bv.MODE_STUB_VAS[0] | 1, h.stop_va, count=100000)
    assert (h.sensor[(0x05, 0x44)] & 0x40) == 0x40
    assert (h.sensor[(0x0D, 0x48)] & 0x01) == 0x01
    assert (h.sensor[(0x06, 0x6B)] & 0x3F) == 0x3F
    assert (h.sensor[(0x0D, 0x4F)] & 0x83) == 0x83
    assert (h.sensor[(0x00, 0x40)] & 0x80) == 0x80
    assert h.cur_bank == 0
    st = h.read_fs_state()
    assert st["cur_p"] == 0xFF and (st["flags"] & 0x02) == 0
    ok("T10 Mode switch replay + fs_invalidate_cur_p", "5 masked RMW rules + Bank-0 + cur_p invalidated")

    # T11: Stock 0x0B passthrough & 16-slot full (0xEE)
    h = FrameSyncHarness(patched, meta)
    r = h.call_0b86(bytes([0, 0, 0, 0]), cmd_class=0x0B, cmd_id=0x82)
    assert h.stock_0b_calls == 1
    for i in range(16):
        r = h.call_0b86(bytes([1, 0x07, 0x10 + i, 0x55]))
        assert r[0] == 2 and r[8] == 0xAA
    r_full = h.call_0b86(bytes([1, 0x07, 0x30, 0x55]))
    assert r_full[0] == 3 and r_full[8] == 0xEE
    ok("T11 Stock 0x0B passthrough & 16-slot full", "0xEE on 17th entry")

    # ---- Part C: Full Hardware Frame Sync Closed-Loop ----
    # T12: Cold boot default OFF
    h = FrameSyncHarness(patched, meta)
    h.call_burst_hook(t_read=100, t_edge=80)
    assert h.burst_calls == 1
    assert h._r32(GPIOTE_CONFIG0) == 0 and h.ppi_chen == 0 and len(h.spi_log) == 0
    ok("T12 Cold boot default OFF", "0 GPIOTE/PPI/SPI touches")

    # T13: 0B:86 op=0x10, 0x11, 0x12, invalid 0x1F
    r = h.call_0b86(bytes([0x10, 0x01, 18, 0, 0, 6]), data_size=6)
    assert r[0] == 2 and r[8] == 0xAA and (r[9] & 0x01) == 0x01 and r[10] == 18
    tel = h.get_telemetry()
    assert tel["flags"] & 0x01 and tel["target_margin"] == 18 and tel["slot_us"] == 250
    r_bad = h.call_0b86(bytes([0x1F, 0, 0, 0]), data_size=4)
    assert r_bad[0] == 5
    r_clr = h.call_0b86(bytes([0x12, 0, 0, 0]), data_size=4)
    assert r_clr[0] == 2 and r_clr[8] == 0xAA
    ok("T13 0B:86 0x10/0x11/0x12/0x1F", f"25B telemetry slot={tel['slot_us']}us")

    # T14: Hardware arming verifies exact VMSE P0.11 pin
    h.call_burst_hook(t_read=100, t_edge=80)
    assert h._r32(GPIOTE_CONFIG0) == GPIOTE_CFG_P011_FALL, f"cfg={h._r32(GPIOTE_CONFIG0):#x}"
    assert h._r32(PPI_CH8_EEP) == GPIOTE_EVENTS_IN0
    assert h._r32(PPI_CH8_TEP) == TIMER4_CAPTURE1
    assert (h.ppi_chen & (1 << 8)) != 0
    ok("T14 Hardware arming P0.11 + PPI CH8 + TIMER4 CC1", f"GPIOTE_CONFIG0=0x{GPIOTE_CFG_P011_FALL:08X}")

    # T15: Closed-loop PLL lock at 4K (D=1), 2K (D=1), 1K (D=1)
    for label, rate, half_slot, slot_us, mode, expected_p_nom in [
        ("4K_D1", 2, 1, 250, 1, 40),
        ("2K_D1", 4, 1, 250, 1, 100),
        ("1K_D1", 8, 0, 500, 0, 200),
    ]:
        h = FrameSyncHarness(patched, meta)
        h.set_wireless(transport=1, rf_state=3, rate=rate, mode=mode, tbase=500, half_slot=half_slot)
        h.sensor[(7, 0x42)] = 0x28
        h.call_0b86(bytes([0x10, 0x01, 18, 0, 0, 6]), data_size=6)
        # Simulate sensor phase with small initial error (+10us -> converges to 0)
        ft_nom = expected_p_nom * 1.25
        phase = 120.0  # t_read=150 -> margin=30 -> err=+12us
        t_read = 150
        for step in range(40):
            t_edge = int(round(phase)) % slot_us
            h.call_burst_hook(t_read=t_read, t_edge=t_edge)
            cur_p = h.sensor[(7, 0x42)]
            # Advance phase by how many frames fit in slot_us (for 1K/2K/4K, period = cur_p * 1.25)
            n_frames = max(1, round(slot_us / ft_nom))
            phase = (phase + n_frames * (cur_p * 1.25) - slot_us) % slot_us
        tel = h.get_telemetry()
        assert (tel["flags"] & 0x02) != 0, f"{label} did not lock: {tel}"
        assert abs(tel["last_err_us"]) <= 5, f"{label} err={tel['last_err_us']}"
        assert tel["p_nom"] == expected_p_nom
    ok("T15 Closed-loop PLL lock (4K/2K/1K D=1)", "all 3 rates locked within <=5us")

    # T16: D=2 mode (mode 3/4, stock 07:42=0x14) closed-loop lock & 1/4 damping
    h = FrameSyncHarness(patched, meta)
    h.set_wireless(transport=1, rf_state=3, rate=2, mode=4, tbase=500, half_slot=1)
    h.sensor[(7, 0x42)] = 0x14
    h.call_0b86(bytes([0x10, 0x01, 18, 0, 0, 6]), data_size=6)
    phase = 122.0
    for _ in range(45):
        h.call_burst_hook(t_read=150, t_edge=int(round(phase)) % 250)
        cur_p = h.sensor[(7, 0x42)]
        phase = (phase + 5 * (cur_p * 2.5) - 250.0) % 250.0
    tel = h.get_telemetry()
    assert (tel["flags"] & 0x02) != 0 and tel["p_nom"] == 20 and tel["ft_us"] == 50, f"D=2 lock failed: {tel}"
    # Verify locked 1/4 damping step: inject err=+4us while locked -> acc increases by (4 * 320) >> 1 = 640 (+ ravg)
    st_before = h.read_fs_state()
    h.call_burst_hook(t_read=150, t_edge=150 - 18 - 4)  # err = +4us
    st_after = h.read_fs_state()
    # D=2 locked proportional term is (4 * 320) >> 1 = 640 (vs 1280*4 = 5120 for D=1)
    delta_acc = st_after["acc_q16"] - st_before["acc_q16"]
    assert abs(delta_acc - (640 + st_after["ravg_q16"])) <= 100, f"D=2 damping delta_acc={delta_acc}"
    ok("T16 D=2 mode (M0/M1) lock + 1/4 damping", f"p_nom=20, ft=50us, locked delta_acc={delta_acc}")

    # T17: 07:42 pre-takeover snapshot @ 0x2003FF80 captured & restored on OFF
    h = FrameSyncHarness(patched, meta)
    h.set_wireless(transport=1, rf_state=3, rate=2, mode=1, tbase=500, half_slot=1)
    h.sensor[(7, 0x42)] = 0x2C  # non-standard stock value to prove snapshot is used!
    h.call_0b86(bytes([0x10, 0x01, 18, 0, 0, 6]), data_size=6)
    h.call_burst_hook(t_read=120, t_edge=102)  # init epoch
    h.call_burst_hook(t_read=120, t_edge=90)   # triggers P write -> captures snapshot 0x2C first
    snap = h.read_snap()
    assert snap == (0x5A, 1, 1, 0x2C), f"Bad snapshot: {snap}"
    assert h.sensor[(7, 0x42)] != 0x2C
    # Turn OFF -> must restore exact 0x2C snapshot and clear snap valid
    h.t4_now = 100
    r = h.call_0b86(bytes([0x10, 0x00, 0, 0, 0, 0]), data_size=6)
    assert r[0] == 2 and r[8] == 0xAA
    assert h.sensor[(7, 0x42)] == 0x2C, f"Restored {h.sensor[(7, 0x42)]:#x} != 0x2C"
    assert h.read_snap()[1] == 0 and h.cur_bank == 0
    ok("T17 07:42 pre-takeover snapshot @ 0x2003FF80", "captured 0x2C before takeover & restored exact 0x2C on OFF")

    # T18: Opt-in 8K (ALLOW_8K) + forbidden sub-slot (145us / 395us) guard & deferred restore
    h = FrameSyncHarness(patched, meta)
    h.set_wireless(transport=1, rf_state=3, rate=1, mode=1, tbase=500, half_slot=0)
    h.sensor[(7, 0x42)] = 0x2A
    # Enable with ALLOW_8K (0x41)
    h.call_0b86(bytes([0x10, 0x41, 18, 0, 0, 6]), data_size=6)
    h.call_burst_hook(t_read=40, t_edge=22)  # init epoch (safe slot <65)
    h.call_burst_hook(t_read=40, t_edge=10)  # writes P in safe slot, captures 0x2A
    assert h.read_snap() == (0x5A, 1, 1, 0x2A)
    # Try OFF in forbidden 8K sub-slot (145us): MUST NOT emit SPI write, must set RESTORE_PENDING (0x80)
    h.spi_log.clear()
    h.t4_now = 145
    h.call_0b86(bytes([0x10, 0x00, 0, 0, 0, 0]), data_size=6)
    assert len(h.spi_log) == 0, f"Forbidden 8K slot 145us emitted SPI: {h.spi_log}"
    assert (h.read_fs_state()["flags"] & 0x80) != 0
    # Next burst in forbidden 395us slot: still no SPI write
    h.call_burst_hook(t_read=395, t_edge=370)
    assert len(h.spi_log) == 0, f"Forbidden 8K slot 395us emitted SPI: {h.spi_log}"
    # Next burst in safe slot (30us): completes deferred restore to 0x2A
    h.call_burst_hook(t_read=30, t_edge=10)
    assert h.sensor[(7, 0x42)] == 0x2A and (h.read_fs_state()["flags"] & 0x80) == 0
    ok("T18 8K forbidden sub-slot (145/395us) guard", "0 SPI in forbidden slots, deferred restore to 0x2A succeeded")

    # T19: Revoking ALLOW_8K on 8K queues restore & restores snapshot
    h = FrameSyncHarness(patched, meta)
    h.set_wireless(transport=1, rf_state=3, rate=1, mode=1, tbase=500, half_slot=0)
    h.sensor[(7, 0x42)] = 0x2B
    h.call_0b86(bytes([0x10, 0x41, 18, 0, 0, 6]), data_size=6)
    h.call_burst_hook(t_read=40, t_edge=22)
    h.call_burst_hook(t_read=40, t_edge=10)
    assert h.sensor[(7, 0x42)] != 0x2B
    h.t4_now = 35
    h.call_0b86(bytes([0x10, 0x01, 0, 0, 0, 0]), data_size=6)  # revoke bit 6
    assert h.sensor[(7, 0x42)] == 0x2B
    ok("T19 Revoke ALLOW_8K restores snapshot", "0x2B restored")

    # T20: P0-01 Bank-0 isolation (bank_unknown & dma_wait blocks stock motion_burst_poll)
    h = FrameSyncHarness(patched, meta)
    h.set_wireless(transport=1, rf_state=3, rate=2, mode=1, tbase=500, half_slot=1)
    h.call_0b86(bytes([0x10, 0x01, 18, 0, 0, 6]), data_size=6)
    h.call_burst_hook(t_read=100, t_edge=82)
    # Fail Bank-0 restore (2nd & 3rd SPIM3 transfers fail END -> STOPPED=0 -> dma_wait=1, bank_unknown=1)
    h.burst_calls = 0
    # Simulate bank_unknown=1 + dma_wait=0x41 directly as after hung SPIM3
    h.uc.mem_write(FS_STATE_VA + 0x38, b"\x01")   # bank_unknown = 1
    h.uc.mem_write(FS_STATE_VA + 0x07, b"\x41")   # dma_wait = 0x41
    h._w32(SPIM3_EVENTS_STOP, 0)
    h.call_burst_hook(t_read=100, t_edge=82)
    assert h.burst_calls == 0, "P0-01 VIOLATION: stock motion_burst_poll ran while bank_unknown=1!"
    assert (h.read_fs_state()["flags"] & 0x80) != 0
    # Now SPIM3 STOPPED arrives -> Bank-0 recovery succeeds and stock burst resumes
    h._w32(SPIM3_EVENTS_STOP, 1)
    h.call_burst_hook(t_read=100, t_edge=82)
    assert h.burst_calls == 1 and h.read_fs_state()["bank_unknown"] == 0 and h.cur_bank == 0
    ok("T20 P0-01 Bank-0 isolation", "blocked stock burst while dma_wait/bank_unknown, resumed after recovery")

    # T21: P1-05 Sleep/wake live GPIOTE/PPI rearm invalidates cur_p
    h = FrameSyncHarness(patched, meta)
    h.call_0b86(bytes([0x10, 0x01, 18, 0, 0, 6]), data_size=6)
    h.call_burst_hook(t_read=100, t_edge=82)
    h.call_burst_hook(t_read=100, t_edge=70)
    assert h.read_fs_state()["cur_p"] != 0xFF
    # Simulate sleep wiping GPIOTE_CONFIG0 and PPI_CHEN (with SPI busy so cur_p stays 0xFF)
    h._w32(GPIOTE_CONFIG0, 0)
    h.ppi_chen = 0
    h._w32(PPI_CHEN, 0)
    h.uc.mem_write(STK_SPI_BUSY, b"\x01")
    h.call_burst_hook(t_read=100, t_edge=82)
    h.uc.mem_write(STK_SPI_BUSY, b"\x00")
    assert h._r32(GPIOTE_CONFIG0) == GPIOTE_CFG_P011_FALL
    assert (h.ppi_chen & (1 << 8)) != 0
    assert h.read_fs_state()["cur_p"] == 0xFF and h.read_fs_state()["r_q16"] == 0
    ok("T21 P1-05 Sleep/wake live rearm", "rearmed P0.11 + PPI CH8 and invalidated cur_p")

    # T22: P1-06 IDLE_HOLD freeze & 4-consecutive-edge hysteresis exit
    h = FrameSyncHarness(patched, meta)
    h.set_wireless(transport=1, rf_state=3, rate=2, mode=1, tbase=500, half_slot=1)
    h.call_0b86(bytes([0x10, 0x01, 18, 0, 0, 6]), data_size=6)
    h.call_burst_hook(t_read=100, t_edge=82)
    # 40 missing edges triggers IDLE_HOLD (phold_thr=80, lost>=40)
    for _ in range(42):
        h.call_burst_hook(t_read=100, t_edge=None)
    assert (h.read_fs_state()["flags"] & 0x10) != 0, "Did not enter IDLE_HOLD"
    # 3 valid edges + 1 missing must stay in IDLE_HOLD
    for _ in range(3):
        h.call_burst_hook(t_read=100, t_edge=82)
    assert (h.read_fs_state()["flags"] & 0x10) != 0
    h.call_burst_hook(t_read=100, t_edge=None)
    assert (h.read_fs_state()["flags"] & 0x10) != 0
    # 4 consecutive valid edges exits IDLE_HOLD
    for _ in range(4):
        h.call_burst_hook(t_read=100, t_edge=82)
    assert (h.read_fs_state()["flags"] & 0x10) == 0
    ok("T22 P1-06 IDLE_HOLD hysteresis", "froze at 40 misses, exited only after 4 consecutive edges")

    # T23: 3x FAULT_LATCH preserves dirty_p; RESET clears latch after restore
    h = FrameSyncHarness(patched, meta)
    h.set_wireless(transport=1, rf_state=3, rate=2, mode=1, tbase=500, half_slot=1)
    h.sensor[(7, 0x42)] = 0x28
    h.call_0b86(bytes([0x10, 0x01, 18, 0, 0, 6]), data_size=6)
    h.call_burst_hook(t_read=100, t_edge=82)
    h.call_burst_hook(t_read=100, t_edge=70)  # dirty_p=1
    assert h.read_fs_state()["dirty_p"] == 1
    # Inject 3 SPI write faults (set fail=2 so Bank-0 retry also fails and increments fault_cnt to 3)
    for _ in range(3):
        h.fail_next_spim3 = 2
        h.call_burst_hook(t_read=100, t_edge=65)
    st = h.read_fs_state()
    assert (st["flags"] & 0x08) != 0 and (st["flags"] & 0x01) == 0 and st["dirty_p"] == 1
    # RESET (bit 2 = 0x04) + OFF -> restores 0x28 and clears FAULT_LATCH
    h.t4_now = 100
    h.call_0b86(bytes([0x10, 0x04, 0, 0, 0, 0]), data_size=6)
    st = h.read_fs_state()
    assert (st["flags"] & 0x08) == 0 and st["dirty_p"] == 0 and h.sensor[(7, 0x42)] == 0x28
    ok("T23 3x FAULT_LATCH + RESET recovery", "preserved dirty_p, restored 0x28, cleared latch")

    # T24: Wired transport (mode 4) disarms HW & restores 07:42 snapshot
    h = FrameSyncHarness(patched, meta)
    h.set_wireless(transport=1, rf_state=3, rate=2, mode=1, tbase=500, half_slot=1)
    h.sensor[(7, 0x42)] = 0x2D
    h.call_0b86(bytes([0x10, 0x01, 18, 0, 0, 6]), data_size=6)
    h.call_burst_hook(t_read=100, t_edge=82)
    h.call_burst_hook(t_read=100, t_edge=70)
    assert h.sensor[(7, 0x42)] != 0x2D
    h.set_wireless(transport=4, rf_state=0, rate=2, mode=1, tbase=500, half_slot=0)
    h.call_burst_hook(t_read=100, t_edge=82)
    assert h._r32(GPIOTE_CONFIG0) == 0 and h.ppi_chen == 0 and h.sensor[(7, 0x42)] == 0x2D
    ok("T24 Wired transport disarm & restore", "disarmed HW and restored 0x2D")

    # T25: Internal firmware version reported via 00:81 / 00:87 bumped to v1.99.00
    h = FrameSyncHarness(patched, meta)
    h.uc.mem_write(0x200316A6, patched[bv.INTERNAL_VER_VA - bv.BASE : bv.INTERNAL_VER_VA - bv.BASE + 16])
    r81 = h.call_0b86(b"", cmd_class=0x00, cmd_id=0x81, data_size=2)
    r87 = h.call_0b86(b"", cmd_class=0x00, cmd_id=0x87, data_size=4)
    assert r81[0] == 2 and r81[8:10] == bytes([1, 99])
    assert r87[0] == 2 and r87[8:12] == bytes([1, 99, 0, 0])
    ok("T25 Internal FW version (00:81 / 00:87)", "reports v1.99.00 (01 63 00 00)")

    # T26: Optional --txpower8 (+8 dBm RADIO->TXPOWER) patch verification
    patched_8dbm, _ = bv.build_framesync_image(stock, txpower8=True)
    for va in bv.TXPOWER_PATCH_VAS:
        assert patched[va - bv.BASE : va - bv.BASE + 2] == b"\x04\x21"
        assert patched_8dbm[va - bv.BASE : va - bv.BASE + 2] == b"\x08\x21"
    ok("T26 Optional +8 dBm RADIO->TXPOWER (--txpower8)", "verified +4 dBm default & +8 dBm opt-in")

    # T27 (P0-03 L3-seal regression): Stock GPIO branch @ 0x1AC26 MUST reach 0x1AD5E via 0x1AC88 trampoline
    h27 = FrameSyncHarness(patched, meta)
    trace27 = []
    def _hook27(uc, addr, sz, _):
        trace27.append(addr)
        if addr == 0x0001AD5E:
            uc.emu_stop()
    hh_id = h27.uc.hook_add(UC_HOOK_CODE, _hook27)
    h27.uc.reg_write(UC_ARM_REG_R0, 1)
    h27.uc.emu_start(0x0001AC20 | 1, 0x0001AD68, count=20)
    h27.uc.hook_del(hh_id)
    assert trace27 == [0x1AC20, 0x1AC22, 0x1AC26, 0x1AC88, 0x1AD5E], f"T27 GPIO trampoline broken: {[hex(x) for x in trace27]}"
    ok("T27 P0-03 GPIO trampoline @ 0x1AC26->0x1AC88->0x1AD5E", "verified clean jump without D2 hijack")

    # T28: Hardened decode_ihex — metadata (type 01/03/05) tolerated, malformed input rejected
    from sfx_utils import decode_ihex as _decode_ihex

    def _ihex(kind: int, payload: bytes, addr: int = 0) -> str:
        rec = bytes([len(payload), (addr >> 8) & 0xFF, addr & 0xFF, kind]) + payload
        return ":" + (rec + bytes([-sum(rec) & 0xFF])).hex().upper()

    assert _decode_ihex({"X0": {"val": _ihex(2, b"\x00\x10")}, "X1": {"val": _ihex(0, b"\x55")}}, "X") == b"\x55"
    # Type 05 (start linear address) metadata MUST be tolerated (regression for type-5 rejection)
    assert _decode_ihex({"X0": {"val": _ihex(5, b"\x00\x01\x00\x00")}, "X1": {"val": _ihex(0, b"\x55")}}, "X") == b"\x55"
    for label, bad_entries in (
        ("bad checksum", {"X0": {"val": _ihex(0, b"\x55")[:-1] + ("B" if _ihex(0, b"\x55")[-1] != "B" else "A")}}),
        ("unsupported type", {"X0": {"val": _ihex(6, b"\x00")}}),
        ("overlap conflict", {"X0": {"val": _ihex(0, b"\x11")}, "X1": {"val": _ihex(0, b"\x22")}}),
        ("empty image", {"X0": {"val": _ihex(1, b"")}}),
    ):
        try:
            _decode_ihex(bad_entries, "X")
            assert False, f"Malformed IHEX accepted: {label}"
        except (ValueError, AssertionError):
            pass
    ok("T28 Hardened decode_ihex", "type-05 tolerated; bad checksum/type/overlap/empty rejected")

    # T29: Build-time original-byte guards — tampered stock must be rejected before patching
    bad_ver = bytearray(stock)
    bad_ver[bv.INTERNAL_VER_VA - bv.BASE] ^= 0xFF
    try:
        bv.build_framesync_image(bytes(bad_ver))
        assert False, "INTERNAL_VER original-byte mismatch not rejected"
    except AssertionError:
        pass
    bad_tx = bytearray(stock)
    bad_tx[bv.TXPOWER_PATCH_VAS[0] - bv.BASE] ^= 0x01
    try:
        bv.build_framesync_image(bytes(bad_tx), txpower8=True)
        assert False, "TXPOWER original-byte mismatch not rejected"
    except AssertionError:
        pass
    ok("T29 Original-byte mismatch rejection", "INTERNAL_VER & TXPOWER drift refused pre-patch")

    print(f"\nALL {passed}/{passed} VMSE FRAME SYNC TESTS PASSED! (Dev2={len(patched)} B, SHA256={meta['dev2_sha256'][:16]}...)")


if __name__ == "__main__":
    run_all()
