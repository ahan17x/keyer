"""The other side of a Wiegand link: the access-control panel that receives
what a reader (Keyer, catalogue protocol 5) sends. Written from the sources
in the judge's facts.md (K5 rows), not from the firmware or from sigrok's
decoder.

The wire (K5.1, K5.2, K5.6): two lines, DATA0 and DATA1, both held high
when idle (pull-ups at the reader or the panel; the reader's outputs are
open collector). A 0 is a low pulse on DATA0, a 1 a low pulse on DATA1,
never both at once. HID's readers make each pulse 30 to 50 us wide (Tpw,
K5.3) and put 1.8 to 2.2 ms between pulses (Tpi, K5.4); the ProxPro defaults
are 40 us and 2 ms (K5.5). The 26-bit format (K5.7): an even parity bit over
the next 12 bits, 24 code bits, an odd parity bit over the 12 before it.

A frame ends when no pulse has started for `timeout_us` (a choice of this
model, not a sourced figure: twice the longest Tpi, below the judge's
10 ms gap between frames).

Two ways to use it:
- live, as a line model in a proto_judge.Rig: `rx = Receiver(clk_hz)`,
  `rig.add(rx)`; it samples DATA0 and DATA1 every `every` cycles and also
  records when the core drives a line high (the reader's outputs only pull
  low; K5.6);
- offline, on recorded edges: `decode_edges(d0_edges, d1_edges, clk_hz)`.
"""

D0_PIN = 4          # uio4
D1_PIN = 5          # uio5

TPW_MIN_US, TPW_MAX_US = 30.0, 50.0       # K5.3
TPI_MIN_US, TPI_MAX_US = 1800.0, 2200.0   # K5.4


def parity26_ok(bits):
    """K5.7: bit 1 makes bits 1..13 even, bit 26 makes bits 14..26 odd."""
    if len(bits) != 26:
        return None
    return sum(bits[:13]) % 2 == 0 and sum(bits[13:]) % 2 == 1


def make26(facility, card):
    """The 26 bits of K5.7 for an 8-bit facility code and a 16-bit card number."""
    code = [(facility >> (7 - i)) & 1 for i in range(8)] + [(card >> (15 - i)) & 1 for i in range(16)]
    p1 = sum(code[:12]) % 2
    p2 = 1 - sum(code[12:]) % 2
    return [p1] + code + [p2]


class Frame:
    def __init__(self):
        self.bits = []
        self.starts = []        # cycle of each pulse's falling edge
        self.widths = []        # cycles low

    @property
    def text(self):
        return "".join(str(b) for b in self.bits)

    def __repr__(self):
        return "Frame(%d bits %s)" % (len(self.bits), self.text)


class Receiver:
    """A Wiegand panel input. Feed it (cycle, d0, d1) samples in time order;
    it collects frames and errors (strings). Pulse widths and intervals
    outside K5.3 and K5.4 are errors."""

    def __init__(self, clk_hz, timeout_us=4400.0, every=8, d0=D0_PIN, d1=D1_PIN,
                 tpw=(TPW_MIN_US, TPW_MAX_US), tpi=(TPI_MIN_US, TPI_MAX_US)):
        self.clk_hz = clk_hz
        self.timeout = timeout_us * clk_hz / 1e6
        self.every = every
        self.pins = (d0, d1)
        self.tpw = tpw
        self.tpi = tpi
        self.frames = []
        self.errors = []
        self.driven_high = 0
        self._cur = None
        self._prev = (1, 1)
        self._low_since = None
        self._last_start = None
        self._closed_at = None

    def us(self, cycles):
        return cycles * 1e6 / self.clk_hz

    # live use: model(rig)
    def __call__(self, rig):
        c = rig.cycle
        if c % self.every:
            return
        d0, d1 = rig.level(self.pins[0]), rig.level(self.pins[1])
        for p, v in zip(self.pins, (d0, d1)):
            if v and rig.driven(p):
                self.driven_high += 1
        self.sample(c, d0, d1)

    def sample(self, c, d0, d1):
        if self._cur is not None and self._last_start is not None and self._prev == (1, 1) \
                and c - self._last_start >= self.timeout:
            self._close(c)
        prev = self._prev
        self._prev = (d0, d1)
        if (d0, d1) == prev:
            return
        if d0 == 0 and d1 == 0:
            self.errors.append("both lines low at cycle %d" % c)
            return
        if prev == (1, 1) and (d0, d1) in ((0, 1), (1, 0)):
            bit = 0 if d0 == 0 else 1
            if self._cur is None:
                self._cur = Frame()
            elif self._last_start is not None:
                gap = self.us(c - self._last_start)
                if not self.tpi[0] <= gap <= self.tpi[1]:
                    self.errors.append("pulse interval %.1f us at cycle %d (allowed %.0f to %.0f)"
                                       % (gap, c, self.tpi[0], self.tpi[1]))
            self._cur.bits.append(bit)
            self._cur.starts.append(c)
            self._low_since = c
            self._last_start = c
        elif (d0, d1) == (1, 1) and self._low_since is not None:
            w = c - self._low_since
            self._cur.widths.append(w)
            if not self.tpw[0] <= self.us(w) <= self.tpw[1]:
                self.errors.append("pulse width %.2f us at cycle %d (allowed %.0f to %.0f)"
                                   % (self.us(w), self._low_since, self.tpw[0], self.tpw[1]))
            self._low_since = None

    def _close(self, c):
        if self._low_since is not None:
            self.errors.append("a line still low when the frame timed out at cycle %d" % c)
        f = self._cur
        if len(f.bits) == 26 and not parity26_ok(f.bits):
            self.errors.append("26-bit frame %s fails its parity" % f.text)
        self.frames.append(f)
        self._cur = None
        self._last_start = None
        self._low_since = None

    def finish(self, c):
        """End of the recording at cycle c: a frame still open is closed if
        it has timed out by then."""
        self.sample(c, *self._prev)
        if self._cur is not None:
            self.errors.append("a frame was still open at the end (cycle %d): %s" % (c, self._cur))
        return self.frames


def decode_edges(d0_edges, d1_edges, clk_hz, t_end=None, **kw):
    """A Receiver run on two recorded edge lists [(cycle, level), ...].
    Returns the Receiver (frames, errors)."""
    rx = Receiver(clk_hz, **kw)
    ev = sorted([(c, 0, v) for c, v in d0_edges] + [(c, 1, v) for c, v in d1_edges])
    lv = [d0_edges[0][1] if d0_edges else 1, d1_edges[0][1] if d1_edges else 1]
    rx._prev = tuple(lv)
    i = 0
    while i < len(ev):
        c = ev[i][0]
        while i < len(ev) and ev[i][0] == c:
            lv[ev[i][1]] = ev[i][2]
            i += 1
        rx.sample(c, lv[0], lv[1])
    last = ev[-1][0] if ev else 0
    end = t_end if t_end is not None else last + int(rx.timeout) + 1
    rx.finish(max(end, last))
    return rx
