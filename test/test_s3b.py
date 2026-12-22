# Stage 3b (SEMANTICS 0.12 section 15.9, DECISIONS D-092) in lockstep with
# the model: the Manchester receiver on pin 11 + k with the odd-T window,
# and capture and replay group 7 (received bytes to memory, entries to the
# transmitter). test_ser's random scenarios reach mode-2 receive (their
# RandomLine drives pin 11 + k from 0.12) but never group 7, so these
# programs pick mode 2 with the receiver on at T = 1 to 5, ARM and START
# at random, and race SERTX against the replay. Stage 3b is outside
# SEMANTICS 17's constraint (6 and 7), so each test turns tb.v's comparison
# with the 0.6.1 tile off before the program runs. Each test also asserts
# that group 7 captured bytes and replayed entries, so it cannot pass
# vacuously.
import os
import random

import cocotb

import keyer_isa as isa
import protomodels_eth_10bt as eth
import ser_scenarios as S
from test import GL, asm, lineage_off, lockstep_firmware

FW = os.path.join(os.path.dirname(os.path.abspath(S.__file__)), "..", "fw")
BUF = 320                       # above both programs (about 250 words)


class Stats:
    """Counts group-7 activity in the model (drives nothing)."""

    def __init__(self):
        self.entries = self.applies = self.unders = self.frames = 0
        self._n = self._k = 0
        self._u = self._e = 0

    def on_cycle(self, m):
        cr, s = m.cr, m.ser
        if cr.cap_group == 7 and cr.cap_n > self._n:
            self.entries += cr.cap_n - self._n
        if cr.rep_group == 7 and cr.rep_k > self._k:
            self.applies += cr.rep_k - self._k
        if cr.rep_under and not self._u:
            self.unders += 1
        if s.rx_end and not self._e:
            self.frames += 1
        self._n, self._k, self._u, self._e = cr.cap_n, cr.rep_k, cr.rep_under, s.rx_end


def b3_program(rng, n=120):
    """A random program: SERCFG mostly mode 2 with the receiver on (any
    pair, CRC, skip), SETT of T = 1 to 5, CAPC ARM / START / STOP / DISARM,
    receives (SERRXT), sends that race the replay, status reads, waits and
    short branches."""
    E = isa.encode

    def cfg():
        c = rng.randrange(256)
        if rng.random() < 0.85:
            c = (c & ~3) | 2 | 16          # mode 2, rxen
        return c

    w = [E("LDI", rd=1, imm=rng.choice([1, 2, 3, 3, 3, 4, 5])), E("SETT", rs=1),
         E("LDI", rd=2, imm=cfg()), E("SERCFG", rs=2), E("LDI", rd=3, imm=1), E("CAPC", rs=3)]
    while len(w) < n:
        x = rng.random()
        r = rng.randrange(8)
        if x < 0.03:
            w += [E("LDI", rd=r, imm=cfg()), E("SERCFG", rs=r)]
        elif x < 0.05:
            w += [E("LDI", rd=1, imm=rng.choice([1, 2, 3, 3, 4, 5])), E("SETT", rs=1)]
        elif x < 0.15:
            w += [E("LDI", rd=r, imm=rng.choice([1, 1, 4, 4, 2, 8, 5])), E("CAPC", rs=r)]
        elif x < 0.45:
            w += [E("SETD", k=rng.randrange(0, 60)), E("SERRXT", rd=r)]
        elif x < 0.55:
            name = rng.choice(["SERTXT", "SERTXCT", "SERWTT"])
            w += [E("SETD", k=rng.randrange(0, 40)), E(name, **({} if name == "SERWTT" else {"rs": r}))]
        elif x < 0.62:
            w.append(E(rng.choice(["SERST", "RDS"]), rd=r))
        elif x < 0.72:
            w += [E("LDI", rd=r, imm=rng.randrange(256))]
        elif x < 0.78:
            w.append(E("WAITD", k=rng.randrange(0, 3)))
        elif x < 0.84:
            w.append(E(rng.choice(["BEQ", "BNE", "BCS", "BCC"]), off=rng.choice([1, 2])))
        else:
            w += [E("SETD", k=rng.randrange(0, 60)), E("SERRXT", rd=r)]
    return w


