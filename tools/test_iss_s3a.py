"""pytest for stage 3a of the golden model: the CRC unit of SEMANTICS 0.13
section 15.10 (DECISIONS D-093), in a 512-word tile; a 256-word tile
(section 19) is keyer-s0's and has none of it.

Written from docs/SEMANTICS.md (15.10 with 2, 3, 9, 12, 15.1, 15.2, 17 and
19), not from the model's code. The model exposes the unit's state as
`Machine.ser.crc_r` and `Machine.ser.crc_p` (32-bit integers).

  State: crc_r[31:0], crc_p[31:0], 0 after rst_n; untouched by a thread's
  soft reset, a host RUN write, HALT, STOP and SERCFG.
  cstep(r, b): fb = r[0] ^ b; r' = r >> 1; if fb: r' ^= crc_p.
  CRCB rs: eight csteps with rs[0], rs[1], ... rs[7]. CRC1 rs: one with rs[0].
  CRCWL / CRCWH / CRCPL / CRCPH rs: a 16-bit half of crc_r or crc_p = rs.
  CRCRL / CRCRH rd: rd = a half of crc_r, Z = (that half = 0).
  Each completes in its slot, ignores the timeout bit, leaves C alone; only
  the two reads write Z.

The known-answer tests compare the unit against references written here: a
plain bitwise shift-left register in the textbook (Williams) form, with
input and output reflection, and Python's binascii.crc32 for IEEE CRC-32.
The CRC parameters of the named CRCs (1-Wire's CRC-8: x^8 + x^5 + x^4 + 1,
reflected 0x8C, initial 0; CRC-16/ARC: 0x8005 reflected, initial 0; SD's
CRC7: x^7 + x^3 + 1, initial 0; CRC16-XMODEM: 0x1021, initial 0) are from
memory and unverified (CLAUDE.md, docs/FACTS.md); no test depends on them
being the standard's: each checks the unit against the reference with the
same parameters, run the way 15.10's "Use" paragraph says. CRC-32's are
checked against binascii, and its residual against 15.1's RES_M.

Run: python3 -m pytest tools/ -q
"""

import binascii
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import keyer_isa as isa  # noqa: E402
import keyerasm  # noqa: E402
import keyersim  # noqa: E402
from keyersim import Machine  # noqa: E402

M32 = 0xFFFFFFFF
TBIT = 1 << isa.FIELDS[0xE]["t"][0]          # the XFER timeout bit
CRC_NAMES = ("CRCB", "CRC1", "CRCWL", "CRCWH", "CRCPL", "CRCPH", "CRCRL", "CRCRH")


# ---------------------------------------------------------------- references

def cstep(r, b, p):
    """15.10's step, written out."""
    fb = (r & 1) ^ (b & 1)
    r >>= 1
    if fb:
        r ^= p
    return r & M32


def refl(x, n):
    """refl_N(x): the N-bit bit reversal."""
    return int(format(x & ((1 << n) - 1), "0%db" % n)[::-1], 2)


def crc_shift_left(data, width, poly, init, refin=False, refout=False, xorout=0):
    """A straightforward MSB-first CRC: the register shifts left, the
    generator (without its x^N term) is XORed in when the bit shifted out,
    XORed with the message bit, is 1. refin feeds each byte LSB first."""
    top, mask = 1 << (width - 1), (1 << width) - 1
    r = init & mask
    for byte in data:
        for i in (range(8) if refin else range(7, -1, -1)):
            fb = bool(r & top) ^ ((byte >> i) & 1)
            r = (r << 1) & mask
            if fb:
                r ^= poly
    if refout:
        r = refl(r, width)
    return r ^ xorout


def crc_shift_left_bits(bits, width, poly, init):
    """The same register fed one bit at a time, in order."""
    top, mask = 1 << (width - 1), (1 << width) - 1
    r = init & mask
    for b in bits:
        fb = bool(r & top) ^ (b & 1)
        r = (r << 1) & mask
        if fb:
            r ^= poly
    return r


