# Stage 3a (SEMANTICS 0.13 section 15.10, DECISIONS D-093) in lockstep with
# the model: the CRC unit's eight instructions (CRCB, CRC1, CRCWL, CRCWH,
# CRCPL, CRCPH, CRCRL, CRCRH) from both threads, mixed with SERCFG (which
# must not touch the unit), the serializer, ALU work and branches on the Z
# the reads write; and the firmware port fw/usb_power_delivery_crc.s. The
# lockstep compares crc_r and crc_p every cycle (keyer_tb SER_STATE). The
# CRC unit is outside SEMANTICS 17's constraint (8), so each test turns
# tb.v's comparison with the 0.6.1 tile off before the program runs. Each
# test asserts that the unit was used, so it cannot pass vacuously.
import os
import random
import zlib

import cocotb

import keyer_isa as isa
import ser_scenarios as S
from test import GL, asm, lineage_off, lockstep_firmware

FW = os.path.join(os.path.dirname(os.path.abspath(S.__file__)), "..", "fw")

CRC_W = ("CRCB", "CRC1", "CRCWL", "CRCWH", "CRCPL", "CRCPH")
CRC_R = ("CRCRL", "CRCRH")


class Stats:
    """Counts the unit's changes in the model (drives nothing)."""

    def __init__(self):
        self.r_changes = self.p_changes = 0
        self._r = self._p = 0

    def on_cycle(self, m):
        s = m.ser
        if s.crc_r != self._r:
            self.r_changes += 1
        if s.crc_p != self._p:
            self.p_changes += 1
        self._r, self._p = s.crc_r, s.crc_p


def a_program(rng, n=110):
    """A random program: the unit's writes and reads with random registers,
    LDI of random values, ALU ops, SERCFG of any value (the unit keeps its
    state), serializer sends that may block (with a timeout), waits and
    short branches on Z and C."""
    E = isa.encode
    w = []
    for name in ("CRCPL", "CRCPH", "CRCWL", "CRCWH"):
        r = rng.randrange(8)
        w += [E("LDI", rd=r, imm=rng.randrange(256)), E("LDIH", rd=r, imm=rng.randrange(256)), E(name, rs=r)]
    while len(w) < n:
        x = rng.random()
        r = rng.randrange(8)
        if x < 0.30:
            w.append(E(rng.choice(CRC_W[:2] * 3 + CRC_W[2:]), rs=r))
        elif x < 0.45:
            w.append(E(rng.choice(CRC_R), rd=r))
        elif x < 0.60:
            w += [E("LDI", rd=r, imm=rng.randrange(256))]
        elif x < 0.66:
            w += [E("LDIH", rd=r, imm=rng.randrange(256))]
        elif x < 0.74:
            w.append(E(rng.choice(["ADD", "XOR", "SUB", "AND", "OR"]), rd=r, rs=rng.randrange(8)))
        elif x < 0.78:
            w += [E("LDI", rd=r, imm=rng.randrange(256)), E("SERCFG", rs=r)]
        elif x < 0.81:
            w += [E("LDI", rd=1, imm=rng.choice([1, 2, 3])), E("SETT", rs=1)]
        elif x < 0.85:
            w += [E("SETD", k=rng.randrange(0, 20)), E("SERTXT", rs=r)]
        elif x < 0.88:
            w.append(E("WAITD", k=rng.randrange(0, 3)))
        elif x < 0.95:
            w.append(E(rng.choice(["BEQ", "BNE", "BCS", "BCC"]), off=rng.choice([1, 2])))
        else:
            w.append(E(rng.choice(["SERST", "RDS"]), rd=r))
    return w


@cocotb.test(skip=GL)
async def test_s3a_random_crc_lockstep(dut):
    """Random CRC programs on both threads (the unit is shared), 3000
    cycles per seed, six seeds."""
    total = Stats()
    for seed in range(1, 7):
        rng = random.Random(300 + seed)
        a = a_program(rng)
        b = a_program(rng)
        a += [isa.encode("JMP", addr=0)] * 3      # a short branch may skip one JMP
        base = len(a)
        b += [isa.encode("JMP", addr=base)] * 3
        assert base + len(b) <= 512

        async def off(spi):
            lineage_off(dut)
        st = Stats()
        ls, _ = await lockstep_firmware(dut, a + b, 3000, models=[st], run_mask=0b11, pc1=base,
                                        after_load=off, run_after=True)
        dut._log.info("seed %d: %d cycles, %d retired; crc_r changed %d times, crc_p %d"
                      % (seed, ls.cycle, ls.retired, st.r_changes, st.p_changes))
        total.r_changes += st.r_changes
        total.p_changes += st.p_changes
    assert total.r_changes > 300 and total.p_changes > 30, vars(total)


class PullUp:
    """The CC wire's pull-up and a silent partner: uio4 reads high unless driven."""

    def on_cycle(self, m):
        m.ext_uio = 0xFF


@cocotb.test(skip=GL)
async def test_s3a_fw_usb_power_delivery_crc(dut):
    """fw/usb_power_delivery_crc.s at CLK_HZ = 6 MHz (a 10-cycle half bit, so
    a frame is about 3000 cycles): one message is sent with its CRC-32 from
    the unit, and with no partner the port reports 0x01 after its deadline.
    The unit's register then holds the CRC of the two header bytes before
    the final inversion."""
    with open(os.path.join(FW, "usb_power_delivery_crc.s")) as f:
        words, _ = asm(f.read(), symbols={"CLK_HZ": 6_000_000})
    hdr = [0x41, 0x02]                          # header, low byte first; NDO 0, bit 15 = 0

    async def off(spi):
        lineage_off(dut)
    st = Stats()
    ls, _ = await lockstep_firmware(dut, words, 10500, models=[PullUp(), st], inbox0=hdr,
                                    after_load=off, run_after=True)
    out = list(ls.m.threads[0].outbox)
    want = zlib.crc32(bytes(hdr)) ^ 0xFFFFFFFF
    dut._log.info("PD port: %d cycles, outbox %s, crc_r %08x (want %08x), crc_p %08x"
                  % (ls.cycle, out, ls.m.ser.crc_r, want, ls.m.ser.crc_p))
    assert ls.m.ser.crc_p == 0xEDB88320
    assert ls.m.ser.crc_r == want
    assert out == [1]
