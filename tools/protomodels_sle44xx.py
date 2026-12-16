"""The interface device (IFD, the card reader) of an SLE 4432/4442 memory
card, and a passive decoder of the card's three lines, for judging a card
emulator (catalogue protocol 3, sigrok decoder `sle44xx`).

Written from the Siemens SLE 4432/SLE 4442 data sheet 07.95 (facts K3.x in
facts.md), not from the decoder and not from any firmware. It knows the
wire rules only:

  RST, CLK   driven by the reader; I/O is open drain with a pull-up, both
             sides only pull it low or let it go.
  data       every change of I/O happens while CLK is low; the receiver
             reads I/O while CLK is high (this model: at the rising edge).
             Bytes go least significant bit first.
  reset      RST high, one CLK pulse, RST low: the card puts ATR bit 0 on
             I/O, then one bit after each of 31 more falling CLK edges; the
             falling edge of the 33rd pulse (counting the one under RST)
             releases I/O.
  break      RST high while CLK is low: the card releases I/O at once.
  command    START (I/O falls while CLK is high), 24 bits (control, address,
             data), one more pulse with I/O low, STOP (I/O rises while CLK
             is high). The STOP pulse is clock 0 of the next mode.
  outgoing   the card puts bit 0 on I/O after the falling edge of clock 0
             and the next bit after each falling edge; the falling edge of
             the pulse after the last bit releases I/O.
  processing the card pulls I/O low after the falling edge of clock 0 and
             releases it after the falling edge of clock m-1; the reader
             clocks until it sees I/O high.

Reader(script) is a line model, model(rig), called once per core cycle
before the step, using only rig.cycle, rig.level, rig.set_ext and
rig.cycles. Script items:

  ("reset", nclk)                      RST pulse with a CLK pulse, then nclk
                                       pulses reading the ATR (32: all of it)
  ("break",)                           RST pulse with CLK low
  ("cmd", ctrl, addr, data, nbytes)    an outgoing-data command; reads
                                       nbytes bytes, then the release pulse
  ("proc", ctrl, addr, data, limit)    a processing command; clocks until
                                       I/O is high, at most `limit` pulses
  ("proc", ctrl, addr, data, limit, k) the same, broken off after k pulses
  ("idle", ns)                         CLK low, I/O released

What it read is in `log`: ("atr", bytes), ("out", bytes), ("proc", pulses,
ended). `errors` lists rule breaks it saw (I/O not released when it should
be). `done` is true when the script has run.

decode_wire(rst, clk, io) reads the same events back from edge lists
[(cycle, level), ...], for a recording of any origin.
"""

import random

US = 1000.0


