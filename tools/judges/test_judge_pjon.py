"""Judge T2-39: PJON over PJDL (tier 2, docs/catalogue.md), judged by
sigrok's stacked decoders `pjdl` (the PJDL link, mode 1) and `pjon` (the
PJON packet) at the pinned commit.

Keyer is a PJON device on a PJDL single-wire bus (uio4, pin 4). Thread 0
takes each packet's addressing bytes and payload from its inbox, frames it
(three sync pads, a sync pad before every byte, LSB first), inserts the
length and the meta CRC8 and appends the end CRC8 or CRC32 it computes.
When the header requests the synchronous acknowledgement it keeps the bus
busy with 11 us keep-busy bits and listens between them; this judge's
receiver model answers some frames with 6 (after the first, second or third
keep-busy bit) and lets one time out. The firmware reports each exchange in
its outbox. Facts KT39.n: facts.md; the writer's sheet is TASK.md.

What is checked:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing with no
  LATE, UNBOUNDED or LIMIT line (also with no -D);
- decodes: sigrok's pjdl + pjon read every field that was sent (receiver
  id, header, length, meta CRC, bus ids, sender id, port, payload, end CRC,
  the ACK), with no warning annotation; the outbox reports each exchange;
  the firmware never drives the line while the receiver answers;
- timing: what the decoder does not check, measured on the edges (pad and
  data bit tolerances of PJDL v5.0, keep-busy bits, listen windows, the
  response timeout, the idle before each frame);
- broken: a recording with one payload bit inverted makes pjon report a
  CRC mismatch;
- self-checks without firmware: the judge's own waveform passes and a broken
  copy fails; the receiver model answers that waveform as the waveform
  says; a firmware that only halts fails.
"""

import bisect
import os
import random
import subprocess
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "pjon.s"
LINE = 4                        # uio4, pin 4: the PJDL bus
PINS = {"line": LINE}
STACK = ["pjdl:data=line:mode=1", "pjon"]

DATA_US = 44                    # PJDL mode 1 data bit (KT39.2)
PAD_US = 116                    # PJDL v4.1 mode 1 pad bit (KT39.2; v5.0: 110 -5/+17, KT39.3)
PAD_WIN = (105, 127)            # v5.0 pad tolerance, exclusive (KT39.3)
NONET_TOL = (-5, 17)            # v5.0 data bit nonet tolerance, exclusive (KT39.3): the gap before a pad
EDGE_WIN = (-5, 13)             # an edge inside a byte, from its nominal time: v5.0's -5, and +13
                                # because the decoder waits only 13.5 us for the end of a high bit 7 (KT39.14)
KB_US = 11                      # keep-busy bit, 1/4 data bit (KT39.8)
KB_WIN = (9.5, 12.5)            # the decoder's short-bit window (KT39.13), inside v5.0's -5/+10
LISTEN_US = 26                  # twice the 13 us mode-1 latency (KT39.8, KT39.9)
LAT_US = 13                     # mode-1 latency (KT39.9)
EDGE_TOL_US = 1                 # keep-busy rises: on the 26 + 37 j us grid within 1 us
IDLE_US = (1000, 1500)          # low before each frame's first pad (KT39.6)
REPLY_US = (4, 10)              # the receiver model answers this long after a keep-busy fall
ACK = 6                         # KT39.11
RTL_CLK_HZ = 8_000_000          # nightly RTL run (F-005): 8 cycles a microsecond
PULLDOWN = 0xFF & ~(1 << LINE)  # the Rig's pull-ups, with the PJDL pull-down on uio4 (KT39.5)


# ---------------------------------------------------------------- packets

def crc8(data):
    """PJON CRC8 (KT39.15): polynomial 0x97, as the pinned decoder checks it."""
    c = 0
    for b in data:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ 0x97 if c & 1 else c >> 1
    return c


def crc32(data):
    """PJON CRC32 (KT39.16): reflected 0xEDB88320, init and final xor all ones."""
    c = 0xFFFFFFFF
    for b in data:
        c ^= b
        for _ in range(8):
            c = (c >> 1) ^ 0xEDB88320 if c & 1 else c >> 1
    return c ^ 0xFFFFFFFF


def _id_txt(b):
    return "NA" if b == 255 else "BC" if b == 0 else "%d" % b