# ---------------------------------------------------------------- harness

def asm(src):
    words, syms, _ = keyerasm.assemble(src)
    words = keyerasm.to_list(words)
    used = max([i for i, w in enumerate(words) if w] + [0]) + 1
    return words[:used], syms


def ld(r, v):
    """Instructions that set register r to the 16-bit v."""
    return "ldi r%d, 0x%02X\nldih r%d, 0x%02X\n" % (r, v & 0xFF, r, (v >> 8) & 0xFF)


def setup(poly, init, r=0):
    """crc_p = poly, crc_r = init, through register r."""
    return (ld(r, poly & 0xFFFF) + "crcpl r%d\n" % r + ld(r, poly >> 16) + "crcph r%d\n" % r
            + ld(r, init & 0xFFFF) + "crcwl r%d\n" % r + ld(r, init >> 16) + "crcwh r%d\n" % r)


def start(src, t1=None, cls=Machine, trace=True):
    m = cls(trace=trace)
    words, syms = asm(src)
    m.load(words)
    m.host_run(0, True)
    if t1 is not None:
        m.host_set_pc(1, syms[t1])
        m.host_run(1, True)
    return m, syms


def finish(m, feed=(), limit=200000):
    """Step until both threads have stopped, pushing `feed` into thread 0's
    inbox as room allows."""
    feed = list(feed)
    while m.threads[0].running or m.threads[1].running:
        assert m.cycle < limit, "the program did not halt"
        m.step()
        while feed and m.host_inbox_push(0, feed[0]):
            feed.pop(0)
    assert not feed
    return m


def unit(src, feed=(), **kw):
    m, _ = start(src, **kw)
    return finish(m, feed)


def stream(n, msb=False, bitwise=False):
    """Thread 0 takes n bytes (1 to 255) from its inbox and feeds each to the
    unit: CRCB, or with msb REV8 then CRCB; or, with bitwise, eight CRC1
    from bit 7 down (msb) or bit 0 up. Ends with r2 = crc_r[15:0],
    r3 = crc_r[31:16]."""
    assert 1 <= n <= 255
    if bitwise:
        body = "".join(("mov r4, r1\n" + "shr r4\n" * (7 - i if msb else i) + "crc1 r4\n") for i in range(8))
        loop = "loop: pop r1\n" + body + "dec r6\nbne loop\n"
    else:
        loop = "loop: pop r1\n" + ("rev8 r1\n" if msb else "") + "crcb r1\ndjnz r6, loop\n"
    return "ldi r6, %d\n" % n + loop + "crcrl r2\ncrcrh r3\nhalt\n"


def run_crc(data, poly, init, msb=False, bitwise=False):
    """crc_r after the unit has taken `data` (any length) from crc_p = poly,
    crc_r = init, read back through CRCRL and CRCRH."""
    data = list(data)
    src = setup(poly, init)
    chunks = [data[i:i + 255] for i in range(0, len(data), 255)]
    for k, ch in enumerate(chunks):
        src += stream(len(ch), msb, bitwise).replace("loop", "loop%d" % k).replace("halt\n", "")
    src += "crcrl r2\ncrcrh r3\nhalt\n"
    m = unit(src, data)
    t = m.threads[0]
    got = t.regs[2] | t.regs[3] << 16
    assert got == m.ser.crc_r and m.ser.crc_p == poly
    return got


# ---------------------------------------------------------------- state, reset

def test_reset_values_are_zero():
    m = Machine()
    assert (m.ser.crc_r, m.ser.crc_p) == (0, 0)
    m = unit(setup(0x12345678, 0x9ABCDEF0) + "halt\n")
    assert (m.ser.crc_p, m.ser.crc_r) == (0x12345678, 0x9ABCDEF0)
    m.reset()                                                   # rst_n (3.1)
    assert (m.ser.crc_r, m.ser.crc_p) == (0, 0)


