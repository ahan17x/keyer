# Stage 3s (SEMANTICS 15.8, DECISIONS D-087): serializer mode 3, the SPI
# master, in lockstep with the model. test_ser's random scenarios rarely
# reach mode 3 (the rtl subagent counted none over ten seeds), so these
# programs pick it four times in five, with random MISO levels on ui[7:3].
# Mode 3 is outside SEMANTICS 17's constraint (constraint 5), so each test
# turns tb.v's comparison with the 0.6.1 tile off before the program runs.
# Adopted from the rtl subagent's out-of-tree check (174,000 busy cycles,
# 38,000 captures, all equal); each test also asserts that mode 3 was busy,
# captured bits and completed bytes, so it cannot pass vacuously.
import os
import random

import cocotb

import keyer_isa as isa
import ser_scenarios as S
from test import GL, asm, lineage_off, lockstep_firmware

FW = os.path.join(os.path.dirname(os.path.abspath(S.__file__)), "..", "fw")


class Stats:
    """Counts mode-3 activity in the model (drives nothing)."""

    def __init__(self):
        self.busy = self.caps = self.bytes = 0
        self._v = 0

    def on_cycle(self, m):
        s = m.ser
        if s.cfg & 3 == 3:
            if s.tx_state != 0:
                self.busy += 1
            if s.rx_pipe == 1:
                self.caps += 1
            if s.rx_valid and not self._v:
                self.bytes += 1
        self._v = s.rx_valid


class MisoNoise:
    """Random levels on ui[7:3] (MISO of every pair), held for random stretches."""

    def __init__(self, rng):
        self.r, self.hold, self.cur = rng, 0, 0

    def on_cycle(self, m):
        if self.hold:
            self.hold -= 1
        else:
            self.cur = self.r.randrange(256) & 0xF8
            self.hold = self.r.choice([0, 0, 0, 1, 2, 5, 20])
        m.ext_ui = self.cur


def spi_program(rng, n=120):
    """A random serializer program: SERCFG mostly of mode 3 (any CPOL, CPHA,
    bit order, pair, rxen), SETT of T = 1 to 4, sends, waits, receives,
    status reads, pin commands and short branches."""
    E = isa.encode

    def cfg():
        c = rng.randrange(256)
        if rng.random() < 0.8:
            c |= 3
        return c

    w = [E("LDI", rd=1, imm=rng.randrange(1, 5)), E("SETT", rs=1),
         E("LDI", rd=2, imm=cfg()), E("SERCFG", rs=2)]
    while len(w) < n:
        x = rng.random()
        r = rng.randrange(8)
        if x < 0.03:
            w += [E("LDI", rd=r, imm=cfg()), E("SERCFG", rs=r)]
        elif x < 0.05:
            w += [E("LDI", rd=1, imm=rng.randrange(1, 5)), E("SETT", rs=1)]
        elif x < 0.40:
            name = rng.choice(["SERTXT", "SERTXCT", "SERWTT", "SERRXT", "SERRXT"])
            ops = {} if name == "SERWTT" else ({"rd": r} if name == "SERRXT" else {"rs": r})
            w += [E("SETD", k=rng.randrange(0, 40)), E(name, **ops)]
        elif x < 0.50:
            w.append(E("SERST", rd=r))
        elif x < 0.62:
            w += [E("LDI", rd=r, imm=rng.randrange(256))]
        elif x < 0.72:
            w.append(E(rng.choice(["SET", "CLR", "OEN", "OEF", "OD", "PP"]), pin=rng.randrange(8)))
        elif x < 0.76:
            w.append(E("WAITD", k=rng.randrange(0, 3)))
        elif x < 0.80:
            w.append(E(rng.choice(["BEQ", "BNE", "BCS", "BCC"]), off=rng.choice([1, 2])))
        else:
            w += [E("SETD", k=rng.randrange(0, 40)), E("SERTXT", rs=r)]
    return w


def _off(dut):
    async def f(spi):
        lineage_off(dut)
    return f


@cocotb.test(skip=GL)
async def test_s3s_random_spi_lockstep(dut):
    """Two threads of random mode-3 programs, random MISO, 6000 cycles per seed."""
    total = Stats()
    for seed in (1, 2, 3, 4):
        rng = random.Random(seed)
        a = spi_program(rng)
        b = spi_program(rng)
        a.append(isa.encode("JMP", addr=0))
        base = len(a)
        b.append(isa.encode("JMP", addr=base))
        st = Stats()
        ls, _ = await lockstep_firmware(dut, a + b, 6000, models=[S.RandomLine(rng), MisoNoise(rng), st],
                                        run_mask=0b11, pc1=base, after_load=_off(dut), run_after=True)
        dut._log.info("seed %d: %d cycles, %d retired; mode-3 busy cycles %d, captures %d, bytes %d"
                      % (seed, ls.cycle, ls.retired, st.busy, st.caps, st.bytes))
        total.busy += st.busy
        total.caps += st.caps
        total.bytes += st.bytes
    assert total.busy > 1000 and total.caps > 100 and total.bytes > 10, vars(total)


@cocotb.test(skip=GL)
async def test_s3s_fw_spi_master(dut):
    """fw/spi_ser_master.s at T = 1, 2, 3: frames from the inbox, MISO noise."""
    src = open(os.path.join(FW, "spi_ser_master.s")).read()
    for T in (1, 2, 3):
        words, _ = asm(src, symbols={"SER_T": T})
        st = Stats()
        inbox = [5, 0xA5, 0x3C, 0xFF, 0x00, 0x81] + [1, 0x5A] + [3, 1, 2, 3]
        ls, _ = await lockstep_firmware(dut, words, 1500, models=[MisoNoise(random.Random(T)), st],
                                        inbox0=inbox, after_load=_off(dut), run_after=True)
        dut._log.info("fw T=%d: %d cycles, outbox %s; busy %d, bytes %d"
                      % (T, ls.cycle, list(ls.m.threads[0].outbox), st.busy, st.bytes))
        assert st.busy > 0 and st.bytes == 9, (T, st.busy, st.bytes)