class Msg:
    """One packet: what the host sends, the packet on the wire, what pjon
    should show, and how the receiver model answers. reply: None when no
    acknowledgement is requested, 0 when the receiver stays silent, k (1..3)
    when it answers after the k-th keep-busy bit, `delay_us` after its fall."""

    def __init__(self, rx, payload, tx_id=None, port=None, c32=False, ack=False,
                 rx_bus=None, tx_bus=None, reply=None, delay_us=6):
        shared = rx_bus is not None
        hdr = (shared << 0) | ((tx_id is not None) << 1) | (ack << 2) | ((port is not None) << 4) | (c32 << 5)
        rest = []
        if shared:
            rest += list(rx_bus)
        if tx_id is not None:
            if shared:
                rest += list(tx_bus)
            rest.append(tx_id)
        if port is not None:
            rest += [port >> 8, port & 0xFF]
        rest += list(payload)
        self.host = [2 + len(rest), rx, hdr] + rest
        self.L = 4 + len(rest) + (4 if c32 else 1)
        p = [rx, hdr, self.L]
        p.append(crc8(p))
        p += rest
        if c32:
            c = crc32(p)
            p += [(c >> 24) & 0xFF, (c >> 16) & 0xFF, (c >> 8) & 0xFF, c & 0xFF]
            end = "%08x" % c
        else:
            p.append(crc8(p))
            end = "%02x" % p[-1]
        self.packet = p
        self.ack = bool(ack)
        self.reply = reply if ack else None
        self.delay_us = delay_us
        self.out = ACK if (ack and reply) else 0
        flags = ["-", "-", "crc32" if c32 else "-", "svc_id" if port is not None else "-", "-",
                 "ack" if ack else "-", "tx_info" if tx_id is not None else "-", "bus_id" if shared else "-"]
        pl = " ".join("%02x" % b for b in payload)
        f = ["RX_ID %s" % _id_txt(rx), "CFG " + " ".join(flags),
             "LENGTH %d (PAYLOAD %d)" % (self.L, len(payload)), "META_CRC %02x" % p[3]]
        rel_rx, rel_tx = _id_txt(rx), None
        if shared:
            f.append("RX_BUS " + ".".join("%d" % b for b in rx_bus))
            rel_rx = "%s %s" % (".".join("%d" % b for b in rx_bus), rel_rx)
        if tx_id is not None:
            if shared:
                f.append("TX_BUS " + ".".join("%d" % b for b in tx_bus))
                rel_tx = "%s %d" % (".".join("%d" % b for b in tx_bus), tx_id)
            else:
                rel_tx = "%d" % tx_id
            f.append("TX_ID %d" % tx_id)
        if port is not None:
            f.append("PORT %d" % port)
        f += ["PAYLOAD " + pl, "END_CRC " + end]
        if self.out:
            f.append("ACK %02x" % ACK)
        self.fields = f
        rel = ["RX " + rel_rx] + (["TX " + rel_tx] if rel_tx else []) + ["DATA " + pl]
        if self.out:
            rel.append("ACK %02x" % ACK)
        self.relation = " - ".join(rel)

    def timeout_us(self):
        """The response timeout, 20 us per byte of the frame plus the latency (KT39.10)."""
        return 20 * self.L + LAT_US

    def keep_busy_count(self):
        """Keep-busy bits sent: all of them when the receiver is silent,
        else up to the one it answers."""
        if self.reply is None:
            return 0
        if self.reply:
            return self.reply
        return sum(1 for j in range(64) if LISTEN_US + (KB_US + LISTEN_US) * j < self.timeout_us())


def messages(seed=39):
    """Six packets, random content from a fixed seed: local and shared
    (v3.2 layout, KT39.18) mode, with and without sender id, port, CRC32,
    and the acknowledgement answered after keep-busy bit 1, 2, 3 or never."""
    rng = random.Random(seed)
    plan = [  # shared, tx info, ack, port, crc32, reply
        (0, 1, 1, 0, 0, 1),
        (0, 1, 1, 1, 1, 2),
        (0, 0, 0, 0, 0, None),
        (1, 1, 1, 0, 1, 3),
        (0, 1, 1, 0, 0, 0),
        (0, 1, 0, 1, 1, None),
    ]
    out = []
    for shared, tx, ack, port, c32, reply in plan:
        over = 4 + 4 * shared + (4 * shared + 1) * tx + 2 * port + (4 if c32 else 1)
        most = 8 if c32 else min(8, 15 - over)          # CRC8 only up to 15 bytes (KT39.17)
        while True:
            payload = bytes(rng.randrange(256) for _ in range(rng.randrange(1, most + 1)))
            m = Msg(rng.randrange(1, 255), payload,
                    tx_id=rng.randrange(1, 255) if tx else None,
                    port=rng.randrange(65536) if port else None, c32=bool(c32), ack=bool(ack),
                    rx_bus=bytes(rng.randrange(256) for _ in range(4)) if shared else None,
                    tx_bus=bytes(rng.randrange(256) for _ in range(4)) if shared and tx else None,
                    reply=reply, delay_us=rng.randrange(REPLY_US[0], REPLY_US[1] + 1))
            if reply == 0 and not _clear_of_grid(m):
                continue
            break
        out.append(m)
    return out


