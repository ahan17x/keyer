"""Hidden judge of fw/spi_slave.s, the SPI target, in the four clock modes
(docs/FACTORY.md; the task sheet is TASK.md, the facts are KS.<n> of
docs/FACTS_PROTOCOLS.md).

The firmware is assembled with -D SPI_MODE=n (CPOL = n >> 1, CPHA = n & 1)
and run on the golden model. The judge plays the master on SCK, MOSI and
CS_n with a model of its own (Master, a schedule in core cycles written for
the mode under test) and watches MISO and the outbox.

What it checks, in every mode:
- fits: assembles with no -D and with SPI_MODE 0..3, at most 256 words, the
  image does not depend on CLK_HZ, keyerasm --check-timing exits 0 with no
  LATE, UNBOUNDED or LIMIT line;
- decodes: sigrok's `spi` decoder at the pinned commit, given the mode's cpol
  and cpha, reads exactly the MOSI and MISO bytes of every frame, with no
  warning, and the outbox holds the MOSI bytes;
- timing: what the decoder does not check (the MOSI hold, the window in
  which MISO may change, MISO on and off the bus), at the limits of TASK.md;
- the host protocol: the filler, a late reply, aborted frames, a frame that
  ends on a byte boundary, traffic for another target, a master that breaks
  off with SCK away from idle, a full outbox, a long frame;
- wrong mode: the build's own recording, judged with the edges of the mode
  of the same CPOL and the other CPHA, breaks the rule on when MISO may
  change, and sigrok's `spi` at that other sampling edge does not read the
  same (the modes are different); nothing is asked of a build under a
  master of another mode;
- broken: an edited copy of the recording does not decode to the same;
- self-checks without firmware: the judge's own target (Target, the rules of
  TASK.md as a Python model on the pads) passes every check in every mode,
  broken copies of it fail the check that is meant to catch them, and a
  firmware that only halts fails.

Cycle numbers: a level set for cycle c is on the pad during cycle c; an edge
"at c" is a level that differs from cycle c - 1. The judge keeps its own
record of the pads (the master's schedule and MISO read in every cycle), so
the distances it measures are between pad cycles.
"""

import collections
import os
import random
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402
import keyerasm  # noqa: E402

FW = "spi_slave.s"
SCK, MOSI, CS, MISO = 11, 12, 13, 0          # ui3, ui4, ui5, uio0
PINS = {"sck": SCK, "mosi": MOSI, "cs": CS, "miso": MISO}
FILL = 0xFF
MODES = (0, 1, 2, 3)
HALVES = (10, 11, 16, 37)                   # SCK half periods, the minimum first
HALF_MIN = HALVES[0]

# What the master must respect (TASK.md "The master"), in core cycles: the
# same in every mode (mode 0's, today's).
LIMITS = {m: dict(setup=20,                         # CS_n low to the first SCK edge
                  hold=2,                           # last SCK edge to CS_n high
                  idle=32,                          # CS_n high between frames
                  abort=48)                         # CS_n high after a frame aborted in mid-byte
          for m in MODES}
RETURN = 2               # a broken-off frame: SCK back at idle this long after CS_n rises (1 or 2)
RETURNS = (1, 2)
BREAK_HALVES = (HALF_MIN, 37)       # the half periods at which frames are broken off
MOSI_HOLD = 8            # a MOSI bit stays this long after its sampling edge
START = 64               # the first CS_n fall, cycles after the thread starts
QUEUE_LEAD = 2           # a reply queued this long before CS_n falls replaces a staged filler
TAIL = 80                # a run goes on this long after the last CS_n rise

# What the target must do (TASK.md "The target").
T_ON = 18                # MISO driven at most this long after CS_n falls
T_OFF = 24               # and released at most this long after CS_n rises
T_OFF_BREAK = 30         # the same after a frame broken off with SCK away from idle
WIN = (5, 8)             # MISO changes this long after a shifting edge, never else
SU, HD = 2, 1            # so it is stable from 2 cycles before a sampling edge to 1 after

STACK = "spi:clk=sck:mosi=mosi:miso=miso:cs=cs:cpol=%d:cpha=%d:cs_polarity=active-low:bitorder=msb-first:wordsize=8"


def sampling_level(mode):
    """SCK after a sampling edge: 1 (rising) in modes 0 and 3, 0 in 1 and 2
    (KS.3: the decoder's own table)."""
    return 1 if mode in (0, 3) else 0


def to_bytes(bits):
    out = []
    for i in range(0, len(bits) - len(bits) % 8, 8):
        v = 0
        for b in bits[i:i + 8]:
            v = (v << 1) | b
        out.append(v)
    return out


# ---------------------------------------------------------------- the master