def test_the_state_is_named_in_the_serializer_object_and_registered():
    m = Machine()
    for name in ("crc_r", "crc_p"):
        assert isinstance(getattr(m.ser, name), int)
    # the write lands at the end of the slot: during that cycle the old value
    m, _ = start(ld(0, 0xBEEF) + "crcwl r0\nhalt\n")
    seen = {}
    while m.threads[0].running:
        seen[m.cycle] = m.ser.crc_r                            # during cycle c
        m.step()
    seen[m.cycle] = m.ser.crc_r
    c = next(r.cycle for r in m.trace if r.word == isa.encode("CRCWL", rs=0))
    assert seen[c] == 0 and seen[c + 1] == 0xBEEF == m.ser.crc_r


def test_writes_change_only_their_half():
    rng = random.Random(1)
    for _ in range(20):
        p0, r0 = rng.getrandbits(32), rng.getrandbits(32)
        a, b, c, d = (rng.getrandbits(16) for _ in range(4))
        m = unit(setup(p0, r0) + ld(1, a) + "crcwl r1\n" + "halt\n")
        assert (m.ser.crc_r, m.ser.crc_p) == ((r0 & 0xFFFF0000) | a, p0)
        m = unit(setup(p0, r0) + ld(1, b) + "crcwh r1\n" + "halt\n")
        assert (m.ser.crc_r, m.ser.crc_p) == ((r0 & 0xFFFF) | b << 16, p0)
        m = unit(setup(p0, r0) + ld(1, c) + "crcpl r1\n" + "halt\n")
        assert (m.ser.crc_r, m.ser.crc_p) == (r0, (p0 & 0xFFFF0000) | c)
        m = unit(setup(p0, r0) + ld(1, d) + "crcph r1\n" + "halt\n")
        assert (m.ser.crc_r, m.ser.crc_p) == (r0, (p0 & 0xFFFF) | d << 16)


@pytest.mark.parametrize("c", [0, 1])
def test_reads_set_z_and_leave_c(c):
    """CRCRL / CRCRH: rd = the half, Z = (half = 0), C unchanged; the six
    others change neither flag (Z set up with CMP, C with SETC / CLC)."""
    fl = "setc\n" if c else "clc\n"
    for r, lo_z, hi_z in ((0x00000000, 1, 1), (0x00010000, 1, 0), (0x00000001, 0, 1),
                          (0xFFFFFFFF, 0, 0), (0x80000000, 1, 0), (0x00008000, 0, 1)):
        m = unit(setup(0, r) + "ldi r5, 1\ncmp r5, r5\n" + fl
                 + "crcrl r2\ncrcrh r3\nhalt\n")                   # the last read decides Z
        t = m.threads[0]
        assert (t.regs[2], t.regs[3]) == (r & 0xFFFF, r >> 16)
        assert (t.z, t.c) == (hi_z, c)
        m = unit(setup(0, r) + fl + "crcrh r3\ncrcrl r2\nhalt\n")
        assert (m.threads[0].z, m.threads[0].c) == (lo_z, c)
    for name in ("CRCB", "CRC1", "CRCWL", "CRCWH", "CRCPL", "CRCPH"):
        for z in (0, 1):
            pre = "ldi r5, 1\ncmpi r5, %d\n" % (1 if z else 0) + fl
            m = unit(setup(0xEDB88320, 0x1234) + "ldi r1, 0xA5\n" + pre + name.lower() + " r1\nhalt\n")
            assert (m.threads[0].z, m.threads[0].c) == (z, c), name


def test_crc1_is_one_step_with_rs_bit_0():
    rng = random.Random(2)
    for _ in range(60):
        p, r, v = rng.getrandbits(32), rng.getrandbits(32), rng.getrandbits(16)
        m = unit(setup(p, r) + ld(1, v) + "crc1 r1\nhalt\n")
        assert m.ser.crc_r == cstep(r, v & 1, p)
        assert m.ser.crc_p == p and m.threads[0].regs[1] == v      # rs is not written