def _clear_of_grid(m, margin_us=3):
    """The timeout is not within margin_us of a keep-busy rise (26 + 37 j us),
    so the number of keep-busy bits of a silent exchange is not a matter of a
    microsecond."""
    t = m.timeout_us()
    return all(abs(LISTEN_US + (KB_US + LISTEN_US) * j - t) > margin_us for j in range(64))


def host_bytes(msgs):
    return [b for m in msgs for b in m.host]


# ---------------------------------------------------------------- the judge's own waveform

def _byte_segs(b):
    return [(1, PAD_US), (0, DATA_US)] + [((b >> i) & 1, DATA_US) for i in range(8)]


def exchange_segments(m):
    """[(level, us, driver)] of one exchange after its idle: the frame, and
    for an acknowledged packet the keep-busy bits and the response. driver
    'k' is the sender (Keyer), 'r' the receiver (or the bus pull-down while
    the sender listens)."""
    s = [(v, d, "k") for v, d in [(1, PAD_US), (0, DATA_US)] * 3]
    for b in m.packet:
        s += [(v, d, "k") for v, d in _byte_segs(b)]
    if m.reply is None:
        return s
    s.append((0, LISTEN_US, "r"))
    n = m.keep_busy_count()
    for j in range(n):
        s.append((1, KB_US, "k"))
        if m.reply and j == n - 1:
            s.append((0, m.delay_us, "r"))
        else:
            s.append((0, LISTEN_US, "r"))
    if m.reply:
        s += [(v, d, "r") for v, d in [(1, PAD_US), (0, DATA_US)] + _byte_segs(ACK)]
    return s


def model_segments(msgs, idle_us=1100, tail_us=1500):
    s = []
    for m in msgs:
        s.append((0, idle_us, "k"))
        s += exchange_segments(m)
    s.append((0, tail_us, "k"))
    return s


def segs_to_edges(segs, clk_hz, who=None):
    """Edges of the line (who=None), or of one driver's drive, as
    [(cycle, level)] with level None where that driver releases the line."""
    edges, t = [], 0.0
    for v, d, w in segs:
        lv = v if who is None or w == who else None
        c = int(round(t * clk_hz / 1e6))
        if not edges or edges[-1][1] != lv:
            edges.append((c, lv))
        t += d
    return edges, int(round(t * clk_hz / 1e6))


# ---------------------------------------------------------------- reading the line

class Line:
    """A recorded line: level at a cycle, next edge after a cycle."""

    def __init__(self, edges):
        self.t = [c for c, _ in edges]
        self.v = [v for _, v in edges]

    def at(self, c):
        i = bisect.bisect_right(self.t, c) - 1
        return self.v[max(i, 0)]

    def next(self, c, level=None):
        """The first edge strictly after cycle c (to `level`), or None."""
        i = bisect.bisect_right(self.t, c)
        while i < len(self.t):
            if level is None or self.v[i] == level:
                return self.t[i]
            i += 1
        return None

    def between(self, c0, c1):
        """Edge cycles in (c0, c1]."""
        return self.t[bisect.bisect_right(self.t, c0):bisect.bisect_right(self.t, c1)]


class FrameError(Exception):
    pass


def read_byte(line, fall, us):
    """The 8 data bits after a pad's falling edge, sampled at the centres
    of their nominal 44 us times (LSB first, KT39.1, KT39.4)."""
    return sum(line.at(fall + us(DATA_US * (1.5 + k))) << k for k in range(8))


