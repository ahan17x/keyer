"""cocotb helpers for the Keyer testbench: pad driver, SPI host master, and the
lockstep harness that runs the Python ISS cycle by cycle against the RTL.
"""

import cocotb
from cocotb.triggers import ClockCycles, ReadOnly, RisingEdge

import keyersim

R_CTRL, R_STAT, R_PC0, R_PC1, R_IMEM_ADDR, R_IMEM_DATA = 0, 1, 2, 3, 4, 5
R_INBOX0, R_OUTBOX0, R_INBOX1, R_OUTBOX1, R_LEVELS, R_PINMODE = 6, 7, 8, 9, 10, 11
R_IRQEN, R_PINS, R_FIFOCLR, R_ID, R_PINOUT = 12, 13, 14, 15, 16
R_CR_CTRL, R_CAP_CFG, R_CAP_BUF, R_REP_CFG, R_REP_BUF, R_CR_COUNT = 0x11, 0x12, 0x13, 0x14, 0x15, 0x16


def ival(sig):
    """int(signal) with X/Z mapped to -1 so comparisons fail loudly instead of crashing."""
    try:
        return int(sig.value)
    except ValueError:
        return -1


class Pads:
    """Owns tb.ui_in and tb.uio_ext. SPI bits (ui 0..2) and firmware input
    bits (ui 3..7) are set by different coroutines; both go through here."""

    def __init__(self, dut):
        self.dut = dut
        self.ui = 0x04          # CS_n idle high
        self.uio_ext = 0xFF     # pull-ups on every bidirectional pin
        self.flush()

    def flush(self):
        self.dut.ui_in.value = self.ui
        self.dut.uio_ext.value = self.uio_ext

    def set_spi(self, sck, mosi, csn):
        self.ui = (self.ui & 0xF8) | (sck & 1) | ((mosi & 1) << 1) | ((csn & 1) << 2)
        self.flush()

    def set_fw_inputs(self, ext_ui, ext_uio):
        self.ui = (self.ui & 0x07) | (ext_ui & 0xF8)
        self.uio_ext = ext_uio & 0xFF
        self.flush()