def _setup(dut, base=BUF, length=96, rep_len=0):
    async def f(spi):
        lineage_off(dut)
        await spi.cap_config(7, 0, 0, 0, base, length)
        await spi.rep_config(7, 0, base, rep_len)
    return f


@cocotb.test(skip=GL)
async def test_s3b_random_group7_lockstep(dut):
    """Random stage-3b programs, frames on pin 11 + k, 8000 cycles per seed.
    Seeds 1 to 4 run thread 0 alone: the memory port is free only in a
    cycle before a stopped thread's slot (14.1), so with both threads
    running the capture never writes and the replay never fetches. Seeds
    5 and 6 run both threads (capture overflow, replay starved)."""
    total = Stats()
    for seed in (1, 2, 3, 4, 5, 6):
        rng = random.Random(100 + seed)
        a = b3_program(rng)
        b = b3_program(rng)
        a += [isa.encode("JMP", addr=0)] * 3      # a short branch may skip one JMP
        base = len(a)
        b += [isa.encode("JMP", addr=base)] * 3
        assert base + len(b) <= BUF
        st = Stats()
        ls, _ = await lockstep_firmware(dut, a + b, 8000, models=[S.RandomLine(rng), st],
                                        run_mask=0b11 if seed > 4 else 0b01, pc1=base,
                                        after_load=_setup(dut, rep_len=rng.choice([0, 0, 6])), run_after=True)
        dut._log.info("seed %d: %d cycles, %d retired; group-7 entries %d, applies %d, underruns %d, frames %d"
                      % (seed, ls.cycle, ls.retired, st.entries, st.applies, st.unders, st.frames))
        for k in vars(total):
            if not k.startswith("_"):
                setattr(total, k, getattr(total, k) + getattr(st, k))
    assert total.entries > 20 and total.applies > 20 and total.frames > 3, vars(total)


class FrameIn:
    """A 10BASE-T frame on ui3 (pin 11) at T = 3, one cycle of edge jitter."""

    def __init__(self, frame, start=200, seed=1):
        self.c0, self.start = None, start
        rng = random.Random(seed)
        halves = []
        for byte in eth.PREAMBLE + frame:
            for i in range(8):
                halves += [0, 1] if (byte >> i) & 1 else [1, 0]
        halves += [1] * 6
        starts = [k * 3 + (rng.randint(0, 1) if k and h != halves[k - 1] else 0) for k, h in enumerate(halves)]
        starts.append(len(halves) * 3)
        self.lv = []
        for k, h in enumerate(halves):
            self.lv += [h] * (starts[k + 1] - starts[k])

    def on_cycle(self, m):
        if self.c0 is None and m.threads[0].running:
            self.c0 = m.cycle + self.start          # counted from the firmware's start
        i = -1 if self.c0 is None else m.cycle - self.c0
        v = self.lv[i] if 0 <= i < len(self.lv) else 0
        m.ext_ui = (m.ext_ui & ~8) | (v << 3)


@cocotb.test(skip=GL)
async def test_s3b_fw_eth_10bt_echo(dut):
    """fw/eth_10bt_echo.s: a 64-byte frame on pin 11 with jitter is captured,
    checked and sent back on uio0/uio1, the RTL equal to the model throughout."""
    with open(os.path.join(FW, "eth_10bt_echo.s")) as f:
        words, syms = asm(f.read(), symbols={"LP_N": 8})
    frame = eth.frame_bytes([2, 0x4B, 0x45, 0x59, 0x45, 0x52], [2, 0, 0, 0, 0, 1], 0x88B5,
                            [random.Random(5).randrange(256) for _ in range(46)])
    st = Stats()
    ls, _ = await lockstep_firmware(dut, words, 12000, models=[FrameIn(frame), st],
                                    after_load=_setup(dut, base=64, length=448), run_after=True)
    out = list(ls.m.threads[0].outbox)
    dut._log.info("echo: %d cycles, outbox %s, entries %d, applies %d" % (ls.cycle, out, st.entries, st.applies))
    assert out == [1] and st.entries == len(frame) and st.applies == len(frame) and st.unders == 0