def read_frame(line, rise, clk_hz, t_end):
    """The frame whose first sync pad rises at `rise`: a dict with its bytes
    and the times the timing check measures. Bytes are read the way PJDL
    defines them (KT39.4): from each pad's falling edge, a low data bit,
    then 8 data bits at nominal 44 us times."""
    us = lambda x: x * clk_hz / 1e6
    f = dict(start=rise, pads=[], sync_lows=[], gaps=[], offsets=[], bytes=[], kb=[], resp=None)
    t = rise
    for _ in range(3):
        fall = line.next(t, 0)
        nxt = line.next(fall, 1) if fall is not None else None
        if fall is None or nxt is None:
            raise FrameError("frame at %d: frame initializer cut short" % rise)
        f["pads"].append(fall - t)
        f["sync_lows"].append(nxt - fall)
        t = nxt
    want = 3
    while True:
        fall = line.next(t, 0)
        if fall is None:
            raise FrameError("frame at %d: byte %d has no pad end" % (rise, len(f["bytes"])))
        f["pads"].append(fall - t)
        b = read_byte(line, fall, us)
        f["bytes"].append(b)
        if len(f["bytes"]) == 3:
            want = b
            if not 5 <= want <= 64:
                raise FrameError("frame at %d: length byte %d" % (rise, want))
        end = fall + us(9 * DATA_US)
        if len(f["bytes"]) >= want:
            f["end"] = end
            # the last byte ends at its bit 7's fall, if that is near the end
            last = max([fall] + [e for e in line.between(end - us(DATA_US / 2), end + us(EDGE_WIN[1]))
                                 if line.at(e) == 0])
            f["offsets"].append([e - fall for e in line.between(fall, last)])
            break
        # the next pad: merged with a high bit 7, or after a low gap
        mid = end - us(DATA_US / 2)
        nfall = line.next(mid, 0)
        if line.at(mid) == 1 and (nfall is None or nfall > end + us(EDGE_WIN[1])):
            t = end
            gap = 0
        else:
            t = line.next(end - us(-NONET_TOL[0]), 1)
            if t is None:
                raise FrameError("frame at %d: stops after byte %d" % (rise, len(f["bytes"])))
            gap = t - end
        f["gaps"].append(gap)
        f["offsets"].append([e - fall for e in line.between(fall, t) if e < t])
        if t > t_end:
            raise FrameError("frame at %d: runs past the recording" % rise)
    # keep-busy bits and a response, until the line stays low for 300 us
    pos = max(f["end"], last)
    f["ex_end"] = f["end"]
    while True:
        r = line.next(pos, 1)
        if r is None or r - pos > us(300):
            break
        fl = line.next(r, 0)
        if fl is None:
            raise FrameError("frame at %d: the line stays high after the frame" % rise)
        if fl - r < us(60):
            f["kb"].append((r, fl))
            pos = fl
            f["ex_end"] = fl + us(LISTEN_US)
            continue
        r2 = line.next(fl, 1)
        f2 = line.next(r2, 0) if r2 is not None else None
        if f2 is None:
            raise FrameError("frame at %d: response cut short" % rise)
        resp = dict(start=r, pads=[fl - r, f2 - r2], low=r2 - fl, fall=f2,
                    byte=read_byte(line, f2, us), end=f2 + us(9 * DATA_US))
        f["resp"] = resp
        f["ex_end"] = resp["end"]
        pos = max([resp["end"]] + line.between(f2, resp["end"] + us(NONET_TOL[1])))
        break
    f["pos"] = pos
    return f


def read_line(edges, clk_hz, t_end):
    """Every exchange on a recorded line, in order. A rising edge after a
    low of at least 600 us starts a frame."""
    line = Line(edges)
    frames, pos = [], -1
    prev_end = 0              # reset: the first idle is measured from cycle 0
    while True:
        r = line.next(pos, 1)
        if r is None:
            break
        f = read_frame(line, r, clk_hz, t_end)
        f["idle"] = r - prev_end
        frames.append(f)
        prev_end, pos = f["ex_end"], f["pos"]
    return frames