def test_crcb_is_eight_steps_rs0_first_and_ignores_rs_15_8():
    rng = random.Random(3)
    for _ in range(60):
        p, r, v = rng.getrandbits(32), rng.getrandbits(32), rng.getrandbits(16)
        exp = r
        for i in range(8):
            exp = cstep(exp, (v >> i) & 1, p)
        m = unit(setup(p, r) + ld(1, v) + "crcb r1\nhalt\n")
        assert m.ser.crc_r == exp and m.threads[0].regs[1] == v
        # and it is eight CRC1 in order rs[0] .. rs[7]
        m8 = unit(setup(p, r) + ld(1, v) + "".join("crc1 r1\nshr r1\n" for _ in range(8)) + "halt\n")
        assert m8.ser.crc_r == exp
        # rs[15:8] plays no part
        m2 = unit(setup(p, r) + ld(1, v ^ 0xFF00) + "crcb r1\nhalt\n")
        assert m2.ser.crc_r == exp


def test_crc_p_with_bit_31_and_zero_polynomial():
    # crc_p = 0: the register only shifts right
    m = unit(setup(0, 0xF0000001) + "ldi r1, 0\ncrcb r1\nhalt\n")
    assert m.ser.crc_r == 0x00F00000 ^ 0          # fb = 1 at the first step, but crc_p = 0
    m = unit(setup(0x80000000, 0) + "ldi r1, 1\ncrc1 r1\nhalt\n")
    assert m.ser.crc_r == 0x80000000


# ---------------------------------------------------------------- slots, timeout bit

def _program_words(tbit, src_body):
    words, _ = asm(src_body)
    out = []
    for w in words:
        ins, _ = isa.decode(w)
        out.append(w | TBIT if tbit and ins is not None and ins.name in CRC_NAMES else w)
    return out


@pytest.mark.parametrize("deadline", ["reached", "not reached"])
def test_each_completes_in_its_slot_and_ignores_the_timeout_bit(deadline):
    """Every CRC instruction retires done in the cycle it executes; with the
    timeout bit set the run is the same, cycle for cycle, whether the
    deadline is reached (period 0: NOW = DEADLINE) or not."""
    pre = "" if deadline == "reached" else "ldi r7, 1\nsett r7\nsetd 200\n"
    body = (pre + setup(0xA001, 0xFFFF, r=1) + "ldi r0, 0x5A\nclc\ncrcb r0\ncrc1 r0\nsetc\n"
            + "crcrl r2\ncrcrh r3\ncrcpl r0\ncrcph r0\ncrcwl r0\ncrcwh r0\ncrcrl r4\nhalt\n")
    runs = []
    for tbit in (0, 1):
        words = _program_words(tbit, body)
        assert sum(1 for w in words if w & TBIT and isa.decode(w)[0].name in CRC_NAMES) == (13 if tbit else 0)
        m = Machine(trace=True)
        m.load(words)
        m.host_run(0, True)
        finish(m)
        t = m.threads[0]
        assert all(r.done for r in m.trace)                    # nothing ever blocks
        runs.append(([(r.cycle, r.pc, r.done) for r in m.trace], tuple(t.regs), t.z, t.c,
                     m.ser.crc_r, m.ser.crc_p))
    assert runs[0] == runs[1]
    assert runs[0][3] == 1                                     # C as SETC left it


def test_the_six_codes_named_before_keep_their_meaning():
    # the table: codes 6 to 13 of the serializer's g field, timeout bit free
    for name in CRC_NAMES:
        ins = isa.BY_NAME[name]
        assert ins.major == 0xE and ins.sub == isa.SER_SUB and not ins.blocking
        assert ins.fixed == {"g": isa.CRC_G[name]} and 6 <= isa.CRC_G[name] <= 13
    assert sorted(isa.CRC_G.values()) == list(range(6, 14))
    assert isa.ISA_VERSION == 5