class Reader:
    """The IFD. Timing in ns; each half period is drawn from its range per
    pulse (seeded), so the card cannot rely on a fixed clock."""

    def __init__(self, script, rst, clk, io, seed=0, t_high=(9.5 * US, 11.5 * US),
                 t_low=(10.5 * US, 12.5 * US), lead_ns=100 * US, gap_ns=(20 * US, 40 * US)):
        self.script = list(script)
        self.rst, self.clk, self.io = rst, clk, io
        self.rng = random.Random(seed)
        self.t_high, self.t_low = t_high, t_low
        self.lead_ns, self.gap_ns = lead_ns, gap_ns
        self.slow = 1.0
        self.log = []
        self.errors = []
        self.io_writes = []          # (cycle, level) of the reader's own I/O drive
        self.done = False
        self._gen = None
        self._next = 0

    # one call per core cycle
    def __call__(self, rig):
        if self.done:
            return
        if self._gen is None:
            rig.set_ext(self.rst, 0)
            rig.set_ext(self.clk, 0)
            rig.set_ext(self.io, 1)
            self._gen = self._run(rig)
            self._next = rig.cycle
        if rig.cycle < self._next:
            return
        while rig.cycle >= self._next:
            try:
                d = next(self._gen)
            except StopIteration:
                self.done = True
                return
            self._next = rig.cycle + max(1, rig.cycles(d))

    # timing
    def _u(self, rng):
        return self.rng.uniform(*rng) * self.slow

    def _hi(self):
        return self._u(self.t_high)

    def _lo(self):
        return self._u(self.t_low)

    def _io(self, rig, v):
        rig.set_ext(self.io, v)
        self.io_writes.append((rig.cycle, v))

    def budget_ns(self):
        """An upper bound of the script's length when the card answers as
        planned (processing takes `limit` pulses)."""
        per = (self.t_high[1] + self.t_low[1])
        t = self.lead_ns + 50 * US
        for op in self.script:
            k = op[0]
            if k == "reset":
                t += 40 * US + (op[1] + 1) * per + self.gap_ns[1]
            elif k == "break":
                t += 30 * US + self.gap_ns[1]
            elif k == "cmd":
                t += (28 + 8 * op[4] + 2) * per + self.gap_ns[1]
            elif k == "proc":
                t += (28 + op[4] + 2) * per + self.gap_ns[1]
            elif k == "idle":
                t += op[1]
            elif k == "slow":
                pass
        return t * max([1.0] + [op[1] for op in self.script if op[0] == "slow"])

    # the script
    def _pulse(self, rig):
        """CLK is low and has been for a low time: one pulse, ending low."""
        rig.set_ext(self.clk, 1)
        yield self._hi()
        rig.set_ext(self.clk, 0)

    def _run(self, rig):
        yield self.lead_ns
        for op in self.script:
            k = op[0]
            if k == "slow":
                self.slow = op[1]
                continue
            if k == "idle":
                yield op[1]
                continue
            if k == "reset":
                yield from self._reset(rig, op[1])
            elif k == "break":
                yield from self._break(rig)
            elif k == "cmd":
                yield from self._command(rig, op[1], op[2], op[3])
                yield from self._outgoing(rig, op[4])
            elif k == "proc":
                yield from self._command(rig, op[1], op[2], op[3])
                yield from self._processing(rig, op[4], op[5] if len(op) > 5 else None)
            else:
                raise ValueError("unknown script item %r" % (op,))
            yield self._u(self.gap_ns)
        yield 50 * US

    def _reset(self, rig, nclk):
        rig.set_ext(self.rst, 1)                  # t10 >= 4 us before the pulse
        yield 5.5 * US
        yield from self._pulse(rig)
        yield 5.5 * US                            # t11 >= 4 us; t12 >= 20 us in all
        rig.set_ext(self.rst, 0)
        bits = []
        for i in range(nclk):
            yield self._lo()                      # t14 >= 4 us before the first pulse
            bits.append(rig.level(self.io))
            yield from self._pulse(rig)
        yield self._lo()
        if nclk >= 32 and not rig.level(self.io):
            self.errors.append((rig.cycle, "I/O not released after the 33rd ATR clock"))
        self.log.append(("atr", _bytes(bits)))

    def _break(self, rig):
        rig.set_ext(self.rst, 1)
        yield 8 * US                              # t18 >= 5 us
        if not rig.level(self.io):
            self.errors.append((rig.cycle, "I/O not released 8 us into a break"))
        rig.set_ext(self.rst, 0)

    def _command(self, rig, ctrl, addr, data):
        if not rig.level(self.io):
            self.errors.append((rig.cycle, "I/O low before a START"))
        yield 12 * US                             # t1: I/O high >= 10 us before START
        rig.set_ext(self.clk, 1)                  # START
        yield 4.5 * US                            # t2 >= 4 us
        self._io(rig, 0)
        yield self._hi() - 4.5 * US + 1 * US      # t3 >= 4 us
        rig.set_ext(self.clk, 0)
        bits = [(b >> i) & 1 for b in (ctrl, addr, data) for i in range(8)] + [0]
        for b in bits:                            # 24 bits and the extra pulse with I/O low
            lo = self._lo()
            setup = self.rng.uniform(1.2 * US, lo - 1.2 * US)   # t5, t4 >= 1 us
            yield setup
            self._io(rig, b)
            yield lo - setup
            yield from self._pulse(rig)
        yield self._lo()
        rig.set_ext(self.clk, 1)                  # STOP, clock 0 of the next mode
        yield 4.5 * US                            # t6 >= 4 us
        self._io(rig, 1)
        yield self._hi() - 4.5 * US + 1 * US
        rig.set_ext(self.clk, 0)

    def _outgoing(self, rig, nbytes):
        bits = []
        for i in range(8 * nbytes):
            yield self._lo()
            bits.append(rig.level(self.io))
            yield from self._pulse(rig)
        yield self._lo()
        if not rig.level(self.io):
            self.errors.append((rig.cycle, "I/O not released after the last outgoing bit"))
        self.log.append(("out", _bytes(bits)))

    def _processing(self, rig, limit, brk):
        pulses = 1                                # the STOP pulse is clock 0
        while True:
            yield self._lo()
            if rig.level(self.io):
                self.log.append(("proc", pulses, True))
                return
            if pulses >= limit or (brk is not None and pulses >= brk):
                break
            yield from self._pulse(rig)
            pulses += 1
        self.log.append(("proc", pulses, False))
        if brk is None:
            self.errors.append((rig.cycle, "processing did not end within %d pulses" % limit))
        yield from self._break(rig)