def timing_problems(frames, msgs, clk_hz):
    """What the timing rules of TASK.md say, measured on read_line's frames.
    Empty when the line keeps them."""
    us = lambda c: c * 1e6 / clk_hz
    p = []
    if len(frames) != len(msgs):
        p.append("%d frames on the line for %d messages" % (len(frames), len(msgs)))
    for i, (f, m) in enumerate(zip(frames, msgs)):
        tag = "frame %d" % i
        if f["bytes"] != m.packet:
            p.append("%s: bytes %s, want %s" % (tag, bytes(f["bytes"]).hex(), bytes(m.packet).hex()))
        if not IDLE_US[0] <= us(f["idle"]) <= IDLE_US[1]:
            p.append("%s: line low %.1f us before the first pad, want %d to %d" % (tag, us(f["idle"]), *IDLE_US))
        for j, pad in enumerate(f["pads"]):
            if not PAD_WIN[0] < us(pad) < PAD_WIN[1]:
                p.append("%s: pad %d high %.2f us, want %d < t < %d" % (tag, j, us(pad), *PAD_WIN))
        for j, low in enumerate(f["sync_lows"]):
            if not DATA_US + NONET_TOL[0] < us(low) < DATA_US + NONET_TOL[1]:
                p.append("%s: sync pad %d low %.2f us" % (tag, j, us(low)))
        for j, gap in enumerate(f["gaps"]):
            if not NONET_TOL[0] < us(gap) < NONET_TOL[1]:
                p.append("%s: the pad after byte %d rises %.2f us after the byte's end" % (tag, j, us(gap)))
        for j, offs in enumerate(f["offsets"]):
            for o in offs:
                k = round(us(o) / DATA_US)
                d = us(o) - k * DATA_US
                if not (1 <= k <= 9 and EDGE_WIN[0] < d < EDGE_WIN[1]):
                    p.append("%s: byte %d has an edge %.2f us after its pad's fall" % (tag, j, us(o)))
        kb = f["kb"]
        if len(kb) != m.keep_busy_count():
            p.append("%s: %d keep-busy bits, want %d" % (tag, len(kb), m.keep_busy_count()))
        for j, (r, fl) in enumerate(kb):
            want = f["end"] + (LISTEN_US + (KB_US + LISTEN_US) * j) * clk_hz / 1e6
            if abs(us(r - want)) > EDGE_TOL_US:
                p.append("%s: keep-busy bit %d rises %.2f us after the frame, want %d" % (
                    tag, j, us(r - f["end"]), LISTEN_US + (KB_US + LISTEN_US) * j))
            if not KB_WIN[0] < us(fl - r) < KB_WIN[1]:
                p.append("%s: keep-busy bit %d high %.2f us, want %.1f < t < %.1f" % (tag, j, us(fl - r), *KB_WIN))
            if us(r - f["end"]) >= m.timeout_us():
                p.append("%s: keep-busy bit %d after the %d us response timeout" % (tag, j, m.timeout_us()))
        if bool(f["resp"]) != bool(m.reply):
            p.append("%s: %s response on the line" % (tag, "a" if f["resp"] else "no"))
    return p


# ---------------------------------------------------------------- the receiver model