# ---------------------------------------------------------------- untouched by ...

def test_untouched_by_sercfg_halt_stop_run_and_soft_reset():
    p, r = 0x82F63B78, 0x13579BDF
    m, syms = start(setup(p, r) + """
        ldi r0, 0x1B            ; SERCFG: mode 3, every bit of 15.1 that can be set
        sercfg r0
        ldi r0, 0
        sercfg r0
        start
        delay 4
        stop                    ; STOP of thread 1
        halt
t1:     ldi r1, 0x01
        sercfg r1
t1x:    bra t1x
""")
    m.host_set_pc(1, syms["t1"])                              # START runs thread 1 from t1
    finish(m)
    assert (m.ser.crc_p, m.ser.crc_r) == (p, r) and m.ser.cfg == 0x01 and m.ser.owner == 1
    assert m.threads[0].halted
    m.host_set_pc(0, syms["t1x"])
    m.threads[0].soft_reset()
    m.threads[1].soft_reset()
    m.host_run(0, True)
    m.run(10)
    m.host_run(0, False)
    m.run(3)
    assert (m.ser.crc_p, m.ser.crc_r) == (p, r)


def _serializer_run(with_crc):
    """A mode-1 frame with the serializer's own CRC-16 (crc_m), with or
    without CRC instructions at every other word, where without them the
    same words are NOPs."""
    filler = (lambda s: s) if with_crc else (lambda s: "nop\n" * s.count("\n"))
    src = ("ldi r1, 2\nsett r1\nldi r0, 0x01\nsercfg r0\n"
           + filler(setup(0xEDB88320, M32, r=5))
           + "ldi r1, 0x80\nsertx r1\n" + filler("crcb r1\n")
           + "ldi r1, 0x3C\nsertxc r1\n" + filler("crcb r1\ncrc1 r1\n")
           + "ldi r1, 0xC3\nsertxc r1\n" + filler("crcwl r1\ncrcpl r1\n")
           + "ldi r1, 0x99\nsertxc r1\n" + filler("crcb r1\n")
           + "serwt\n" + filler("crcrl r6\n") + "halt\n")
    m, _ = start(src)
    trace = []
    while m.threads[0].running:
        m.step()
        trace.append(tuple(getattr(m.ser, n) for n in keyersim.Serializer.FIELDS)
                     + (m.uio_out, m.uio_oe))
    return m, trace


def test_the_serializer_never_reads_or_writes_the_unit():
    """15.10: separate from crc_m and crc5. The same frame with CRC
    instructions or NOPs in their places: every serializer register and
    pin is the same in every cycle; crc_r is not crc_m."""
    a, ta = _serializer_run(True)
    b, tb = _serializer_run(False)
    assert ta == tb and len(ta) > 100
    assert (b.ser.crc_r, b.ser.crc_p) == (0, 0)
    assert a.ser.crc_p != 0 and a.ser.crc_r != b.ser.crc_r


# ---------------------------------------------------------------- both threads

def test_both_threads_share_the_unit():
    """Thread 0 sets the polynomial and initial value, thread 1 runs CRCB
    over a byte, thread 0 reads the result."""
    p, r = 0xA001, 0xFFFF
    exp = r
    for i in range(8):
        exp = cstep(exp, (0x31 >> i) & 1, p)
    m, syms = start(setup(p, r) + """
        start
        delay 30
        crcrl r2
        crcrh r3
        halt
t1:     ldi r1, 0x31
        crcb r1
        halt
""")
    m.host_set_pc(1, syms["t1"])
    finish(m)
    t = m.threads[0]
    assert t.regs[2] | t.regs[3] << 16 == exp == m.ser.crc_r