def _bytes(bits):
    return bytes(sum(b << i for i, b in enumerate(bits[j:j + 8])) for j in range(0, len(bits) - 7, 8))


# ---------------------------------------------------------------- passive

OUT_LEN = {0x31: 4, 0x34: 4}        # 0x30: 256 - address
PROC = (0x33, 0x38, 0x39, 0x3C)


def decode_wire(rst, clk, io):
    """Events read from three edge lists [(cycle, level), ...]:
    ("reset",), ("break",), ("atr", bytes), ("cmd", ctrl, addr, data),
    ("out", bytes), ("proc", pulses, ended), and ("error", cycle, text) for
    a rule break seen on the wire (I/O changing while CLK is high outside a
    START or STOP, a START or STOP while the card talks)."""
    ev = sorted([(c, 0, v) for c, v in rst] + [(c, 1, v) for c, v in clk] + [(c, 2, v) for c, v in io])
    lv = [rst[0][1] if rst else 0, clk[0][1] if clk else 0, io[0][1] if io else 1]
    out = []
    st = "idle"
    bits = []
    clk_in_rst = False
    need = 0
    pulses = 0
    i = 0
    while i < len(ev):
        c = ev[i][0]
        prev = list(lv)
        while i < len(ev) and ev[i][0] == c:           # all changes at one instant
            lv[ev[i][1]] = ev[i][2]
            i += 1
        r, k, d = lv
        if r and not prev[0]:                           # RST rises
            if st in ("atr", "out") and len(bits) >= 8:
                out.append((st, _bytes(bits)))
            if st == "proc":
                out.append(("proc", pulses, False))
            st, bits, clk_in_rst = "rst", [], False
            continue
        if r:
            if k and not prev[1]:
                clk_in_rst = True
            continue
        if prev[0] and not r:                           # RST falls
            out.append(("reset",) if clk_in_rst else ("break",))
            st, bits, need = ("atr", [], 32) if clk_in_rst else ("idle", [], 0)
            continue
        if k and prev[1] and d != prev[2]:              # I/O moves while CLK is high
            if st in ("idle", "cmd") and not d:
                st, bits = "cmd", []                    # START
            elif st == "cmd" and d:                     # STOP
                if len(bits) < 24:
                    out.append(("error", c, "STOP after %d command bits" % len(bits)))
                    st = "idle"
                    continue
                ctrl, addr, data = _bytes(bits[:24])
                out.append(("cmd", ctrl, addr, data))
                bits = []
                if ctrl == 0x30 or ctrl in OUT_LEN:
                    st, need = "out", 8 * (256 - addr if ctrl == 0x30 else OUT_LEN[ctrl])
                elif ctrl in PROC:
                    st, pulses = "proc", 0
                else:
                    st = "idle"
            else:
                out.append(("error", c, "I/O changed while CLK was high (state %s)" % st))
            continue
        if st == "proc" and d and not prev[2]:          # the card releases I/O
            out.append(("proc", pulses, True))
            st = "idle"
            continue
        if k and not prev[1]:                           # CLK rises: sample I/O
            if st in ("atr", "out", "cmd"):
                bits.append(d)
                if st in ("atr", "out") and len(bits) == need:
                    out.append((st, _bytes(bits)))
                    st, bits = "idle", []
            continue
        if prev[1] and not k and st == "proc":          # CLK falls
            pulses += 1
    return out