class G7Held:
    """Counts the cycles in which replay group 7 had a head and an empty
    holding register, no START or STOP, and applied nothing because thread
    0 completed the instruction at `addr` (SEMANTICS 15.9 c: the head is
    applied only if no SERCFG or SERTX-family instruction completes in c).
    Reads the model only."""

    def __init__(self, addr):
        self.addr, self.hits, self.prev = addr, 0, None

    def on_cycle(self, m):
        cr = m.cr
        if self.prev is not None:
            ready, k, pc = self.prev
            if ready and pc == self.addr and m.threads[0].pc != pc and cr.rep_active and cr.rep_k == k:
                self.hits += 1
        self.prev = (bool(cr.rep_active and cr.rep_group == 7 and cr.pf and not m.ser.tx_full),
                     cr.rep_k, m.threads[0].pc)


G7_ENTRIES = [0x0A5, 0x15A, 0x033, 0x1F0]     # {7'b0, m, byte}: marks on entries 1 and 3
G7_BASE = 0x80


@cocotb.test(skip=GL)
async def test_s3b_group7_apply_held_by_sertx_and_sercfg(dut):
    """SEMANTICS 15.9 (c): a group-7 head is applied iff tx_full(c) = 0, no
    SERCFG or SERTX-family instruction completes in c and the data does not
    run out. Thread 0 alone (so every even cycle is free for a fetch, 14.1)
    STARTs a replay of four entries, and:
    - at once: 0 to 2 NOPs later it completes a SERTX, a SERI or a SERCFG
      with the holding register empty (with 0 before the first head is
      held, with 1 or 2 in a cycle in which a head would be applied);
    - blocked: two SERIs before the START keep the holding register full,
      so the head waits and the SERTX or SERI after the START blocks; when
      the transmitter takes the byte both see tx_full = 0 in the next
      cycle; with T = 1 that cycle is thread 0's slot and the instruction
      wins, with T = 2 to 4 it is not and the replay applies first.
    The RTL is compared with the model every cycle (tx_hold, tx_full,
    rep_k ...), and G7Held asserts that the instruction did complete in a
    cycle in which the head would otherwise have been applied, for each
    instruction and both shapes.
    Kills tile-afb2e253 and tile-d4e5e28c (the capture engine's ser_tx_we,
    ser_cfg_we inputs tied to 0: the replay writes the holding register in
    the same cycle, and the instruction's byte or configuration is lost)."""
    cases = [(insn, "", nops, 1) for insn in ("sertx r4", "seri 0x77", "sercfg r2") for nops in range(3)]
    cases += [(insn, "seri 0x11\n seri 0x22", 0, T) for insn in ("sertx r4", "seri 0x77") for T in (1, 2, 3, 4)]
    hits = {}
    for insn, pre, nops, T in cases:
        src = """
                ldi   r1, %d
                sett  r1
                ldi   r2, 0x01      ; NRZI, pair 0, receiver off
                sercfg r2
                ldi   r3, 4         ; CAPC START
                ldi   r4, 0xC3
                %s
                capc  r3
                %s
        hit:    %s
        end:    jmp   end
        """ % (T, pre, "\n".join(["nop"] * nops), insn)
        words, syms = asm(src)
        words = words[:syms["end"] + 1]
        assert len(words) <= G7_BASE
        probe = G7Held(syms["hit"])

        async def setup(spi):
            lineage_off(dut)
            await spi.write_entries(G7_BASE, G7_ENTRIES)
            await spi.rep_config(7, 0, G7_BASE, len(G7_ENTRIES))

        ls, _ = await lockstep_firmware(dut, words, 100 + 40 * T * len(G7_ENTRIES), models=[probe],
                                        after_load=setup, run_after=True)
        cr = ls.m.cr
        assert cr.rep_done and not cr.rep_active and not cr.rep_under and cr.rep_k == len(G7_ENTRIES), \
            (insn, pre, nops, T, cr.rep_k, cr.rep_under)
        kind = (insn.split()[0], "blocked" if pre else "at once")
        hits[kind] = hits.get(kind, 0) + probe.hits
        dut._log.info("%-10s %-8s nops %d T %d: held %d" % (insn, kind[1], nops, T, probe.hits))
    want = [("sertx", "at once"), ("seri", "at once"), ("sercfg", "at once"), ("sertx", "blocked"), ("seri", "blocked")]
    assert all(hits.get(k, 0) > 0 for k in want), hits