class Receiver:
    """The other end of the bus, run before every cycle: the PJDL pull-down
    (the line is low where nobody drives it) and the addressed device. A
    frame whose CRCs are right, whose receiver id is not 0 and whose header
    asks for the synchronous acknowledgement is answered, after the k-th
    keep-busy bit of its plan, `delay_us` after that bit's fall: a sync pad,
    then a sync pad and the byte 6 (KT39.8, KT39.11). It never answers a
    frame in error. Written against the Rig interface only."""

    def __init__(self, msgs, clk_hz):
        self.clk = clk_hz
        self.plan = [(m.reply, m.delay_us) for m in msgs]
        self.edges = [(0, 0)]
        self.frame_no = -1
        self.frame_rise = None
        self.kb = 0
        self.valid = False
        self.script = []
        self.active = None        # (start, end) of the answer being driven
        self.answers = []         # (frame number, start cycle)
        self.collisions = []      # cycles at which Keyer drove the line during an answer
        self.started = False

    def us(self, x):
        return int(round(x * self.clk / 1e6))

    def __call__(self, rig):
        c = rig.cycle
        if not self.started:
            rig.set_ext(LINE, 0)
            self.started = True
        while self.script and self.script[0][0] <= c:
            rig.set_ext(LINE, self.script.pop(0)[1])
        if self.active and self.active[0] <= c < self.active[1] and rig.driven(LINE):
            if not self.collisions or self.collisions[-1] < c - 1:
                self.collisions.append(c)
            else:
                self.collisions[-1] = c
        v = rig.level(LINE)
        if v != self.edges[-1][1]:
            self.edge(c, v)

    def edge(self, c, v):
        last = self.edges[-1][0]
        self.edges.append((c, v))
        if self.active and self.active[0] <= c < self.active[1] + self.us(DATA_US):
            return                                        # its own answer
        if v == 1:
            if c - last >= self.us(600) or self.frame_rise is None:
                self.frame_no += 1
                self.frame_rise = c
                self.kb = 0
            return
        if c - last >= self.us(30) or self.frame_rise is None:
            return
        self.kb += 1                                      # the fall of a keep-busy bit
        if self.kb == 1:
            self.valid = self.check()
        reply, delay = self.plan[self.frame_no] if self.frame_no < len(self.plan) else (0, 6)
        if self.valid and reply and self.kb == reply:
            s = c + self.us(delay)
            ev, t = [], s
            for lv, d in [(1, PAD_US), (0, DATA_US)] + _byte_segs(ACK):
                ev.append((t, lv))
                t += self.us(d)
            ev.append((t, 0))
            self.script = ev
            self.active = (s, t)
            self.answers.append((self.frame_no, s))

    def check(self):
        """Whether the frame just sent is one a PJON device acknowledges."""
        try:
            f = read_frame(Line(self.edges), self.frame_rise, self.clk, self.edges[-1][0])
        except FrameError:
            return False
        b = f["bytes"]
        if len(b) < 5 or b[2] != len(b) or crc8(b[:3]) != b[3] or not b[1] & 0x04 or b[0] == 0:
            return False
        if b[1] & 0x20:
            return crc32(b[:-4]) == int.from_bytes(bytes(b[-4:]), "big")
        return crc8(b[:-1]) == b[-1]


# ---------------------------------------------------------------- sigrok