class SpiMaster:
    """Mode 0 master driving the host SPI pins. half = half SCK period in clk cycles."""

    def __init__(self, dut, pads, half=8):
        self.dut, self.pads, self.half = dut, pads, half
        self.log = []           # (cmd, data, rx) of every transaction (test/sigrok_dump.py)

    async def _byte(self, b, stale=False):
        """stale: the byte is an empty outbox's stale head (SEMANTICS 8), which
        before the outbox's first push is its power-up content (X in
        simulation, BUGS 123): an X bit reads as 0 instead of failing."""
        got = 0
        for i in range(7, -1, -1):
            self.pads.set_spi(0, (b >> i) & 1, 0)
            await ClockCycles(self.dut.clk, self.half)
            self.pads.set_spi(1, (b >> i) & 1, 0)
            miso = str(self.dut.uo_out.value)[-1]
            # ival() maps X to -1, and -1 & 1 would read an X as 1 unnoticed
            if stale and miso not in "01":
                miso = "0"
            assert miso in "01", "MISO is %s when the host samples it" % miso
            got = (got << 1) | int(miso)
            await ClockCycles(self.dut.clk, self.half)
        return got

    async def xfer(self, cmd, data, stale=False):
        """Send cmd then data bytes; returns the bytes clocked in during data."""
        self.pads.set_spi(0, 0, 0)
        await ClockCycles(self.dut.clk, self.half)
        await self._byte(cmd)
        rx = []
        for b in data:
            rx.append(await self._byte(b, stale))
        self.pads.set_spi(0, 0, 0)
        await ClockCycles(self.dut.clk, self.half)
        self.pads.set_spi(0, 0, 1)
        await ClockCycles(self.dut.clk, 2 * self.half)
        self.log.append((cmd, list(data), rx))
        return rx

    async def write(self, reg, data):
        await self.xfer(0x80 | reg, list(data))

    async def read(self, reg, n, stale=False):
        return await self.xfer(reg & 0x7F, [0] * n, stale)

    async def load_program(self, words, base=0):
        # byte 1 is bit 8 of the address (SEMANTICS 0.7); 0 below 256, as in 0.6.1
        await self.write(R_IMEM_ADDR, [base & 0xFF, (base >> 8) & 1])
        data = []
        for w in words:
            data += [w & 0xFF, (w >> 8) & 0xFF]
        await self.write(R_IMEM_DATA, data)

    async def run(self, mask):
        await self.write(R_CTRL, [mask & 0x3])

    async def set_pc(self, tid, pc):
        await self.write(R_PC0 + tid, [pc & 0xFF, (pc >> 8) & 1])

    async def levels(self):
        return await self.read(R_LEVELS, 4)

    async def drain_outbox(self, tid):
        lv = await self.levels()
        n = lv[1 + 2 * tid]
        return (await self.read(R_OUTBOX0 + 2 * tid, n)) if n else []

    # ---- capture and replay (docs/CAPTURE.md) ----
    @staticmethod
    def buf_bytes(base, length):
        """CAP_BUF / REP_BUF data bytes (SEMANTICS 10.3): byte 2 carries bit 8
        of base and length and is sent only when one of them needs it, so a
        buffer inside words 0 to 255 is the 0.6.1 two-byte write (17.2)."""
        data = [base & 0xFF, length & 0xFF]
        hi = ((base >> 8) & 1) | (((length >> 8) & 1) << 1)
        return data + [hi] if hi else data

    async def cap_config(self, group, mask, tpat, tmask, base, length):
        await self.write(R_CAP_CFG, [(group & 7) | ((mask & 0xF) << 4), (tpat & 0xF) | ((tmask & 0xF) << 4)])
        await self.write(R_CAP_BUF, self.buf_bytes(base, length))

    async def rep_config(self, group, mask, base, length):
        await self.write(R_REP_CFG, [(group & 7) | ((mask & 0xF) << 4)])
        await self.write(R_REP_BUF, self.buf_bytes(base, length))

    async def cr_ctrl(self, byte):
        await self.write(R_CR_CTRL, [byte & 0xFF])

    async def cr_status(self):
        return (await self.read(R_CR_CTRL, 1))[0]

    async def cr_count(self, n=2):
        """CR_COUNT: cap_w[7:0], rep_k[7:0] (n = 2, the 0.6.1 read), and with
        n = 3 the byte {rep_k[8], cap_w[8]} (SEMANTICS 10.4)."""
        return await self.read(R_CR_COUNT, n)

    async def read_entries(self, base, n):
        """Read n capture entries (16-bit words) from program memory."""
        await self.write(R_IMEM_ADDR, [base & 0xFF, (base >> 8) & 1])
        rb = await self.read(R_IMEM_DATA, 2 * n)
        return [rb[2 * i] | (rb[2 * i + 1] << 8) for i in range(n)]

    async def write_entries(self, base, entries):
        await self.load_program(entries, base=base)


async def reset(dut, pads, cycles=5):
    dut.ena.value = 1
    dut.rst_n.value = 0
    pads.flush()
    await ClockCycles(dut.clk, cycles)
    await RisingEdge(dut.clk)
    # no transaction in progress when reset is released (SEMANTICS 10.1)
    assert cycles >= 2 and pads.ui & 0x04, "CS_n must be high from two cycles before rst_n rises"
    dut.rst_n.value = 1          # cycle 0 begins now (cyc == 0, rst_n == 1)


CR_STATE = ("cap_armed", "cap_trig", "cap_done", "cap_ovf", "cap_last", "cap_prev", "cap_dt",
            "cap_n", "cap_w", "q_count", "rep_active", "rep_done", "rep_under", "rep_k", "rep_f",
            "rep_dt", "pf_count", "rep_n", "cap_group", "cap_mask", "cap_tpat", "cap_tmask",
            "cap_base", "cap_len", "rep_group", "rep_mask", "rep_base", "rep_len")


# SEMANTICS 13: every register of the serializer, compared every cycle
SER_STATE = ("cfg", "owner", "tx_hold", "tx_hold_c", "tx_full", "tx_state", "tx_sh", "tx_c", "tx_app",
             "tx_n", "tx_half", "tx_bit", "tx_ones", "tx_line", "crc_m", "crc5", "rx_state", "rx_sh",
             "rx_n", "rx_ones", "rx_psym", "rx_last", "rx_cnt", "rx_w", "rx_first", "rx_hold",
             "rx_valid", "rx_end", "rx_ovr", "rx_serr", "rx_ferr", "rx_c5ok", "rx_cok", "rx_drop",
             "rx_pend", "rx_pipe", "rx_lr")