class Frame:
    def __init__(self, data, nbits, half_bit, select):
        self.data = list(data)
        self.nbits = nbits              # whole bits clocked (both edges with CS_n low)
        self.half_bit = half_bit        # then one more leading edge, and CS_n rises before the trailing one
        self.select = select            # False: CS_n stays high (traffic for another target)
        self.cs_fall = self.cs_rise = None
        self.off = self.ret = None      # broken off: CS_n's rise after the lone leading edge, SCK's return after that
        self.samp = []                  # (cycle, MOSI bit) of every sampling edge with CS_n low
        self.shift = []                 # cycle of every shifting edge with CS_n low
        self.first_edge = None

    @property
    def sent(self):
        """The whole bytes clocked on MOSI."""
        return self.data[:self.nbits // 8]

    @property
    def aborted(self):
        return self.select and (self.nbits % 8 != 0 or self.half_bit)


class Master:
    """An SPI master in one clock mode as a schedule of pad changes, played
    by calling it before each cycle: master(rig) uses rig.cycle and
    rig.set_ext only. CPOL is SCK's idle level. CPHA 0: a MOSI bit goes on
    the line at the shifting (trailing) edge before it, the first at CS_n's
    fall, and is sampled at the leading edge. CPHA 1: it goes on the line at
    the leading edge and is sampled at the trailing edge. `harsh`: a bit
    stays only MOSI_HOLD cycles after its sampling edge, then MOSI is the
    opposite level until the next bit goes out."""

    def __init__(self, mode, half=HALF_MIN, parity=0, harsh=False, limits=None, start=START):
        self.mode, self.cpol, self.cpha = mode, mode >> 1, mode & 1
        self.half, self.harsh = half, harsh
        self.lim = dict(limits or LIMITS[mode])
        self.frames = []
        self.changes = [(0, SCK, self.cpol), (0, MOSI, 0), (0, CS, 1)]
        self._i = 0
        self._free = start + ((start ^ parity) & 1)     # the earliest next CS_n fall
        self._last_rise = None
        self._last_aborted = False
        self.end = 0

    def frame(self, data, bits=None, half_bit=False, select=True, gap=None, setup=None, hold=None,
              half=None, ret=RETURN, off=None):
        """Schedule a frame and return it. `bits`: whole bits clocked (default
        all); `half_bit`: one more leading edge (the frame is broken off),
        CS_n rises `off` cycles later (1 to half - 1; default the middle of
        the pulse) and SCK returns to idle `ret` cycles after that (1 or 2);
        `gap`: CS_n high before this frame (default: the minimum, after an
        aborted frame the minimum after an abort). In a CPHA 1 mode the bit
        put on MOSI at the lone leading edge has no sampling edge; with
        `harsh` it stays until MOSI_HOLD cycles after SCK is back at idle."""
        lim, H = self.lim, half or self.half
        allbits = [(b >> (7 - i)) & 1 for b in data for i in range(8)]
        n = len(allbits) if bits is None else bits
        assert 0 <= n <= len(allbits) and (not half_bit or n < len(allbits)) and (n or half_bit)
        fr = Frame(data, n, half_bit, select)
        if self._last_rise is None:
            t0 = self._free
        else:
            t0 = self._last_rise + (gap if gap is not None else lim["abort" if self._last_aborted else "idle"])
        put = self.changes.append
        idle, act = self.cpol, 1 - self.cpol
        fr.cs_fall = t0
        if select:
            put((t0, CS, 0))
        if self.cpha == 0:
            put((t0, MOSI, allbits[0]))
        elif self.harsh:
            put((t0, MOSI, 1 - allbits[0]))
        e = t0 + (setup if setup is not None else lim["setup"])
        fr.first_edge = e
        last = e
        for i in range(n + (1 if half_bit else 0)):
            lead, trail = e, e + H
            whole = i < n
            put((lead, SCK, act))
            if self.cpha == 0:
                fr.samp.append((lead, allbits[i]))
                if self.harsh:
                    put((lead + MOSI_HOLD, MOSI, 1 - allbits[i]))
                if whole:
                    fr.shift.append(trail)
                    if i + 1 < len(allbits):
                        put((trail, MOSI, allbits[i + 1]))
            else:
                fr.shift.append(lead)
                put((lead, MOSI, allbits[i]))
                if whole:
                    fr.samp.append((trail, allbits[i]))
                    if self.harsh:
                        put((trail + MOSI_HOLD, MOSI, 1 - allbits[i]))
            if whole:
                put((trail, SCK, idle))
                last = trail
                e = trail + H
            else:
                last = lead
        if half_bit:
            fr.off = max(1, H // 2) if off is None else off
            fr.ret = ret
            assert 1 <= fr.off <= H - 1 and ret in RETURNS
            rise = last + fr.off
            put((rise + ret, SCK, idle))
            if self.cpha == 1 and self.harsh:
                put((rise + ret + MOSI_HOLD, MOSI, 1 - allbits[n]))
        else:
            rise = last + (hold if hold is not None else lim["hold"])
        fr.cs_rise = rise
        if select:
            put((rise, CS, 1))
        self._last_rise, self._last_aborted = rise, fr.aborted
        self.end = max(self.end, rise + (ret if half_bit else 0))
        self.frames.append(fr)
        return fr

    def __call__(self, rig):
        c = rig.cycle
        ch = self.changes
        if self._i == 0 or len(ch) != getattr(self, "_n", None):
            done = ch[:self._i]
            rest = sorted(ch[self._i:], key=lambda x: x[0])
            ch[:] = done + rest
            self._n = len(ch)
        while self._i < len(ch) and ch[self._i][0] <= c:
            _, pin, v = ch[self._i]
            rig.set_ext(pin, v)
            self._i += 1

    def edges(self, pin):
        """The pad as the master drives it: [(cycle, level), ...]."""
        out = []
        for c, p, v in sorted(self.changes, key=lambda x: x[0]):
            if p != pin:
                continue
            if out and out[-1][0] == c:
                out.pop()
            if not out or out[-1][1] != v:
                out.append((c, v))
        return out

    @property
    def selected(self):
        return [f for f in self.frames if f.select]


View = collections.namedtuple("View", "cs_fall cs_rise half_bit samp shift")


def edges_as(ms, mode):
    """The selected frames of the master `ms` with the sampling and shifting
    edges clock mode `mode` gives them, read off the pads and not off the
    master's own book: every SCK edge with CS_n low is a sampling edge if
    SCK goes to the mode's sampling level (KS.3) and a shifting edge if
    not. samp holds (cycle, MOSI's level in that cycle). For the master's
    own mode this is what its frames hold (test_spi_slave_selfcheck_master);
    for the mode of the same CPOL and the other CPHA the two kinds of edge
    change places."""
    sck, mosi = ms.edges(SCK), ms.edges(MOSI)
    lvl = sampling_level(mode)
    out = []
    for fr in ms.selected:
        samp, shift = [], []
        for c, v in sck:
            if fr.cs_fall <= c < fr.cs_rise and c > 0:
                if v == lvl:
                    samp.append((c, [x for t, x in mosi if t <= c][-1]))
                else:
                    shift.append(c)
        out.append(View(fr.cs_fall, fr.cs_rise, fr.half_bit, samp, shift))
    return out


# ---------------------------------------------------------------- running

class Obs:
    """What a run showed: MISO's level and whether the core drove it, in
    every cycle, and the outbox bytes the host read."""

    def __init__(self):
        self.miso, self.drv, self.out = [], [], []
        self.unsent = 0

    def miso_edges(self):
        out = []
        for c, v in enumerate(self.miso):
            if not out or out[-1][1] != v:
                out.append((c, v))
        return out


def play(rig, ms, pushes=(), drain_from=0, tail=TAIL):
    """Run until `tail` cycles after the master's last CS_n rise. `pushes`:
    (cycle, byte) reply bytes; each goes into thread 0's inbox before that
    cycle (so the thread can see it in that cycle), or as soon after as the
    inbox has room. The host reads the outbox empty after every cycle from
    cycle `drain_from` on."""
    obs = Obs()
    q = collections.deque(sorted(pushes, key=lambda p: p[0]))
    m = rig.m
    end = ms.end + tail
    while rig.cycle < end:
        c = rig.cycle
        while q and q[0][0] <= c and m.host_inbox_push(0, q[0][1]):
            q.popleft()
        ms(rig)
        obs.miso.append(rig.level(MISO))
        obs.drv.append(bool(rig.driven(MISO)))
        m.step()
        if c >= drain_from:
            while True:
                b = m.host_outbox_pop(0)
                if b is None:
                    break
                obs.out.append(b)
    obs.unsent = len(q)
    return obs


def received(fr, obs):
    """The whole bytes the master reads on MISO: its level in the cycle of
    each sampling edge."""
    return to_bytes([obs.miso[e] for e, _ in fr.samp if e < len(obs.miso)])


def timing_faults(ms, obs, as_mode=None, limit=8):
    """TASK.md "The target", measured on the pads. Returns the faults (the
    first `limit` of them). `as_mode`: the recording is judged with the
    edges of that clock mode instead of the master's own (edges_as)."""
    f = []
    n = len(obs.miso)
    may = [False] * n
    must = [False] * n
    sel = ms.selected if as_mode is None else edges_as(ms, as_mode)
    for fr in sel:
        off = fr.cs_rise + (T_OFF_BREAK if fr.half_bit else T_OFF)
        for c in range(fr.cs_fall + 1, min(off, n)):
            may[c] = True
        for c in range(fr.cs_fall + T_ON, min(fr.cs_rise, n)):
            must[c] = True
    rises = [fr.cs_rise for fr in sel]
    for c in range(n):
        if obs.drv[c] and not may[c]:
            before = [r for r in rises if r <= c]
            f.append("MISO driven with CS_n high at cycle %d (%s)" % (
                c, "%d cycles after CS_n rose" % (c - before[-1]) if before else "before the first frame"))
            break
    for fr in sel:
        late = [c for c in range(fr.cs_fall + T_ON, min(fr.cs_rise, n)) if not obs.drv[c]]
        if late:
            f.append("MISO not driven %d cycles after CS_n fell (frame at %d)" % (late[0] - fr.cs_fall, fr.cs_fall))
        for c in range(fr.cs_fall + T_ON + 1, min(fr.cs_rise, n)):
            if obs.miso[c] == obs.miso[c - 1]:
                continue
            s = [x for x in fr.shift if x < c]
            d = c - s[-1] if s else None
            if d is None or not WIN[0] <= d <= WIN[1]:
                p = [x for x, _ in fr.samp if x < c]
                f.append("MISO changed at cycle %d: %s shifting edge, %s sampling edge (frame at %d)" % (
                    c, "%d cycles after the last" % d if s else "before the first",
                    "%d after the last" % (c - p[-1]) if p else "before the first", fr.cs_fall))
        for e, _ in fr.samp:
            if e + HD >= n:
                continue
            w = obs.miso[e - SU:min(e + HD, fr.cs_rise - 1) + 1]     # (a broken-off frame: until CS_n rises)
            if not obs.drv[e] or min(w) != max(w):
                f.append("MISO not driven and stable from %d cycles before to %d after the sampling edge at %d"
                         % (SU, HD, e))
    return f[:limit]


def content_faults(ms, obs, replies, outbox=None):
    """The master read `replies` (one list per selected frame) and the
    outbox holds the whole MOSI bytes of the selected frames (or `outbox`)."""
    f = []
    sel = ms.selected
    assert len(replies) == len(sel)
    for k, (fr, want) in enumerate(zip(sel, replies)):
        got = received(fr, obs)
        if isinstance(want, tuple):
            if got not in [list(w) for w in want]:
                f.append("frame %d: the master read %s on MISO, not one of %s" % (
                    k, bytes(got).hex(), " or ".join(bytes(w).hex() for w in want)))
        elif got != list(want):
            f.append("frame %d: the master read %s on MISO, not %s" % (k, bytes(got).hex(), bytes(want).hex()))
    want = [b for fr in sel for b in fr.sent] if outbox is None else list(outbox)
    if obs.out != want:
        f.append("outbox %s, not %s" % (bytes(obs.out).hex(), bytes(want).hex()))
    if obs.unsent:
        f.append("%d reply bytes never fitted in the inbox" % obs.unsent)
    return f


# ---------------------------------------------------------------- sigrok

def pad_edges(ms, obs):
    return {"sck": ms.edges(SCK), "mosi": ms.edges(MOSI), "cs": ms.edges(CS), "miso": obs.miso_edges()}


def decoded(vcd, mode):
    """(MOSI bytes per CS_n-low time, MISO bytes per CS_n-low time, problems)
    as sigrok's `spi` reads the recording in `mode`. A problem is a warning
    of the decoder, or its rows of bytes and of transfers not agreeing."""
    anns = pj.decode(vcd, [STACK % (mode >> 1, mode & 1)])
    mosi = [[int(x, 16) for x in t.split()] for t in pj.texts(anns, "MOSI transfers")]
    miso = [[int(x, 16) for x in t.split()] for t in pj.texts(anns, "MISO transfers")]
    problems = ["warning: " + t for t in pj.texts(anns, "Other")]
    for row, frames in (("MOSI data", mosi), ("MISO data", miso)):
        if [int(t, 16) for t in pj.texts(anns, row)] != [b for f in frames for b in f]:
            problems.append("the rows %s and its transfers differ" % row)
    return mosi, miso, problems


def sigrok_faults(vcd, mode, mosi_want, miso_want, whole_only=False):
    """`whole_only`: CS_n-low times with no whole byte are left out on both
    sides (the RTL case: a proto_judge recording starts before the master's
    first call, with the ui pins at 0, so with CS_n low for one cycle)."""
    mosi, miso, problems = decoded(vcd, mode)
    if whole_only:
        mosi, miso = [t for t in mosi if t], [t for t in miso if t]
        mosi_want, miso_want = [t for t in mosi_want if t], [t for t in miso_want if t]
    f = ["sigrok spi: " + p for p in problems[:3]]
    if mosi != mosi_want:
        f.append("sigrok spi (mode %d) read MOSI %s, sent %s" % (mode, mosi, mosi_want))
    if miso != miso_want:
        f.append("sigrok spi (mode %d) read MISO %s, the replies were %s" % (mode, miso, miso_want))
    return f


# ---------------------------------------------------------------- the device under test

def fw_file():
    path = pj.fw_path(FW)
    assert os.path.exists(path), "the firmware %s does not exist (looked for %s)" % (FW, path)
    return path


def fw_rig(mode, clk_hz=pj.CLOCKS[0], path=None):
    """The firmware built for `mode` on the golden model, thread 0 started."""
    return pj.Rig(path or fw_file(), clk_hz, {"SPI_MODE": mode})


class Target:
    """The judge's own target: the rules of TASK.md as a Python model with
    the golden model's pad and host interface (cycle, ext_ui, ext_uio,
    uio_oe, pad(), step(), host_inbox_push, host_outbox_pop), so that the
    judge's checks can be shown to pass on a right target and to fail on a
    wrong one without any firmware. It is not written from the firmware.

    d_out: MISO changes this long after a shifting edge; d_in: MOSI is read
    this long after a sampling edge; t_on, t_off: MISO on and off the bus;
    restage: a reply byte is staged again this long after an aborted frame.
    It does only what TASK.md promises: a reply byte counts as queued for
    the first byte of a frame if it was in the inbox QUEUE_LEAD cycles
    before CS_n fell, and for a following byte if it was there at the
    shifting edge that puts bit 0 on MISO.

    fault: "sample_edge" (MISO changes after the sampling edge), "flip" (one
    reply bit wrong), "early_take" (the next reply byte is taken at the
    first edge of a byte), "keep_partial" (an aborted byte is carried into
    the next frame), "count_high" (SCK edges count with CS_n high).
    "report_lone8" (CPHA 1: a byte whose eighth bit was broken off is
    reported whenever SCK comes back).
    lone_keeps: a byte of which only the first edge came keeps its reply
    byte staged (TASK.md leaves that open; by default it is used up).
    lone8_reports: CPHA 1: a byte whose eighth bit was broken off is
    reported where TASK.md leaves that open (SCK back 1 cycle after CS_n
    rose); by default it never is."""

    def __init__(self, mode, d_out=6, d_in=4, t_on=12, t_off=20, restage=44, fault=None, lone_keeps=False,
                 lone8_reports=False):
        self.lone_keeps, self.lone8_reports = lone_keeps, lone8_reports
        self.broke8 = None                      # (cycle CS_n rose, the 7 bits sampled)
        self.cpol, self.cpha = mode >> 1, mode & 1
        self.d_out, self.d_in, self.t_on, self.t_off, self.restage = d_out, d_in, t_on, t_off, restage
        self.fault = fault
        self.cycle = 0
        self.ext_ui, self.ext_uio = 0, 0xFF
        self.uio_oe = self.uio_out = 0
        self.inbox = collections.deque()        # (byte, first cycle it can be seen)
        self.outbox = collections.deque()
        self.prev = (self.cpol, 1)
        self.mosi = []
        self.todo, self.reads = [], []          # (cycle, epoch or None, function)
        self.epoch = 0
        self.cur = self.nxt = None              # (byte, is the filler)
        self.k = 0                              # SCK edges of the current byte
        self.bits = []
        self.hold_until = 0
        self.pending = None
        self.taken = 0

    # the golden model's interface
    def pad(self):
        uio = ((self.uio_out & self.uio_oe) | (self.ext_uio & ~self.uio_oe)) & 0xFF
        return uio | ((self.ext_ui & 0xFF) << 8)

    def host_inbox_push(self, tid, byte):
        if tid != 0 or len(self.inbox) >= 16:
            return False
        self.inbox.append((byte & 0xFF, self.cycle))
        return True

    def host_outbox_pop(self, tid):
        return self.outbox.popleft() if tid == 0 and self.outbox else None

    # the target
    def _take(self, horizon):
        if self.inbox and self.inbox[0][1] <= horizon:
            b = self.inbox.popleft()[0]
            self.taken += 1
            if self.fault == "flip" and self.taken == 2:
                b ^= 0x08
            return (b, False)
        return None

    def _stage(self, c, horizon):
        if c < self.hold_until:
            return
        if self.cur is None or self.cur[1]:
            self.cur = self._take(horizon) or self.cur or (FILL, True)

    def _at(self, cycle, fn, keep=False, read=False):
        """Do fn so that its effect is on the pads in `cycle` (read: in
        `cycle`, after MOSI of that cycle is known). Dropped if CS_n changes
        first, unless keep."""
        (self.reads if read else self.todo).append((cycle, None if keep else self.epoch, fn))

    def _miso(self, bit):
        def f():
            self.uio_out = (self.uio_out & ~1) | bit
        return f

    def _out(self, c, bit):
        f = self._miso(bit)
        if self.fault == "sample_edge":
            self.pending = f                    # goes out after the next sampling edge instead
        else:
            self._at(c + self.d_out, f)

    def _take_next(self, c):
        def f():
            if self.nxt is None:
                self.nxt = self._take(c) or (FILL, True)
        self._at(c + self.d_out, f)

    def _next_byte(self):
        self.cur, self.nxt = self.nxt or (FILL, True), None
        self.k, self.bits = 0, []

    def _report(self, bits):
        if len(self.outbox) < 16:
            self.outbox.append(to_bytes(bits[:8])[0])

    def _edge(self, c, leading):
        shifting = leading if self.cpha else not leading
        self.k += 1
        if self.k == 1 and self.fault == "early_take" and self.nxt is None:
            self.nxt = self._take(c) or (FILL, True)
        b = self.cur[0]
        if not shifting:
            bits = self.bits
            final = self.cpha == 1 and self.k >= 16

            def sample():
                bits.append(self.mosi[-1])
                if final:
                    self._report(bits)
            self._at(c + self.d_in, sample, keep=True, read=True)
            if self.pending:
                self._at(c + self.d_out, self.pending)
                self.pending = None
            if final:
                self._next_byte()
        elif self.cpha == 0:
            m = self.k // 2                     # trailing edges of this byte, 1..8
            if m < 8:
                self._out(c, (b >> (7 - m)) & 1)
                if m == 7:
                    self._take_next(c)
            else:
                self._report(self.bits)
                self._next_byte()
                self._out(c, (self.cur[0] >> 7) & 1)
        else:
            m = (self.k + 1) // 2               # leading edges of this byte, 1..8
            self._out(c, (b >> ((8 - m) & 7)) & 1)
            if m == 8:
                self._take_next(c)

    def step(self):
        c = self.cycle
        sck, mosi, cs = (self.ext_ui >> 3) & 1, (self.ext_ui >> 4) & 1, (self.ext_ui >> 5) & 1
        self.mosi.append(mosi)
        p_sck, p_cs = self.prev
        for a in [a for a in self.reads if a[0] == c]:
            a[2]()
        self.reads = [a for a in self.reads if a[0] > c]
        if p_cs == 1 and cs == 0:                               # selected
            self._stage(c, c - QUEUE_LEAD)
            self.cur = self.cur or (FILL, True)
            if self.fault != "keep_partial":
                self.k, self.bits = 0, []
            self.epoch += 1
            self.broke8 = None
            bit = (self.cur[0] >> 7) & 1

            def on():
                self.uio_oe |= 1
                self.uio_out = (self.uio_out & ~1) | bit
            self._at(c + self.t_on, on)
        elif p_cs == 0 and cs == 1:                             # deselected
            self.epoch += 1
            self.pending = None
            if self.cpha == 1 and self.k == 15:                 # the eighth leading edge came, no trailing edge
                self.broke8 = (c, list(self.bits))
            if self.k == 1 and self.lone_keeps:
                self.k, self.bits = 0, []
            elif self.k > 0 and self.fault != "keep_partial":   # in mid-byte: the reply byte is used up
                self.cur, self.nxt = self.nxt, None
                self.k, self.bits = 0, []
                self.hold_until = c + self.restage

            def off():
                self.uio_oe &= ~1
            self._at(c + self.t_off, off, keep=True)
        elif cs == 1:
            self._stage(c, c - QUEUE_LEAD)
            if sck != p_sck and self.broke8:
                rose, bits = self.broke8
                self.broke8 = None
                if self.fault == "report_lone8" or (self.lone8_reports and c - rose == 1):
                    self._report(bits + [mosi])
            if self.fault == "count_high" and sck != p_sck and self.cur:
                self._edge(c, sck != self.cpol)
        elif sck != p_sck:
            self._edge(c, sck != self.cpol)
        self.prev = (sck, cs)
        self.cycle = c + 1
        for a in [a for a in self.todo if a[0] == c + 1]:      # what is on the pads in the next cycle
            if a[1] in (None, self.epoch):
                a[2]()
        self.todo = [a for a in self.todo if a[0] > c + 1]


class ModelRig(pj.Rig):
    """proto_judge.Rig around the judge's Target instead of a firmware."""

    def __init__(self, target, clk_hz=pj.CLOCKS[0]):
        self.clk_hz = int(clk_hz)
        self.m = target
        self.host_gap = 0
        self.models = []
        self.feed = {0: collections.deque(), 1: collections.deque()}
        self._next_push = {0: 0, 1: 0}
        self.out = {0: [], 1: []}
        self.out_at = {0: [], 1: []}
        self.trace = [(0, target.pad())]


def model_rig(mode, clk_hz=pj.CLOCKS[0], **kw):
    return ModelRig(Target(mode, **kw), clk_hz)


# ---------------------------------------------------------------- scenarios
# Each takes new(mode) -> rig and returns the faults it found (none: pass).

def messages(seed=1):
    """Five frames of 1 to 6 random bytes and as many reply bytes."""
    rng = random.Random(seed)
    tx = [[rng.randrange(256) for _ in range(rng.randrange(1, 7))] for _ in range(5)]
    rx = [[rng.randrange(256) for _ in f] for f in tx]
    return tx, rx


class Run:
    def __init__(self, rig, ms, obs, tx, rx):
        self.rig, self.ms, self.obs, self.tx, self.rx = rig, ms, obs, tx, rx

    def vcd(self, path, edges=None):
        sig = pad_edges(self.ms, self.obs)
        sig.update(edges or {})
        return pj.write_vcd(path, self.rig.clk_hz, sig, len(self.obs.miso))


def run_frames(new, mode, half=HALF_MIN, parity=0, harsh=False, jitter=False, seed=1):
    """The frames of messages() with every reply queued before the run (the
    host keeps the inbox filled), at the minimum limits of TASK.md's
    table. `jitter`: every second frame one cycle above each minimum."""
    tx, rx = messages(seed)
    rig = new(mode)
    ms = Master(mode, half, parity, harsh)
    lim = ms.lim
    for k, data in enumerate(tx):
        if jitter and k % 2:
            ms.frame(data, gap=lim["idle"] + 1, setup=lim["setup"] + 1, hold=lim["hold"] + 1)
        else:
            ms.frame(data)
    obs = play(rig, ms, [(0, b) for f in rx for b in f])
    return Run(rig, ms, obs, tx, rx)


def sc_frames(new, mode, half=HALF_MIN, parity=0, harsh=False, jitter=False):
    r = run_frames(new, mode, half, parity, harsh, jitter)
    return content_faults(r.ms, r.obs, r.rx) + timing_faults(r.ms, r.obs)


def sc_filler_and_late_reply(new, mode, parity=0):
    """No reply queued: the filler. A reply queued QUEUE_LEAD cycles before
    CS_n falls replaces the staged filler. A reply queued during a frame's
    first byte, right after its first SCK edge or as late as the shifting
    edge that puts the byte's bit 0 on MISO, is the frame's second byte."""
    rig = new(mode)
    ms = Master(mode, parity=parity)
    ms.frame([0x11, 0x22])
    b = ms.frame([0x33, 0x44, 0x55], gap=120)
    c = ms.frame([0x66, 0x77, 0x88], gap=120)
    bit0 = c.shift[6] if ms.cpha == 0 else c.shift[7]       # 7th trailing or 8th leading edge
    pushes = [(b.cs_fall - QUEUE_LEAD, 0x42), (b.first_edge + 1, 0x99),
              (c.cs_fall - QUEUE_LEAD, 0xA7), (bit0, 0x5C)]
    obs = play(rig, ms, pushes)
    want = [[FILL, FILL], [0x42, 0x99, FILL], [0xA7, 0x5C, FILL]]
    return content_faults(ms, obs, want) + timing_faults(ms, obs)


ABORT_BITS = (1, 3, 7, 9, 12, 15)
ABORT_HALF_BITS = (2, 6, 7, 11, 14, 15)         # CPHA 1: whole bits before the lone leading edge
REPLIES = [0xA1, 0xB2, 0xC3, 0xD4]


def may_report(fr):
    """CPHA 1, a frame broken off at the leading edge of a byte's eighth
    bit: TASK.md lets that byte be reported or not if SCK is back exactly
    1 cycle after CS_n rose (a thread that looks at CS_n and SCK in turn,
    one pin every second cycle, takes that for a frame that ended 2 cycles
    after its eighth trailing edge in one alignment of four). With SCK
    back 2 cycles after CS_n rose it must not be reported."""
    return fr.half_bit and (fr.nbits + 1) % 8 == 0 and fr.ret == 1


def sc_aborted_frame(new, mode, bits, half_bit=False, short_gap=False, parity=0, half=HALF_MIN, harsh=False,
                     ret=RETURN, off=None):
    """CS_n rises in mid-byte: the partial byte is not reported, its reply
    byte is used up, the next frame starts on a byte boundary with the next
    reply byte. With only the ordinary gap after the abort (`short_gap`)
    the next frame's first reply byte may be the filler instead. With
    `half_bit` (CPHA 1 modes) the frame is broken off: one more leading
    edge, CS_n up `off` cycles later, SCK back `ret` cycles after that."""
    rig = new(mode)
    ms = Master(mode, half, parity, harsh)
    bad = ms.frame([0x5A, 0xC3], bits=bits, half_bit=half_bit, ret=ret, off=off)
    ms.frame([0x12, 0x34], gap=ms.lim["idle"] if short_gap else None)
    obs = play(rig, ms, [(0, b) for b in REPLIES])
    whole = bits // 8
    rest = REPLIES[whole + 1:]
    good = (rest[:2], [FILL, rest[0]]) if short_gap else rest[:2]
    box = bad.sent + [0x12, 0x34]
    if ms.cpha == 1 and may_report(bad) and obs.out == bad.data[:whole + 1] + [0x12, 0x34]:
        box = obs.out
    return content_faults(ms, obs, [REPLIES[:whole], good], box) + timing_faults(ms, obs)


def sc_byte_boundary(new, mode):
    """A frame that ends on a byte boundary leaves the reply byte it had
    taken for a next byte staged: it is the next frame's first."""
    rig = new(mode)
    ms = Master(mode)
    ms.frame([0xEE])
    ms.frame([0xDD, 0xCC])
    ms.frame([0xBB])
    obs = play(rig, ms, [(0, b) for b in (1, 2, 3)])
    return content_faults(ms, obs, [[1], [2, 3], [FILL]]) + timing_faults(ms, obs)


def sc_foreign_traffic(new, mode):
    """SCK and MOSI move with CS_n high, before a frame and between two:
    nothing is received, MISO is never driven, no reply byte is used."""
    rig = new(mode)
    ms = Master(mode)
    ms.frame([0xDE, 0xAD, 0xBE, 0xEF], select=False)
    ms.frame([0x01])
    ms.frame([0x55, 0xAA], select=False)
    ms.frame([0x02, 0x03])
    obs = play(rig, ms, [(0, b) for b in (0x77, 0x78, 0x79)])
    return content_faults(ms, obs, [[0x77], [0x78, 0x79]]) + timing_faults(ms, obs)


BREAK_BITS = (1, 4, 8, 13, 16)                  # the bit whose leading edge is the last edge


def sc_break_off(new, mode, n, ret=RETURN, off=None, half=HALF_MIN, parity=0, harsh=False, seen=None):
    """CS_n rises `off` cycles after the leading edge of bit n, before its
    trailing edge; SCK is back at idle `ret` cycles later. The target
    leaves the frame and releases MISO, and the next frame is received
    whole, its replies in order. What TASK.md leaves open: if the lone edge
    was the first of a byte, that byte's reply byte is used up or still
    staged; in CPHA 0 modes (as today's mode 0 is judged) the next frame's
    first reply byte may be the filler, and a byte whose eighth bit was
    broken off may be reported or not; in CPHA 1 modes such a byte may be
    reported or not in the cases of may_report()."""
    rig = new(mode)
    ms = Master(mode, half, parity, harsh)
    replies = [0x10, 0x20, 0x30, 0x40]
    bad = ms.frame([0xFF, 0x00], bits=n - 1, half_bit=True, ret=ret, off=off)
    good = ms.frame([0x6B, 0x7C])
    obs = play(rig, ms, [(0, b) for b in replies])
    w = (n - 1) // 8                            # whole bytes before the broken-off bit
    read = replies[:len(bad.samp) // 8]         # CPHA 0: the master sampled bit n at its leading edge
    used = (w + 1, w) if (n - 1) % 8 == 0 else (w + 1,)
    want = [replies[j:j + 2] for j in used]
    boxes = [bad.data[:w] + good.data]
    if ms.cpha == 0:
        want += [[FILL, replies[j]] for j in used]
        boxes.append(bad.data[:n // 8] + good.data)
    elif may_report(bad):
        boxes.append(bad.data[:n // 8] + good.data)
    if seen is not None:
        seen.append(list(obs.out))
    return (content_faults(ms, obs, [read, tuple(want)], obs.out if obs.out in boxes else boxes[0])
            + timing_faults(ms, obs))


def break_points(half):
    """Where CS_n rises in a broken-off frame, in cycles after the lone
    leading edge: 1, 2, 3, 5, 8, the middle of the pulse and one cycle
    before the trailing edge was due."""
    return sorted({1, 2, 3, 5, 8, half // 2, half - 1})


def sweep(sc, quick=False):
    """sc(half=, off=, ret=, parity=) over every place CS_n may rise in a
    broken-off frame, SCK back 1 and 2 cycles later, on both parities, at
    the half periods BREAK_HALVES, each MOSI bit held only MOSI_HOLD
    cycles. Returns the faults of the first case that has any, with the
    case's numbers. `quick`: the middle of the pulse at the minimum half
    period only, parity 0."""
    for half in BREAK_HALVES[:1] if quick else BREAK_HALVES:
        for off in [half // 2] if quick else break_points(half):
            for ret in RETURNS:
                for parity in (0,) if quick else (0, 1):
                    f = sc(half=half, off=off, ret=ret, parity=parity, harsh=True)
                    if f:
                        return ["half period %d, CS_n up %d cycles after the leading edge, SCK back %d cycles after "
                                "that, parity %d:" % (half, off, ret, parity)] + f[:5]
    return []


def sc_full_outbox(new, mode):
    """17 bytes with nobody reading the outbox: the first 16 stay and the
    thread keeps following the clock (the master still reads its replies);
    once the host reads, the next frame arrives whole."""
    rig = new(mode)
    ms = Master(mode)
    data = list(range(0x40, 0x51))
    replies = [(0x91 + 7 * i) & 0xFF for i in range(16)]
    first = ms.frame(data)
    ms.frame([0xAB, 0xCD], gap=200)
    obs = play(rig, ms, [(0, b) for b in replies], drain_from=first.cs_rise + 100)
    return (content_faults(ms, obs, [replies + [FILL], [FILL, FILL]], data[:16] + [0xAB, 0xCD])
            + timing_faults(ms, obs))


def sc_long_frame(new, mode):
    """One frame of 40 bytes, more than either FIFO holds, with a host that
    keeps the inbox filled and the outbox read."""
    rig = new(mode)
    ms = Master(mode)
    data = [(37 * i + 5) & 0xFF for i in range(40)]
    reply = [(91 * i + 17) & 0xFF for i in range(40)]
    ms.frame(data)
    obs = play(rig, ms, [(0, b) for b in reply])
    return content_faults(ms, obs, [reply]) + timing_faults(ms, obs)


def sc_wrong_mode(new, mode, vcd=None):
    """The modes are different, shown on the build's own recording: the
    frames of messages() at the minimum half period under a master of the
    build's mode (nothing is asked of a build under a master of another
    mode). Judged with its own mode's edges the recording keeps rules 2
    and 3. Judged with the edges of the mode of the same CPOL and the other
    CPHA (mode ^ 1: the other sampling edge, so sampling and shifting edges
    change places) it breaks rule 2: MISO changes outside the 5 to 8
    cycles after that mode's shifting edges. With `vcd` (a path for the
    recording) sigrok's `spi` is run with that other mode's cpol and cpha:
    it must not read the recording's bytes, and from a CPHA 1 build's
    recording it must not read the reply bytes on MISO.

    From a CPHA 0 build's recording the decoder reads the same MISO bytes
    at the other edge whenever rule 2 is kept: a MISO bit stays until 5 to
    8 cycles after the shifting edge that follows its sampling edge, and
    the decoder takes the level at that edge. So the MISO half of the
    decoder check cannot be asked of a CPHA 0 build (today's mode 0 would
    fail it); what the decoder reads differently there is MOSI, the
    master's line, and the build is judged by rule 2 above."""
    other = mode ^ 1
    r = run_frames(new, mode)
    f = []
    if not [x for x in timing_faults(r.ms, r.obs, as_mode=other, limit=None) if x.startswith("MISO changed")]:
        f.append("the SPI_MODE=%d recording judged with mode %d's edges keeps rule 2: MISO changes only %d to %d "
                 "cycles after mode %d's shifting edges" % (mode, other, WIN[0], WIN[1], other))
    if vcd is not None:
        mosi, miso, _ = decoded(r.vcd(vcd), other)
        if (mosi, miso) == (r.tx, r.rx):
            f.append("sigrok spi with mode %d's cpol and cpha reads the SPI_MODE=%d recording the same" % (other, mode))
        elif mode & 1 and miso == r.rx:
            f.append("sigrok spi with mode %d's cpol and cpha reads the same MISO bytes from the SPI_MODE=%d "
                     "recording" % (other, mode))
    return f + ["judged with its own mode's edges: " + x for x in timing_faults(r.ms, r.obs, limit=3)]


# ---------------------------------------------------------------- the firmware's tests

def no(faults):
    assert not faults, "\n".join(faults[:6])


@pytest.mark.parametrize("mode", (None,) + MODES)
def test_spi_slave_fits(mode):
    """Assembles with no -D and with each SPI_MODE, in at most 256 words;
    no -D is mode 0; the image does not depend on CLK_HZ; --check-timing
    exits 0 and prints no LATE, UNBOUNDED or LIMIT line, waived or not."""
    path = fw_file()
    syms = {} if mode is None else {"SPI_MODE": mode}
    with open(path) as f:
        src = f.read()
    words = keyerasm.assemble(src, symbols=dict(syms))[0]
    assert words and max(words) < 256 and len(words) <= 256, "the program reaches word %d" % max(words)
    image = keyerasm.to_list(words)
    if mode is None:
        assert image == keyerasm.to_list(keyerasm.assemble(src, symbols={"SPI_MODE": 0})[0]), \
            "the build with no -D is not the SPI_MODE=0 build"
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    for k, v in syms.items():
        cmd += ["-D", "%s=%d" % (k, v)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    reports = [(p.returncode == 0, (p.stdout + p.stderr).strip())]
    for clk in pj.CLOCKS:
        img, _, n = pj.assemble(path, clk, syms)
        assert n <= 256 and img == image, "the image changes with CLK_HZ=%d" % clk
        reports.append(pj.check_timing(path, clk, syms))
    for ok, report in reports:
        assert ok, report
        bad = [ln for ln in report.splitlines() if ln.split() and ln.split()[0] in ("LATE", "UNBOUNDED", "LIMIT")]
        assert not bad, "\n".join(bad)


@pj.need_sigrok()
@pytest.mark.parametrize("parity", (0, 1))
@pytest.mark.parametrize("half", HALVES)
@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_decodes(mode, half, parity, tmp_path):
    """Five frames of 1 to 6 random bytes at 60 MHz: sigrok's spi, in the
    build's mode, reads the MOSI and MISO bytes of every frame, and the
    outbox holds the MOSI bytes."""
    r = run_frames(fw_rig, mode, half, parity)
    no(sigrok_faults(r.vcd(tmp_path / "s.vcd"), mode, r.tx, r.rx) + content_faults(r.ms, r.obs, r.rx))


@pj.need_sigrok()
@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_decodes_50mhz(mode, tmp_path):
    """The same at 50 MHz: the image is the same and every time is 20 ns
    per cycle instead of 16.7; the recording's time base does not matter."""
    r = run_frames(lambda m: fw_rig(m, pj.CLOCKS[1]), mode, HALF_MIN, mode & 1)
    no(sigrok_faults(r.vcd(tmp_path / "s.vcd"), mode, r.tx, r.rx) + content_faults(r.ms, r.obs, r.rx))


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_timing(mode):
    """At the minimum limits of TASK.md's table and at slower clocks, on
    both parities, with each MOSI bit held only 8 cycles after its sampling
    edge: every byte is read right, MISO changes only 5 to 8 cycles after a
    shifting edge, is on the bus 18 cycles after CS_n falls and off it 24
    cycles after CS_n rises."""
    for half in HALVES:
        for parity in (0, 1):
            f = sc_frames(fw_rig, mode, half, parity, harsh=True)
            assert not f, "half period %d, parity %d:\n%s" % (half, parity, "\n".join(f[:6]))
    for parity in (0, 1):
        f = sc_frames(fw_rig, mode, HALF_MIN, parity, harsh=True, jitter=True)
        assert not f, "one cycle above the minimums, parity %d:\n%s" % (parity, "\n".join(f[:6]))


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_filler_and_late_reply(mode):
    for parity in (0, 1):
        no(sc_filler_and_late_reply(fw_rig, mode, parity))


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_aborted_frame(mode):
    """Aborted after whole bits; in CPHA 1 modes also broken off at the
    leading edge of the bit after (sweep: wherever CS_n may rise)."""
    for bits in ABORT_BITS:
        f = sc_aborted_frame(fw_rig, mode, bits, parity=bits & 1)
        assert not f, "aborted after %d bits:\n%s" % (bits, "\n".join(f[:6]))
    if mode & 1:
        for bits in ABORT_HALF_BITS:
            f = sweep(lambda **kw: sc_aborted_frame(fw_rig, mode, bits, half_bit=True, **kw))
            assert not f, "aborted after %d bits and a leading edge:\n%s" % (bits, "\n".join(f))


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_aborted_frame_short_gap(mode):
    """The next frame only the ordinary gap after an abort: received whole;
    its first reply byte is the next one or the filler, never a mixture."""
    for bits in (3, 7, 12):
        f = sc_aborted_frame(fw_rig, mode, bits, short_gap=True)
        assert not f, "aborted after %d bits:\n%s" % (bits, "\n".join(f[:6]))


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_byte_boundary_keeps_the_staged_reply(mode):
    no(sc_byte_boundary(fw_rig, mode))


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_foreign_traffic(mode):
    no(sc_foreign_traffic(fw_rig, mode))


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_break_off_away_from_idle(mode):
    for n in BREAK_BITS:
        f = sweep(lambda **kw: sc_break_off(fw_rig, mode, n, **kw))
        assert not f, "broken off after the leading edge of bit %d:\n%s" % (n, "\n".join(f))


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_full_outbox_never_blocks(mode):
    no(sc_full_outbox(fw_rig, mode))


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_long_frame(mode):
    no(sc_long_frame(fw_rig, mode))


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_wrong_mode(mode, tmp_path):
    """The modes are different (sc_wrong_mode): the build's recording
    judged with the edges of the mode of the other CPHA breaks rule 2, and
    sigrok's spi at that other sampling edge does not read the same. The
    decoder half runs when sigrok and the pinned decoders are there (with
    KEYER_REQUIRE_SIGROK set it is an error if they are not)."""
    no(sc_wrong_mode(fw_rig, mode, tmp_path / "w.vcd" if pj.sigrok_ready() else None))


def broken_copies(r):
    """Two edited copies of a run's recording: MISO, then MOSI, inverted
    around the fourth sampling edge of the first frame."""
    e = r.ms.frames[0].samp[3][0]
    sig = pad_edges(r.ms, r.obs)
    return [{"miso": pj.invert(sig["miso"], e - 3, e + 3)}, {"mosi": pj.invert(sig["mosi"], e - 3, e + 3)}]


@pj.need_sigrok()
@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_broken(mode, tmp_path):
    r = run_frames(fw_rig, mode)
    no(sigrok_faults(r.vcd(tmp_path / "s.vcd"), mode, r.tx, r.rx))
    for k, edit in enumerate(broken_copies(r)):
        assert sigrok_faults(r.vcd(tmp_path / ("b%d.vcd" % k), edit), mode, r.tx, r.rx), \
            "sigrok read the same from the recording with %s inverted" % list(edit)[0]


# ---------------------------------------------------------------- self-checks (no firmware)

@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_selfcheck_master(mode):
    """The judge's master keeps to the limits TASK.md gives the master, and
    asks for no more: measured on its own schedule."""
    for half in HALVES:
        ms = Master(mode, half, harsh=True)
        for data in messages()[0]:
            ms.frame(data)
        lim = LIMITS[mode]
        sck, cs, mosi = ms.edges(SCK), ms.edges(CS), ms.edges(MOSI)
        assert sck[0] == (0, mode >> 1) and cs[0] == (0, 1) and cs[1][0] == START
        falls = [c for c, v in cs[1:] if v == 0]
        rises = [c for c, v in cs[1:] if v == 1]
        t = [c for c, _ in sck[1:]]
        assert min(b - a for a, b in zip(t, t[1:])) == half
        for k, (a, b) in enumerate(zip(falls, rises)):
            inside = [c for c in t if a <= c <= b]
            assert inside[0] - a == lim["setup"] and b - inside[-1] == lim["hold"]
            assert len(inside) == 16 * len(ms.frames[k].data)
            if k:
                assert a - rises[k - 1] == lim["idle"]
        for fr in ms.frames:
            lvl = dict(sck)
            assert all(lvl[e] == sampling_level(mode) for e, _ in fr.samp)
            for e, bit in fr.samp:
                seen = [v for c, v in mosi if c <= e][-1]
                nxt = [c for c, v in mosi if c > e]
                assert seen == bit and (not nxt or nxt[0] - e == MOSI_HOLD)
    # the edges read off the pads (edges_as) are the master's own in its mode, also in a frame aborted in
    # mid-byte or broken off, and change places in the mode of the other CPHA
    ms = Master(mode)
    ms.frame([0x5A, 0xC3])
    ms.frame([0x0F, 0xF0], bits=11)
    ms.frame([0x81, 0x7E], bits=4, half_bit=True, off=3, ret=1)
    ms.frame([0x99])
    for fr, own, swap in zip(ms.selected, edges_as(ms, mode), edges_as(ms, mode ^ 1)):
        assert (own.cs_fall, own.cs_rise, own.half_bit) == (fr.cs_fall, fr.cs_rise, fr.half_bit)
        assert own.samp == fr.samp and own.shift == fr.shift
        assert [e for e, _ in swap.samp] == fr.shift and swap.shift == [e for e, _ in fr.samp]


def test_spi_slave_selfcheck_mode0_conventions():
    """The judge counts cycles as the mode-0 test does. The repository's
    mode-0 master (tools/protomodels_spi_slave.py, not otherwise used here)
    plays the judge's own target at mode 0's limits and measures the same
    numbers the target was given: MISO's distance from the falling edge,
    its release after CS_n rises, and its turn-on after CS_n falls (which
    that model sees up to one cycle late, when the first level driven is
    the level its pull had); where it reports an error the judge does."""
    old = pytest.importorskip("protomodels_spi_slave")
    tx, rx = messages()

    def both(**kw):
        t = Target(0, **kw)
        lim = LIMITS[0]
        mm = old.SpiMasterModel(sck_ui_bit=3, mosi_ui_bit=4, csn_ui_bit=5, miso_pin=MISO, half=HALF_MIN,
                                cs_setup=lim["setup"], cs_hold=lim["hold"], cs_idle=lim["idle"],
                                setup=SU, hold=HD, t_dis=T_OFF)
        for b in [b for f in rx for b in f][:16]:
            assert t.host_inbox_push(0, b)
        frames = [mm.send(f, align=(k & 1, 2)) for k, f in enumerate(tx[:4])]
        extra = 60
        while mm.busy or extra:
            extra -= 0 if mm.busy else 1
            mm.on_cycle(t)
            t.step()
        assert [f.received for f in frames] == rx[:4] and list(t.outbox) == [b for f in tx[:4] for b in f]
        on = max(f.miso_on - f.cs_fall for f in frames)
        off = max(f.miso_off - f.cs_rise for f in frames)
        dist = {c - max(e for e in f.falling if e < c) for f in frames for c in f.miso_changes}
        r = run_frames(lambda m: model_rig(m, **kw), 0)
        return mm.errors, on, off, dist, timing_faults(r.ms, r.obs)

    for kw in (dict(d_out=6, t_on=12, t_off=20), dict(d_out=5, t_on=3, t_off=3), dict(d_out=8, t_on=17, t_off=24)):
        errors, on, off, dist, faults = both(**kw)
        assert not errors and not faults, (kw, errors, faults)
        assert dist == {kw["d_out"]} and off == kw["t_off"] and on in (kw["t_on"], kw["t_on"] + 1), (kw, on, off, dist)
    for kw in (dict(d_out=9), dict(t_off=25)):
        errors, on, off, dist, faults = both(**kw)
        assert errors and faults, (kw, errors, faults)
    errors, on, off, dist, faults = both(d_out=4)           # the mode-0 test catches this one by the distance
    assert dist == {4} and faults


@pj.need_sigrok()
@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_selfcheck_model(mode, tmp_path):
    """The judge's own target passes the decode and timing checks in every
    mode, at the fastest and slowest responses TASK.md allows; with MISO
    moved to the sampling edge, or one reply bit flipped, it fails."""
    k = 0
    for half, parity in ((10, 0), (10, 1), (11, 1), (37, 0)):
        for kw in (dict(), dict(d_out=5, d_in=2, t_on=3, t_off=3), dict(d_out=8, d_in=7, t_on=18, t_off=24)):
            r = run_frames(lambda m: model_rig(m, **kw), mode, half, parity, harsh=True)
            k += 1
            no(sigrok_faults(r.vcd(tmp_path / ("m%d.vcd" % k)), mode, r.tx, r.rx)
               + content_faults(r.ms, r.obs, r.rx) + timing_faults(r.ms, r.obs))
    r = run_frames(lambda m: model_rig(m, clk_hz=pj.CLOCKS[1]), mode)
    no(sigrok_faults(r.vcd(tmp_path / "m50.vcd"), mode, r.tx, r.rx))
    for n, edit in enumerate(broken_copies(r)):
        assert sigrok_faults(r.vcd(tmp_path / ("e%d.vcd" % n), edit), mode, r.tx, r.rx)
    r = run_frames(lambda m: model_rig(m, fault="sample_edge"), mode)
    assert timing_faults(r.ms, r.obs)
    assert sigrok_faults(r.vcd(tmp_path / "se.vcd"), mode, r.tx, r.rx)
    r = run_frames(lambda m: model_rig(m, fault="flip"), mode)
    assert not timing_faults(r.ms, r.obs)
    assert sigrok_faults(r.vcd(tmp_path / "fl.vcd"), mode, r.tx, r.rx) and content_faults(r.ms, r.obs, r.rx)


def scenarios(new, mode, quick=False):
    """Every firmware scenario on one device: {name: faults}. `quick`: the
    broken-off frames only as sweep(quick=True) runs them."""
    out = collections.OrderedDict()
    for half in HALVES:
        for parity in (0, 1):
            out["timing %d/%d" % (half, parity)] = sc_frames(new, mode, half, parity, harsh=True)
    out["timing jitter"] = sc_frames(new, mode, HALF_MIN, 1, harsh=True, jitter=True)
    for parity in (0, 1):
        out["late reply %d" % parity] = sc_filler_and_late_reply(new, mode, parity)
    for bits in ABORT_BITS:
        out["abort %d" % bits] = sc_aborted_frame(new, mode, bits, parity=bits & 1)
    if mode & 1:
        for bits in ABORT_HALF_BITS:
            out["abort %d.5" % bits] = sweep(lambda **kw: sc_aborted_frame(new, mode, bits, half_bit=True, **kw), quick)
    for bits in (3, 7, 12):
        out["short gap %d" % bits] = sc_aborted_frame(new, mode, bits, short_gap=True)
    out["byte boundary"] = sc_byte_boundary(new, mode)
    out["foreign"] = sc_foreign_traffic(new, mode)
    for n in BREAK_BITS:
        out["break-off %d" % n] = sweep(lambda **kw: sc_break_off(new, mode, n, **kw), quick)
    out["full outbox"] = sc_full_outbox(new, mode)
    out["long frame"] = sc_long_frame(new, mode)
    out["wrong mode"] = sc_wrong_mode(new, mode)
    return out


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_selfcheck_scenarios(mode):
    """The judge's own target passes every scenario the firmware is put
    through, at the fastest and slowest responses TASK.md allows (a target
    at the slow end that stages a reply only 47 cycles after an abort
    included), and whichever way it takes what TASK.md leaves open; each
    wrong target fails the scenario meant to catch it (those runs break
    frames off in the middle of the pulse only)."""
    slow = dict(d_out=8, d_in=7, t_on=18, t_off=24, restage=LIMITS[mode]["abort"] - 1)
    fast = dict(d_out=5, d_in=2, t_on=3, t_off=3, restage=0)
    for kw in (dict(), fast, slow, dict(lone_keeps=True), dict(lone8_reports=True, **slow)):
        bad = {k: v for k, v in scenarios(lambda m: model_rig(m, **kw), mode).items() if v}
        assert not bad, "%s: %s" % (kw, bad)

    def fails(names, **kw):
        res = scenarios(lambda m: model_rig(m, **kw), mode, quick=True)
        hit = [n for n in names if any(res[k] for k in res if k.startswith(n))]
        assert hit == list(names), "%s: only %s of %s failed" % (kw, hit, names)

    fails(["timing"], d_out=4)                      # MISO too soon after the shifting edge
    fails(["timing"], d_out=9)                      # and too late
    fails(["timing"], d_in=8)                       # MOSI read after the master let go of it
    fails(["timing"], t_on=19)
    fails(["timing"], t_off=25)
    fails(["break-off"], t_off=31)
    fails(["timing", "wrong mode"], fault="sample_edge")
    fails(["late reply"], fault="early_take")
    fails(["abort"], fault="keep_partial")
    fails(["abort"], restage=LIMITS[mode]["abort"] + 4)     # a reply staged too late after an abort
    fails(["foreign"], fault="count_high")
    if mode & 1:
        fails(["abort", "break-off"], fault="report_lone8")     # a broken-off eighth bit reported where it must not be


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_selfcheck_break_off(mode):
    """The broken-off frames. The master puts CS_n's rise and SCK's return
    where it was asked to, from 1 cycle after the leading edge to 1 cycle
    before the trailing edge was due. In CPHA 1 modes a target that never
    reports a byte whose eighth bit was broken off passes everywhere; one
    that reports it exactly where TASK.md leaves that open passes, and does
    report it there; one that always reports it fails exactly where TASK.md
    does not leave it open (SCK back 2 cycles after CS_n rose). In CPHA 0
    modes the three are the same target and pass."""
    for half in BREAK_HALVES:
        pts = break_points(half)
        assert pts[0] == 1 and pts[-1] == half - 1 and half // 2 in pts and {1, 2, 3, 5, 8} <= set(pts)
        for off in pts:
            for ret in RETURNS:
                for parity in (0, 1):
                    kw = dict(half=half, off=off, ret=ret, parity=parity, harsh=True)
                    ms = Master(mode, half, parity, True)
                    fr = ms.frame([0xFF, 0x00], bits=7, half_bit=True, ret=ret, off=off)
                    lead = fr.shift[-1] if mode & 1 else fr.samp[-1][0]
                    back = ms.edges(SCK)[-1]
                    assert fr.cs_rise == lead + off < lead + half and back == (fr.cs_rise + ret, mode >> 1)
                    if mode & 1:
                        assert [c for c, _ in ms.edges(MOSI) if c > lead] == [back[0] + MOSI_HOLD]
                    is_open = bool(mode & 1) and ret == 1
                    for n, sent in ((8, 1), (16, 2)):
                        for kind, told in ((dict(), False), (dict(lone8_reports=True), is_open),
                                           (dict(fault="report_lone8"), bool(mode & 1))):
                            seen = []
                            f = sc_break_off(lambda m: model_rig(m, **kind), mode, n, seen=seen, **kw)
                            assert (len(seen[0]) == sent + 2) == told, (kw, n, kind, seen)
                            assert bool(f) == (told and not is_open), (kw, n, kind, f)
                    if mode & 1:
                        for bits in (7, 15):
                            for kind, told in ((dict(), False), (dict(lone8_reports=True), is_open),
                                               (dict(fault="report_lone8"), True)):
                                f = sc_aborted_frame(lambda m: model_rig(m, **kind), mode, bits, half_bit=True, **kw)
                                assert bool(f) == (told and not is_open), (kw, bits, kind, f)


@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_selfcheck_wrong_mode(mode, tmp_path):
    """The wrong-mode check on the judge's own target. Its mode-k waveform
    judged as mode k passes and judged as mode k ^ 1 fails, at the middle,
    the fastest and the slowest responses TASK.md allows, so a right build
    passes the check. A target built for the other CPHA, and one with MISO
    on the sampling edge, both clocked by the mode-k master, keep rule 2
    under mode k ^ 1's edges, so the check fails on them. With sigrok: from
    a CPHA 1 target's recording the decoder at the other edge reads other
    MISO bytes; from a CPHA 0 target's it reads the same MISO bytes (why
    that is not asked) and other MOSI bytes; a CPHA 0 target that was to
    be CPHA 1 is read the same at the other edge, and the check says so."""
    sig = pj.sigrok_ready()
    n = 0

    def path():
        nonlocal n
        n += 1
        return tmp_path / ("w%d.vcd" % n) if sig else None

    for kw in (dict(), dict(d_out=5, d_in=2, t_on=3, t_off=3), dict(d_out=8, d_in=7, t_on=18, t_off=24)):
        def new(m):
            return model_rig(m, **kw)
        r = run_frames(new, mode)
        assert not timing_faults(r.ms, r.obs) and not timing_faults(r.ms, r.obs, as_mode=mode)
        assert timing_faults(r.ms, r.obs, as_mode=mode ^ 1), kw
        no(sc_wrong_mode(new, mode, path()))
        if sig:
            mosi, miso, _ = decoded(r.vcd(path()), mode ^ 1)
            if mode & 1:
                assert miso != r.rx
            else:
                assert miso == r.rx and mosi != r.tx
    for new in (lambda m: model_rig(m ^ 1), lambda m: model_rig(m, fault="sample_edge")):
        f = sc_wrong_mode(new, mode, path())
        assert [x for x in f if "keeps rule 2" in x] and [x for x in f if x.startswith("judged with its own")], f
    if sig and mode & 1:
        f = sc_wrong_mode(lambda m: model_rig(m ^ 1), mode, path())
        assert [x for x in f if x.startswith("sigrok spi")], f


@pj.need_sigrok()
@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_selfcheck_null(mode, tmp_path):
    """A firmware that is only `halt` fails the decode, content, timing and
    wrong-mode checks, and the RTL case's check."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    r = run_frames(lambda m: fw_rig(m, path=str(null)), mode)
    assert sigrok_faults(r.vcd(tmp_path / "n.vcd"), mode, r.tx, r.rx)
    assert content_faults(r.ms, r.obs, r.rx) and timing_faults(r.ms, r.obs)
    assert sc_wrong_mode(lambda m: fw_rig(m, path=str(null)), mode, tmp_path / "w.vcd")
    with pytest.raises(AssertionError):
        run_rtl_case(rtl_case(mode=mode), str(null))


# ---------------------------------------------------------------- the RTL case

def rtl_case(clk_hz=pj.CLOCKS[0], mode=3):
    """The nightly RTL run (test/test_catalogue.py): three frames and one
    aborted in mid-byte, at the minimum half period, on both parities.
    check() reads only the recording: sigrok's spi in the build's mode must
    read the MOSI and MISO bytes of every frame."""
    tx = [[0x9F, 0x01], [0x03, 0xA5, 0x5A], [0xF0, 0x0F], [0x12, 0x34]]
    replies = [0x81, 0x5A, 0x00, 0xFF, 0xC3, 0x3C, 0x7E, 0x99, 0x66]
    ms = Master(mode, HALF_MIN, parity=0)
    ms.frame(tx[0])
    ms.frame(tx[1], gap=ms.lim["idle"] + 1)                 # the other parity
    ms.frame(tx[2], bits=11)                                # aborted three bits into its second byte
    ms.frame(tx[3])
    mosi = [tx[0], tx[1], tx[2][:1], tx[3]]
    miso = [replies[0:2], replies[2:5], replies[5:6], replies[7:9]]     # 0x7E is used up by the abort

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            f = sigrok_faults(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), mode, mosi, miso, whole_only=True)
        assert not f, "\n".join(f)

    return dict(fw=FW, clk_hz=clk_hz, symbols={"SPI_MODE": mode}, inbox=replies, models=[ms],
                cycles=ms.end + TAIL, pins=PINS, check=check)


def rtl_cases(clk_hz=pj.CLOCKS[0]):
    """One case for each new mode."""
    return [rtl_case(clk_hz, mode) for mode in (1, 2, 3)]


def run_rtl_case(case, path=None):
    """A case on the golden model, the way test/test_catalogue.py runs it."""
    rig = pj.Rig(path or fw_file(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


@pj.need_sigrok()
@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_rtl_case(mode):
    """rtl_case() (mode 3), rtl_cases() (modes 1, 2, 3) and the same case
    for mode 0, on the golden model."""
    cases = {c["symbols"]["SPI_MODE"]: c for c in rtl_cases()}
    assert sorted(cases) == [1, 2, 3] and rtl_case()["symbols"] == {"SPI_MODE": 3}
    case = cases.get(mode) or rtl_case(mode=mode)
    assert len(case["inbox"]) <= 16 and case["cycles"] < 20000
    run_rtl_case(case)


@pj.need_sigrok()
@pytest.mark.parametrize("mode", MODES)
def test_spi_slave_selfcheck_rtl_case(mode):
    """The RTL case's check passes on the judge's own target, played the way
    the RTL run plays it (the recording is proto_judge's own, in which the
    master's edges appear one cycle after the pad cycle they were set for)."""
    case = rtl_case(mode=mode)
    rig = model_rig(mode)
    for b in case["inbox"]:
        assert rig.m.host_inbox_push(0, b)
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