def decoded(vcd):
    """(frames, relations, problems): pjon's field texts per frame (a frame
    starts at RX_ID), its relation texts, and every annotation of a warning
    row of either decoder."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row]
    frames = []
    for a in anns:
        if a.pd.startswith("pjon") and a.row == "Fields":
            if a.text.startswith("RX_ID ") or not frames:
                frames.append([])
            frames[-1].append(a.text)
    return frames, pj.texts(anns, "Relations", "pjon"), problems


def assert_decodes(frames, rels, problems, msgs):
    assert not problems, "warning annotations: %s" % [(round(a.start / 1000), a.text) for a in problems[:5]]
    want = [m.fields for m in msgs]
    for i, (g, w) in enumerate(zip(frames, want)):
        assert g == w, "frame %d: pjon read %s, sent %s" % (i, g, w)
    assert len(frames) == len(want), "pjon read %d frames, %d were sent" % (len(frames), len(want))
    assert rels == [m.relation for m in msgs], "relations %s, want %s" % (rels, [m.relation for m in msgs])


# ---------------------------------------------------------------- runs

def fw_file():
    path = pj.fw_path(FW)
    assert os.path.exists(path), ("%s does not exist: the firmware is pjon.s (KEYER_FW_DIR or fw/)" % path)
    return path


def limit_us(msgs):
    """The run's length limit: every message's allowance under TASK.md's
    rules (idle, frame with gaps, keep-busy and answer or timeout), plus 3 ms."""
    t = 0
    for m in msgs:
        t += IDLE_US[1] + 3 * (PAD_US + DATA_US) + m.L * (PAD_US + 9 * DATA_US + NONET_TOL[1])
        if m.reply is None:
            continue
        if m.reply:
            t += LISTEN_US + (KB_US + LISTEN_US) * m.reply + 2 * (PAD_US + DATA_US) + 8 * DATA_US
        else:
            t += m.timeout_us() + KB_US + LISTEN_US
    return t + 3000


TAIL_US = 1200

_RUNS = {}


def run_fw(clk_hz, path=None):
    """(rig, receiver, msgs): the firmware with every message queued; it runs
    until the outbox holds a report per message and 1.2 ms more, or to
    limit_us()."""
    key = (clk_hz, path)
    if key in _RUNS:
        return _RUNS[key]
    msgs = messages()
    rig = pj.Rig(path or fw_file(), clk_hz, pullups=PULLDOWN)
    rx = rig.add(Receiver(msgs, clk_hz))
    rig.send(host_bytes(msgs))
    tail = rig.cycles(TAIL_US * 1000)

    def done(r):
        n = len(msgs)
        return len(r.out[0]) >= n and r.cycle >= r.out_at[0][n - 1] + tail
    rig.run(until=done, limit=rig.cycles(limit_us(msgs) * 1000))
    _RUNS[key] = (rig, rx, msgs)
    return _RUNS[key]


def _report_faults(report):
    return [ln for ln in report.splitlines() if ln.split() and ln.split()[0] in ("LATE", "UNBOUNDED", "LIMIT")]


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pjon_fits(clk_hz):
    path = fw_file()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not _report_faults(report), report
    if clk_hz == pj.CLOCKS[0]:
        p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                           capture_output=True, text=True, timeout=120)
        assert p.returncode == 0 and not _report_faults(p.stdout + p.stderr), p.stdout + p.stderr


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_pjon_decodes(clk_hz, tmp_path):
    rig, rx, msgs = run_fw(clk_hz)
    assert not rx.collisions, "Keyer drove the line while the receiver answered, at cycles %s" % rx.collisions[:5]
    frames, rels, problems = decoded(rig.vcd(tmp_path / "pjon.vcd", PINS))
    assert_decodes(frames, rels, problems, msgs)
    assert rig.out[0] == [m.out for m in msgs], "outbox %s, want %s" % (rig.out[0], [m.out for m in msgs])


def test_pjon_timing():
    rig, rx, msgs = run_fw(pj.CLOCKS[0])
    frames = read_line(rig.edges(LINE), rig.clk_hz, rig.cycle)
    p = timing_problems(frames, msgs, rig.clk_hz)
    assert not p, "\n".join(p[:10])
    assert not rx.collisions, "Keyer drove the line while the receiver answered, at cycles %s" % rx.collisions[:5]


def _payload_index(m):
    """Index in the packet of the first payload byte."""
    n_payload = int(m.fields[2].split("PAYLOAD ")[1].rstrip(")"))
    return len(m.packet) - (4 if m.packet[1] & 0x20 else 1) - n_payload


def _pad_fall(edges, frame, idx, clk_hz):
    """The falling edge of the pad of byte idx of a frame read by read_frame."""
    line = Line(edges)
    us = lambda x: x * clk_hz / 1e6
    t = frame["start"]
    for _ in range(3):
        t = line.next(line.next(t, 0), 1)
    for j in range(idx):
        fall = line.next(t, 0)
        t = fall + us(9 * DATA_US) + frame["gaps"][j]
    return line.next(t - 1, 0)


def broken_copy(edges, frame, m, clk_hz):
    fall = _pad_fall(edges, frame, _payload_index(m), clk_hz)
    us = lambda x: int(round(x * clk_hz / 1e6))
    return pj.invert(edges, fall + us(DATA_US * 3), fall + us(DATA_US * 4))


def assert_broken_fails(vcd, msgs):
    frames, rels, problems = decoded(vcd)
    assert frames != [m.fields for m in msgs], "the broken copy decodes to what was sent"
    assert any("CRC mismatch" in a.text for a in problems), \
        "pjon reported no CRC error for the broken copy: %s" % [a.text for a in problems]


@pj.need_sigrok()
def test_pjon_broken(tmp_path):
    rig, rx, msgs = run_fw(pj.CLOCKS[0])
    e = rig.edges(LINE)
    frames = read_line(e, rig.clk_hz, rig.cycle)
    assert frames, "no frame on the line"
    b = broken_copy(e, frames[0], msgs[0], rig.clk_hz)
    assert_broken_fails(rig.vcd(tmp_path / "b.vcd", PINS, edges={"line": b}), msgs)


@pj.need_sigrok()
def test_pjon_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    msgs = messages()
    edges, t_end = segs_to_edges(model_segments(msgs), clk)
    frames = read_line(edges, clk, t_end)
    assert not timing_problems(frames, msgs, clk), timing_problems(frames, msgs, clk)
    assert_decodes(*decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"line": edges}, t_end)), msgs)
    b = broken_copy(edges, frames[0], msgs[0], clk)
    assert timing_problems(read_line(b, clk, t_end), msgs, clk), "the timing check passes the broken copy"
    assert_broken_fails(pj.write_vcd(tmp_path / "mb.vcd", clk, {"line": b}, t_end), msgs)


class _FakeRig:
    """A line where the judge's own sender waveform (releasing the line
    where the receiver may answer) meets the receiver model."""

    def __init__(self, drive, clk_hz):
        self.clk_hz = clk_hz
        self.cycle = 0
        self.ext = 1
        self.d = Line(drive)

    def drv(self):
        return self.d.at(self.cycle)

    def level(self, pin):
        v = self.drv()
        return self.ext if v is None else v

    def driven(self, pin):
        return self.drv() is not None

    def set_ext(self, pin, v):
        self.ext = 1 if v else 0


def test_pjon_selfcheck_receiver():
    """The receiver model, against the judge's sender waveform at 1 MHz,
    answers when and how the model waveform says, with no collision; it
    does not answer when the frame's end CRC is wrong."""
    clk = 1_000_000
    msgs = messages()
    segs = model_segments(msgs)
    drive, t_end = segs_to_edges(segs, clk, who="k")
    want, _ = segs_to_edges(segs, clk)
    rig = _FakeRig(drive, clk)
    rx = Receiver(msgs, clk)
    got = []
    for c in range(t_end):
        rig.cycle = c
        rx(rig)
        v = rig.level(LINE)
        if not got or got[-1][1] != v:
            got.append((c, v))
    assert not rx.collisions, rx.collisions
    assert [a[0] for a in rx.answers] == [i for i, m in enumerate(msgs) if m.out]
    assert got == want, "receiver model and model waveform differ from cycle %d" % next(
        (g[0] for g, w in zip(got, want) if g != w), min(len(got), len(want)))
    # a corrupted end CRC: no answer
    bad = messages()
    bad[0].packet[-1] ^= 0x01
    segs = model_segments(bad[:1])
    drive, t_end = segs_to_edges([(v, d, "k" if w == "k" else "r") for v, d, w in segs], clk, who="k")
    rig, rx = _FakeRig(drive, clk), Receiver(bad[:1], clk)
    for c in range(t_end):
        rig.cycle = c
        rx(rig)
    assert not rx.answers, "the receiver answered a frame with a wrong CRC"