def test_both_threads_in_alternate_cycles():
    """Both threads feed bytes in alternate cycles; every CRCB uses the
    register as the other thread's last one left it, in cycle order."""
    p, r = 0x8408, 0xFFFF
    m, syms = start(setup(p, r) + """
        ldi r1, 0x11
        start
        crcb r1
        ldi r1, 0x22
        crcb r1
        ldi r1, 0x33
        crcb r1
        crcrl r2
        halt
t1:     ldi r1, 0xA0
        crcb r1
        ldi r1, 0xB0
        crcb r1
        crc1 r1
        halt
""")
    m.host_set_pc(1, syms["t1"])
    finish(m)
    # replay every retired CRC instruction in cycle order with its operand value
    exp = r
    regs = {0: {}, 1: {}}
    for rt in m.trace:
        ins, ops = isa.decode(rt.word)
        if ins.name == "LDI":
            regs[rt.tid][ops["rd"]] = ops["imm"]
        elif ins.name == "CRCB":
            v = regs[rt.tid][ops["rs"]]
            for i in range(8):
                exp = cstep(exp, (v >> i) & 1, p)
        elif ins.name == "CRC1":
            exp = cstep(exp, regs[rt.tid][ops["rs"]] & 1, p)
    tids = [rt.tid for rt in m.trace if isa.decode(rt.word)[0].name in ("CRCB", "CRC1")]
    assert set(tids) == {0, 1}
    assert m.ser.crc_r == exp
    assert m.threads[0].regs[2] != 0


# ---------------------------------------------------------------- known answers

MSGS = [b"", b"\x00", b"\x01", b"123456789", bytes(range(256)) + b"Keyer",
        bytes(random.Random(4).getrandbits(8) for _ in range(300))]


@pytest.mark.parametrize("msg", MSGS[1:], ids=lambda b: "len%d" % len(b))
def test_one_wire_crc8(msg):
    """LSB first: crc_p = refl_8(0x31) = 0x8C, initial 0, CRCB each byte;
    the CRC in bits 7:0."""
    assert refl(0x31, 8) == 0x8C
    got = run_crc(msg, 0x8C, 0)
    assert got >> 8 == 0
    assert got == crc_shift_left(msg, 8, 0x31, 0, refin=True, refout=True)
    # and one bit at a time with CRC1, rs[0] first
    assert run_crc(msg[:40], 0x8C, 0, bitwise=True) == crc_shift_left(msg[:40], 8, 0x31, 0, True, True)


@pytest.mark.parametrize("msg", MSGS[1:], ids=lambda b: "len%d" % len(b))
def test_crc16_arc(msg):
    got = run_crc(msg, refl(0x8005, 16), 0)
    assert refl(0x8005, 16) == 0xA001 and got >> 16 == 0
    assert got == crc_shift_left(msg, 16, 0x8005, 0, refin=True, refout=True)


@pytest.mark.parametrize("msg", MSGS[1:], ids=lambda b: "len%d" % len(b))
def test_ieee_crc32_final_xor_and_residual(msg):
    poly = refl(0x04C11DB7, 32)
    assert poly == 0xEDB88320                                 # 15.1's reflected CRC-32
    got = run_crc(msg, poly, M32)
    assert got ^ M32 == binascii.crc32(msg) == crc_shift_left(msg, 32, 0x04C11DB7, M32, True, True, M32)
    fcs = (got ^ M32).to_bytes(4, "little")                   # sent low byte first
    assert run_crc(msg + fcs, poly, M32) == 0xDEBB20E3        # 15.1's RES_M for CRC-32


def test_crc_of_nothing_is_the_initial_value():
    m = unit(setup(0xEDB88320, M32) + "crcrl r2\ncrcrh r3\nhalt\n")
    t = m.threads[0]
    assert t.regs[2] | t.regs[3] << 16 == M32 and (M32 ^ M32) == binascii.crc32(b"")