# keyer-s0's serializer (a 256-word tile of the hybrid, SEMANTICS 19) has no
# SPI master mode (15.8) and no stage 3b (15.9): those are in the 512-word
# tile only, so no rx_pend, rx_pipe or rx_lr (BUGS 121).
SER_STATE_S0 = SER_STATE[:-3]

# SEMANTICS 15.10 (0.13, D-093): the CRC unit of a 512-word tile, RTL
# u_crc.crc_r and u_crc.crc_p (keyer_crc in keyer_tile); keyer-s0's tile has
# none. Until the 0.13 model is merged the comparison runs only when the
# model exposes the two registers (crc_model below): as m.crc.crc_r, or
# m.ser.crc_r, or m.crc_r. After the merge the guard goes: compare them
# unconditionally in a 512-word tile, as rx_lr was after the 0.12 model.
CRC_STATE = ("crc_r", "crc_p")


def crc_model(m):
    """The model object holding crc_r and crc_p, or None (the guard above)."""
    for o in (getattr(m, "crc", None), getattr(m, "ser", None), m):
        if o is not None and all(hasattr(o, n) for n in CRC_STATE):
            return o
    return None


class Lockstep:
    """Runs the ISS one cycle per RTL cycle and compares.

    Must be started right after reset() so that both begin at cycle 0.
    Every host-side effect visible at the RTL host interface (program memory
    writes, run/stop, PC writes, FIFO pushes/pops, pin mode, FIFO clears, soft
    resets, IRQEN) is mirrored into the ISS on the same cycle, so the two
    machines see identical inputs. Protocol models (tools/protomodels.py) run against
    the ISS, and their external pin levels are applied to the RTL pads.
    """

    def __init__(self, dut, pads, models=(), check_regs=True, tile=0, m=None):
        self.dut, self.pads, self.models = dut, pads, list(models)
        self.m = keyersim.Machine(trace=False) if m is None else m
        self.cycle = 0
        self.check_regs = check_regs
        self.retired = 0
        self.mismatches = []
        u = getattr(dut.user_project, "tile%d" % tile).u_tile
        self.tile_uo = u.uo_out
        self.core, self.host, self.pins, self.cr = u.u_core, u.u_host, u.u_pins, u.u_cr
        self.ser = u.u_ser
        # A 256-word tile of the hybrid (SEMANTICS 19, D-085) is keyer-s0's
        # tile: its host (keyer_s0_host) has no pc_hi or buf_idx, and its model
        # (tools/keyersim_s0.py) keyer-s0's host API, which takes PC writes as
        # one byte and CAP_BUF / REP_BUF as one 16-bit word.
        self.legacy = getattr(self.m, "mem_words", 512) == 256
        self.ser_state = SER_STATE_S0 if self.legacy else SER_STATE
        # the CRC unit (15.10): 512-word tiles only, and only while the model
        # has it (CRC_STATE)
        self.crc_m = None if self.legacy else crc_model(self.m)
        self.crc = u.u_crc if self.crc_m is not None else None
        self.regs_ok = True
        try:
            _ = self.core.regs[0].value
        except Exception:
            self.regs_ok = False

    def _fail(self, what, exp, got):
        msg = "cycle %d: %s: ISS=%s RTL=%s" % (self.cycle, what, exp, got)
        self.mismatches.append(msg)
        raise AssertionError(msg)

    def sync_irq_en(self):
        """IRQEN (0x0C) is a host register with no write pulse: the RTL
        host writes irq_en itself at the end of the write cycle. The model
        takes the RTL's register at the start of every cycle, which is the
        same mirror as the pulses below (a write landing at the end of
        cycle c is seen by both in cycle c + 1). Before BUGS 99 it was not
        mirrored, the model's IRQ stayed 0 and no lockstep compared it."""
        self.m.irq_en = ival(self.host.irq_en)

    def _check_state(self):
        m, c, p = self.m, self.core, self.pins
        irq = str(self.tile_uo.value)[-2]               # the tile's uo[1] (bit 0, MISO, may be X)
        if irq != str(m.irq()):
            self._fail("irq (uo[1])", m.irq(), irq)
        # state during this cycle == ISS state after the previous step
        if ival(p.uio_out) != m.uio_out:
            self._fail("uio_out", "%02X" % m.uio_out, "%02X" % ival(p.uio_out))
        if ival(p.uio_oe) != m.uio_oe:
            self._fail("uio_oe", "%02X" % m.uio_oe, "%02X" % ival(p.uio_oe))
        if ival(p.uo_out) != m.uo_out:
            self._fail("uo_out", "%02X" % m.uo_out, "%02X" % ival(p.uo_out))
        if ival(p.od_mask) != m.od_mask:
            self._fail("od_mask", "%02X" % m.od_mask, "%02X" % ival(p.od_mask))
        run = ival(c.running)
        exp_run = (m.threads[0].running | (m.threads[1].running << 1))
        if run != exp_run:
            self._fail("running", exp_run, run)
        cr, r = m.cr, self.cr
        for name in CR_STATE:
            if ival(getattr(r, name)) != getattr(cr, name):
                self._fail("cr.%s" % name, getattr(cr, name), ival(getattr(r, name)))
        sm, sr = m.ser, self.ser
        for name in self.ser_state:
            if ival(getattr(sr, name)) != int(getattr(sm, name)):
                self._fail("ser.%s" % name, int(getattr(sm, name)), ival(getattr(sr, name)))
        if self.crc is not None:
            for name in CRC_STATE:
                if ival(getattr(self.crc, name)) != int(getattr(self.crc_m, name)):
                    self._fail("crc.%s" % name, "%08X" % int(getattr(self.crc_m, name)),
                               "%08X" % ival(getattr(self.crc, name)))
        for t in (0, 1):
            th = m.threads[t]
            if ival(c.pc[t]) != th.pc:
                self._fail("pc[%d]" % t, "%02X" % th.pc, "%02X" % ival(c.pc[t]))
            if ival(c.period[t]) != th.period:
                self._fail("period[%d]" % t, th.period, ival(c.period[t]))
            if ival(c.prescale[t]) != th.prescale:
                self._fail("prescale[%d]" % t, th.prescale, ival(c.prescale[t]))
            if ival(c.now[t]) != th.now:
                self._fail("now[%d]" % t, th.now, ival(c.now[t]))
            if ival(c.deadline[t]) != th.deadline:
                self._fail("deadline[%d]" % t, th.deadline, ival(c.deadline[t]))

    def _check_regs(self, tid):
        th = self.m.threads[tid]
        c = self.core
        if ival(c.fz[tid]) != th.z or ival(c.fc[tid]) != th.c:
            self._fail("flags T%d" % tid, (th.z, th.c), (ival(c.fz[tid]), ival(c.fc[tid])))
        if ival(c.lr[tid]) != th.lr:
            self._fail("lr T%d" % tid, th.lr, ival(c.lr[tid]))
        if self.regs_ok:
            for r in range(8):
                v = ival(c.regs[tid * 8 + r])
                if v != th.regs[r]:
                    self._fail("T%d r%d" % (tid, r), "%04X" % th.regs[r], "%04X" % v)

    async def run(self, cycles, until=None):
        """Run `cycles` cycles (or until until(self) is true). Call right after reset()."""
        dut, m = self.dut, self.m
        pending = None                      # thread whose write-back to check next cycle
        for _ in range(cycles):
            # 1. models decide this cycle's external levels from the ISS state
            for mod in self.models:
                mod.on_cycle(m)
            self.pads.set_fw_inputs(m.ext_ui, m.ext_uio)
            await ReadOnly()
            # 2. the ISS takes exactly the RTL's inputs for this cycle
            m.ext_ui = ival(dut.ui_in)
            m.ext_uio = ival(dut.uio_ext)
            # 3. compare registered state (ISS post-step of the previous cycle)
            self.sync_irq_en()
            self._check_state()
            if pending is not None and self.check_regs:
                self._check_regs(pending)
                pending = None
            exec_ = ival(self.core.exec)
            commit = ival(self.core.commit)
            tid = ival(self.core.tid)
            pc = ival(self.core.pc_cur)
            ir = ival(self.core.ir)
            host_snapshot = self._snapshot_host()
            # 4. step the ISS for this cycle and compare the execution record
            t = m.threads[tid]
            exp_pc = t.pc
            # the word as it is during this cycle: a capture write landing at
            # the end of the cycle does not change what the slot executes
            # (SEMANTICS 2.1, 14.4; BUGS 45)
            exp_ir = m.imem[exp_pc]
            m.host_port_busy = bool(host_snapshot["imem_we"] or host_snapshot["imem_re"])
            done = m.step()
            exp_exec = 1 if m.executed else 0
            if exec_ != exp_exec:
                self._fail("exec T%d pc=%02X" % (tid, exp_pc), exp_exec, exec_)
            if exec_:
                if pc != exp_pc:
                    self._fail("pc_cur T%d" % tid, "%02X" % exp_pc, "%02X" % pc)
                if ir != exp_ir:
                    self._fail("ir T%d pc=%02X" % (tid, exp_pc), "%04X" % exp_ir, "%04X" % ir)
                if commit != (1 if done else 0):
                    self._fail("commit T%d pc=%02X ir=%04X" % (tid, exp_pc, ir), int(done), commit)
                if commit:
                    self.retired += 1
                    pending = tid
            # 5. mirror the host's effects of this cycle (they land at its end)
            self._apply_host(host_snapshot)
            await RisingEdge(dut.clk)
            self.cycle += 1
            if until and until(self):
                return

    def _snapshot_host(self):
        h = self.host
        return dict(imem_we=ival(h.imem_we), imem_re=ival(h.imem_re), imem_addr=ival(h.imem_addr),
                    imem_wdata=ival(h.imem_wdata), run_we=ival(h.run_we),
                    cr_ctrl_we=ival(h.cr_ctrl_we), cr_ctrl_val=ival(h.cr_ctrl_val),
                    cap_cfg_we=ival(h.cap_cfg_we), cap_cfg_val=ival(h.cap_cfg_val),
                    cap_buf_we=ival(h.cap_buf_we), cap_buf_val=ival(h.cap_buf_val),
                    rep_cfg_we=ival(h.rep_cfg_we), rep_cfg_val=ival(h.rep_cfg_val),
                    rep_buf_we=ival(h.rep_buf_we), rep_buf_val=ival(h.rep_buf_val),
                    run_val=ival(h.run_val), rst_pulse=ival(h.rst_pulse),
                    pc_we=ival(h.pc_we), pc_val=ival(h.pc_val),
                    pc_hi=0 if self.legacy else ival(h.pc_hi),
                    buf_idx=0 if self.legacy else ival(h.buf_idx),
                    inbox_push=ival(h.inbox_push), inbox_wdata=ival(h.inbox_wdata),
                    outbox_pop=ival(h.outbox_pop), pinmode_we=ival(h.pinmode_we),
                    pinmode_val=ival(h.pinmode_val), fifo_clr=ival(h.fifo_clr))

    def _apply_host(self, s):
        m = self.m
        if s["imem_we"]:
            m.imem[s["imem_addr"] & (0xFF if self.legacy else 0x1FF)] = s["imem_wdata"]
        if s["run_we"]:
            for t in (0, 1):
                m.host_run(t, bool(s["run_val"] & (1 << t)))
        for t in (0, 1):
            if s["rst_pulse"] & (1 << t):
                m.threads[t].soft_reset()
            if s["pc_we"] & (1 << t):
                # byte 0: PC <= {0, byte}; byte 1 (pc_hi): PC[8] <= bit 0 (SEMANTICS
                # 10.3), through the model's byte method (docs/spec-questions.md
                # Q31). The model ignores it while the thread runs, as the RTL does.
                if self.legacy:
                    m.host_set_pc(t, s["pc_val"])
                else:
                    m.host_pc_byte(t, 1 if s["pc_hi"] else 0, s["pc_val"])
            if s["inbox_push"] & (1 << t):
                m.host_inbox_push(t, s["inbox_wdata"])
            if s["outbox_pop"] & (1 << t):
                m.host_outbox_pop(t)
        if s["pinmode_we"]:
            m.host_pinmode(s["pinmode_val"])
        if s["fifo_clr"]:
            m.host_fifo_clear(s["fifo_clr"])
        if s["cap_cfg_we"]:
            m.host_cap_cfg(s["cap_cfg_val"])
        # CAP_BUF / REP_BUF (SEMANTICS 0.7, 10.3): one pulse per data byte 0 to
        # 2 with its index, mirrored through the model's byte methods
        # (spec-questions Q31; section 13 names only host_cap_buf(word))
        if s["cap_buf_we"]:
            if self.legacy:
                m.host_cap_buf(s["cap_buf_val"])
            else:
                m.host_cap_buf_byte(s["buf_idx"], s["cap_buf_val"])
        if s["rep_cfg_we"]:
            m.host_rep_cfg(s["rep_cfg_val"])
        if s["rep_buf_we"]:
            if self.legacy:
                m.host_rep_buf(s["rep_buf_val"])
            else:
                m.host_rep_buf_byte(s["buf_idx"], s["rep_buf_val"])
        if s["cr_ctrl_we"]:
            m.host_cr_ctrl(s["cr_ctrl_val"])