@pj.need_sigrok()
def test_pjon_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, rx, msgs = run_fw(pj.CLOCKS[0], str(null))
    frames, _, _ = decoded(rig.vcd(tmp_path / "n.vcd", PINS))
    assert frames != [m.fields for m in msgs]
    assert rig.out[0] != [m.out for m in msgs]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py, at RTL_CLK_HZ) and the
    bench run (tools/bench_catalogue.py, at the board's clock): one short
    packet without an acknowledgement, so no model of the other side is
    needed and the line is driven by Keyer from start to end."""
    clk = clk_hz
    m = Msg(42, b"Ky", tx_id=1, port=8002, c32=True)
    us_total = IDLE_US[1] + 3 * (PAD_US + DATA_US) + m.L * (PAD_US + 9 * DATA_US) + 1000

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            frames, rels, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), PINS))
        assert_decodes(frames, rels, problems, [m])

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(m.host), models=[],
                cycles=int(us_total * clk / 1e6), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_pjon_rtl_case():
    """rtl_case() at RTL_CLK_HZ on the golden model, the way
    test/test_catalogue.py runs it."""
    case = rtl_case(RTL_CLK_HZ)
    rig = pj.Rig(fw_file(), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


@pj.need_sigrok()
def test_pjon_selfcheck_rtl_case(tmp_path):
    """The rtl_case message as the judge's own waveform passes check, at the
    RTL clock and as the bench's 1 MS/s recording would show it, with the
    line high for 2 us after reset (the bench's pull-up before the first
    write)."""
    for clk, res in ((RTL_CLK_HZ, None), (50_000_000, 1000)):
        case = rtl_case(clk)
        m = Msg(42, b"Ky", tx_id=1, port=8002, c32=True)
        assert case["inbox"] == m.host
        edges, t_end = segs_to_edges(model_segments([m], idle_us=1200, tail_us=1000), clk)
        assert t_end <= case["cycles"], (t_end, case["cycles"])
        # the bench's pull-up holds the line high from reset until the first write
        edges = [(0, 1), (int(2e-6 * clk), 0)] + edges[1:]

        class Rec:
            clk_hz = clk

            def edges(self, pin):
                return edges

            def vcd(self, path, pins, edges=None):
                return pj.write_vcd(path, clk, {"line": self.edges(LINE)}, t_end, res)

            def ns(self, c):
                return c * 1e9 / clk

            def cycles(self, ns):
                return int(round(ns * clk / 1e9))
        case["check"](Rec())