@pytest.mark.parametrize("msg", MSGS[1:], ids=lambda b: "len%d" % len(b))
def test_sd_crc7_msb_first(msg):
    """MSB first (15.10 Use): crc_p = refl_7(G), the initial value
    reflected, REV8 then CRCB per byte; the CRC is refl_7(crc_r[6:0])."""
    g = 0x09                                                  # x^7 + x^3 + 1 without x^7
    got = run_crc(msg, refl(g, 7), refl(0, 7), msb=True)
    assert got >> 7 == 0
    assert refl(got, 7) == crc_shift_left(msg, 7, g, 0)
    # each bit in order with CRC1
    m = run_crc(msg[:40], refl(g, 7), 0, msb=True, bitwise=True)
    assert refl(m, 7) == crc_shift_left(msg[:40], 7, g, 0)


@pytest.mark.parametrize("init", [0x0000, 0xFFFF, 0x1D0F])
@pytest.mark.parametrize("msg", MSGS[1:], ids=lambda b: "len%d" % len(b))
def test_crc16_xmodem_msb_first(msg, init):
    g = 0x1021
    got = run_crc(msg, refl(g, 16), refl(init, 16), msb=True)
    assert got >> 16 == 0
    assert refl(got, 16) == crc_shift_left(msg, 16, g, init)


def test_mirror_step_for_step():
    """15.10's note: a shift-left register R and R' = refl_N(R) stay
    mirrored bit for bit, checked after every single CRC1 for a CRC-15
    (CAN's generator 0x4599, from memory) and a 24-bit one."""
    rng = random.Random(5)
    for n, g in ((15, 0x4599), (24, 0x5D6DCB)):
        bits = [rng.getrandbits(1) for _ in range(40)]
        init = rng.getrandbits(n)
        for k in range(len(bits) + 1):
            src = setup(refl(g, n), refl(init, n))
            for b in bits[:k]:
                src += "ldi r1, %d\ncrc1 r1\n" % b
            m = unit(src + "halt\n")
            assert m.ser.crc_r >> n == 0
            assert refl(m.ser.crc_r, n) == crc_shift_left_bits(bits[:k], n, g, init), (n, k)
        if n == 24:
            break


# ---------------------------------------------------------------- a 256-word tile

def test_a_256_word_tile_has_no_crc_unit():
    """Section 19: keyer-s0's tile. Codes 6 to 13 complete with no effect
    (15.2 at the tag): registers and flags as before, the same timing as
    NOPs in their places, and the tile's ID says version 3."""
    import keyerhost as kh
    import keyersim_n
    import keyersim_s0
    chip = keyersim_n.KeyerN(n=3, mem512=1)
    tile = chip.tiles[1]
    assert isinstance(tile, keyersim_s0.Machine) and tile.mem_words == 256
    assert not hasattr(tile.ser, "crc_r") and not hasattr(tile.ser, "crc_p")
    body = (setup(0x8C, 0x55, r=1) + "ldi r2, 0x77\nldi r0, 0x01\ncmp r0, r0\nsetc\n"
            + "crcb r0\ncrc1 r0\ncrcrl r2\ncrcrh r3\nhalt\n")
    nops = "\n".join("nop" if any(x in ln for x in ("crc",)) else ln for ln in body.split("\n"))
    runs = []
    for src in (body, nops):
        m = unit(src, cls=keyersim_s0.Machine)
        t = m.threads[0]
        runs.append(([(rt.cycle, rt.pc, rt.done) for rt in m.trace], tuple(t.regs), t.z, t.c))
    assert runs[0] == runs[1]
    assert runs[0][1][2] == 0x77 and runs[0][2:] == (1, 1)
    # the same program in a 512-word tile computes
    m = unit(body)
    assert m.threads[0].regs[2] != 0x77 and m.ser.crc_p == 0x8C
    for k, v in ((0, 5), (1, 3), (2, 3)):
        h = kh.KeyerHost(keyersim_n.ModelTransport(chip), core=k)
        assert kh.run_sync(h.read(kh.R_ID, 2)) == [keyersim_n.ID_BYTE, v]
