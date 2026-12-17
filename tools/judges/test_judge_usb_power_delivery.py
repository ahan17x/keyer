"""Hidden judge, catalogue 17: usb_power_delivery (USB Power Delivery on the
CC line: BMC, 4b5b, CRC-32). The firmware is one port on CC (uio4); the
judge's Partner model is the port partner on the same wire. The firmware
sends the messages the host gives it and checks the partner's GoodCRC; the
partner answers every valid frame with a GoodCRC, or (receive tests) stays
silent, gives the wrong MessageID or a bad CRC.

Facts are the K17 rows of facts.md (the USB PD R3.3 V1.0 specification and
the decoder at the pinned commit). What is judged:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's usb_power_delivery reads every message and every
  GoodCRC (header, data objects, CRC, EOP) with no warning, and every
  status byte is 0x00;
- timing: what the decoder does not check (start low, 64-bit preamble,
  bit rate, edge positions, bit-rate drift, trailing edge and release,
  inter-frame gap), measured on the edges in cycles;
- receive: the status byte and its time for GoodCRCs at 270 and 330 kbit/s,
  early and late, and for a silent partner, a wrong MessageID, a bad CRC;
- broken: half a bit cell inverted in the recording does not decode to the
  same; self-checks of the judge's own waveform and of a firmware that halts.
"""

import collections
import functools
import os
import random
import sys
import tempfile
import zlib

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "usb_power_delivery.s"
CC = 4                      # uio4, package pin 4 (bench set, F-007)
BIT_HZ = 300_000            # fBitRate nominal (K17.9)
RATE_MIN, RATE_MAX = 270_000, 330_000
UI_NS = 1e9 / BIT_HZ
MASK_UI = 0.015             # Tx mask X1: edge within 0.015 UI of the grid (K17.10)
DRIFT = 0.0025              # pBitRate (K17.11)
HOLD_MIN_NS = 1_000         # tHoldLowBMC (K17.13)
END_DRIVE_NS = 23_000       # tEndDriveBMC (K17.13)
GAP_NS = 25_000             # tInterFrameGap (K17.14)
RECEIVE_NS = (900_000, 1_100_000)   # tReceive (K17.16)
REPORT_NS = 50_000          # the judge's allowance for pushing the status byte
DELAY_US = 50.0             # the partner's GoodCRC preamble after the end of a frame (tTransmit, K17.15)
HOLD_US = 2.0               # the partner's hold low after its trailing edge
MODES = ("ack", "silent", "wrong_id", "bad_crc")

# 4b5b (K17.3), b0 first on the wire; K-codes; SOP (K17.4); EOP (K17.7)
ENC = [0b11110, 0b01001, 0b10100, 0b10101, 0b01010, 0b01011, 0b01110, 0b01111,
       0b10010, 0b10011, 0b10110, 0b10111, 0b11010, 0b11011, 0b11100, 0b11101]
DEC = {v: i for i, v in enumerate(ENC)}
SYNC1, SYNC2, EOP = 0b11000, 0b10001, 0b01101
SOP = (SYNC1, SYNC1, SYNC1, SYNC2)
REV20, REV3X = 1, 2         # Specification Revision field values (K17.17)


# ---------------------------------------------------------------- messages

def crc32(data):
    """CRC-32 of K17.6 (the decoder uses zlib.crc32 too)."""
    return zlib.crc32(bytes(data)) & 0xFFFFFFFF


def header(ndo, mid, rev, prole, drole, mtype):
    return (ndo << 12) | (mid << 9) | (prole << 8) | (rev << 6) | (drole << 5) | mtype


def goodcrc_header(h, wrong_id=False):
    """The partner's GoodCRC for a message with header h (K17.15, K17.17,
    K17.18): type 1, no data objects, the same MessageID and revision, the
    partner's roles (the opposite of the sender's)."""
    mid = ((h >> 9) + (1 if wrong_id else 0)) & 7
    return header(0, mid, (h >> 6) & 3, 1 - ((h >> 8) & 1), 1 - ((h >> 5) & 1), 1)


def message(h, words=()):
    return h.to_bytes(2, "little") + b"".join(w.to_bytes(4, "little") for w in words)


def messages(seed=17, n=6):
    """n messages: random roles, revision, type and data objects; 0 and 7
    data objects both occur; MessageIDs count up as a port's do. Control
    types stay inside what the decoder names (K17.21)."""
    rng = random.Random(seed)
    ndos = [0, 7] + [rng.randrange(8) for _ in range(n - 2)]
    rng.shuffle(ndos)
    mid = rng.randrange(8)
    out = []
    for ndo in ndos:
        rev = rng.choice((REV20, REV3X))
        top = 32 if rev == REV3X else 16
        mtype = rng.randrange(2, 22 if rev == REV3X else 16) if ndo == 0 else rng.randrange(1, top)
        h = header(ndo, mid, rev, rng.randrange(2), rng.randrange(2), mtype)
        out.append(message(h, [rng.randrange(1 << 32) for _ in range(ndo)]))
        mid = (mid + 1) & 7
    return out


RTL_MSG = message(header(1, 3, REV3X, 0, 0, 2), [0x1304B12C])   # a Request, 6 bytes


# ---------------------------------------------------------------- waveform

def frame_bits(payload, crc=None):
    """(bits, index of the EOP's first bit): preamble, SOP, payload and CRC
    in 4b5b (low nibble first), EOP (K17.1 to K17.7)."""
    crc = crc32(payload) if crc is None else crc
    syms = list(SOP)
    for b in bytes(payload) + crc.to_bytes(4, "little"):
        syms += [ENC[b & 15], ENC[b >> 4]]
    syms.append(EOP)
    bits = [i & 1 for i in range(64)]
    for s in syms:
        bits += [(s >> i) & 1 for i in range(5)]
    return bits, len(bits) - 5


def frame_edges(payload, t0, half, hold, crc=None):
    """A spec waveform from idle high (K17.8, K17.12, K17.13): BMC on a grid
    of `half` cycles from t0, the trailing edge, a high UI if that edge
    rose, `hold` cycles low, release. ([(cycle, level)], times)."""
    bits, eop = frame_bits(payload, crc)
    lv, out = 1, []
    for i, b in enumerate(bits):
        lv ^= 1
        out.append((int(round(t0 + 2 * i * half)), lv))
        if b:
            lv ^= 1
            out.append((int(round(t0 + (2 * i + 1) * half)), lv))
    n = len(bits)
    end = int(round(t0 + 2 * n * half))
    lv ^= 1
    out.append((end, lv))
    low = end
    if lv:
        low = int(round(t0 + 2 * (n + 1) * half))
        out.append((low, 0))
    out.append((low + hold, 1))
    return out, dict(start=t0, eop=int(round(t0 + 2 * eop * half)), end=end, release=low + hold)


# ---------------------------------------------------------------- line parser

def parse_run(run, clk_hz):
    """Decode one burst of edges [(cycle, level)] the way the decoder does
    (an interval over 2.5 us is a 0, two shorter ones a 1; K17.21) and parse
    it. Returns a dict; 'why' is set when the frame is not a valid packet."""
    thr = 2.5e-6 * clk_hz
    times = [c for c, _ in run]
    bits, starts, mids, pend, bad = [], [times[0]], {}, None, 0
    for a, b in zip(times, times[1:]):
        if b - a > thr:
            if pend is not None:
                bad, pend = bad + 1, None
            bits.append(0)
            starts.append(b)
        elif pend is None:
            pend = b
        else:
            mids[len(bits)] = pend
            bits.append(1)
            starts.append(b)
            pend = None
    f = dict(start=times[0], first_level=run[0][1], bits=bits, starts=starts, mids=mids, bad=bad,
             levels=dict(run), last=times[-1], after=[], ok=False, why=None, crc_ok=False,
             payload=None, header=None, end=None)

    def sym(i):
        return sum(bits[i + k] << k for k in range(5)) if i + 5 <= len(bits) else None

    sop = next((i for i in range(len(bits) - 19)
                if tuple(sym(i + 5 * k) for k in range(4)) == SOP), None)
    f["sop"] = sop
    if sop is None:
        f["why"] = "no SOP (Sync-1 Sync-1 Sync-1 Sync-2) in %d bits" % len(bits)
        return f

    def nibbles(i, n):
        out = []
        for k in range(n):
            s = sym(i + 5 * k)
            if s not in DEC:
                return None
            out.append(DEC[s])
        return out

    def bytes_at(i, n):
        nb = nibbles(i, 2 * n)
        return None if nb is None else bytes(nb[2 * k] | (nb[2 * k + 1] << 4) for k in range(n))

    i = sop + 20
    hb = bytes_at(i, 2)
    if hb is None:
        f["why"] = "header is not four 4b5b data symbols"
        return f
    h = int.from_bytes(hb, "little")
    n = 2 + 4 * ((h >> 12) & 7)
    payload = bytes_at(i, n)
    crcb = bytes_at(i + 10 * n, 4) if payload is not None else None
    if payload is None or crcb is None:
        f["why"] = "data or CRC is not 4b5b data symbols (or the frame is short)"
        return f
    e = i + 10 * n + 40
    f.update(header=h, payload=payload, crc=int.from_bytes(crcb, "little"), eop_bit=e)
    f["crc_ok"] = f["crc"] == crc32(payload)
    if sym(e) != EOP:
        f["why"] = "no EOP after the CRC (or no trailing edge after it)"
        return f
    f["end"] = starts[e + 5]                       # the trailing edge (K17.13)
    f["after"] = [(c, v) for c, v in run if c > f["end"]]
    grid = []
    for k in range(e + 5):
        grid.append((2 * k, starts[k]))
        if k in mids:
            grid.append((2 * k + 1, mids[k]))
    grid.append((2 * (e + 5), f["end"]))
    f["grid"] = grid
    f["ok"] = True
    return f


def split_frames(edges, clk_hz):
    """The frames on the line: bursts of edges at most 5 us apart (the
    decoder's end of packet) with 50 edges or more; a short burst within
    30 us of a frame is that frame's tail; anything else is stray."""
    gap = 5e-6 * clk_hz
    runs = []
    for c, v in edges[1:]:
        if runs and c - runs[-1][-1][0] <= gap:
            runs[-1].append((c, v))
        else:
            runs.append([(c, v)])
    frames, stray = [], []
    for run in runs:
        if len(run) >= 50:
            frames.append(parse_run(run, clk_hz))
        elif frames and run[0][0] - frames[-1]["last"] <= 30e-6 * clk_hz:
            frames[-1]["after"].extend(run)
            frames[-1]["last"] = run[-1][0]
        else:
            stray.extend(run)
    return frames, stray


def fit(points):
    n = len(points)
    mk = sum(k for k, _ in points) / n
    mt = sum(t for _, t in points) / n
    b = sum((k - mk) * (t - mt) for k, t in points) / sum((k - mk) ** 2 for k, _ in points)
    a = mt - b * mk
    return a, b, max(abs(t - a - b * k) for k, t in points)


def frame_problems(f, clk_hz, prev_end):
    """The transmitter rules of K17.2 and K17.8 to K17.14 on one frame."""
    us = lambda c: c * 1e6 / clk_hz   # noqa: E731
    at = "frame at %.1f us: " % us(f["start"])
    if not f["ok"]:
        return [at + f["why"]]
    p = []
    if f["first_level"] != 0:
        p.append(at + "the first level is high; a frame starts by driving low (K17.12)")
    pre = f["bits"][:f["sop"]]
    if pre != [i & 1 for i in range(64)]:
        p.append(at + "preamble of %d bits %s..., not 64 alternating bits from 0 (K17.2)"
                 % (len(pre), "".join(map(str, pre[:8]))))
    if f["bad"]:
        p.append(at + "%d invalid BMC cells" % f["bad"])
    if not f["crc_ok"]:
        p.append(at + "CRC %08x, the payload's is %08x (K17.6)" % (f["crc"], crc32(f["payload"])))
    a, b, worst = fit(f["grid"])
    ui = 2 * b
    rate = clk_hz / ui
    if not RATE_MIN <= rate <= RATE_MAX:
        p.append(at + "%.0f bit/s, outside 270 to 330 kbit/s (K17.9)" % rate)
    tol = MASK_UI * ui + 1
    if worst > tol:
        p.append(at + "an edge %.1f cycles off the straight bit grid (limit %.1f, K17.10)" % (worst, tol))
    s, sop, e = f["starts"], f["sop"], f["eop_bit"]
    if sop >= 32:
        ref = s[sop] - s[sop - 32]
        for i in range(sop, e + 5 - 32 + 1):
            d = s[i + 32] - s[i]
            if abs(d - ref) > DRIFT * ref + 1:
                p.append(at + "32 bits from bit %d last %d cycles, the preamble's last 32 %d (pBitRate, K17.11)"
                         % (i, d, ref))
                break
    T = f["end"]
    after = f["after"]
    if f["levels"][T] == 0:
        ok = len(after) == 1 and after[0][1] == 1
        rel = after[0][0] if ok else None
        low_from = T
    else:
        ok = (len(after) == 2 and after[0][1] == 0 and after[1][1] == 1
              and abs(after[0][0] - T - ui) <= tol)
        rel = after[1][0] if ok else None
        low_from = after[0][0] if ok else None
    if not ok:
        p.append(at + "after the trailing edge at %.2f us: %s; expected low then release, or one UI high, low, "
                 "release (K17.13)" % (us(T), [(round(us(c), 2), v) for c, v in after]))
    else:
        if rel - low_from < HOLD_MIN_NS * 1e-9 * clk_hz:
            p.append(at + "held low %.2f us before release, under tHoldLowBMC 1 us (K17.13)" % us(rel - low_from))
        if rel - T > END_DRIVE_NS * 1e-9 * clk_hz:
            p.append(at + "released %.2f us after the last bit, over tEndDriveBMC 23 us (K17.13)" % us(rel - T))
    if prev_end is not None and f["start"] - prev_end < GAP_NS * 1e-9 * clk_hz:
        p.append(at + "starts %.2f us after the previous frame's last bit, under tInterFrameGap 25 us (K17.14)"
                 % us(f["start"] - prev_end))
    return p


def line(edges, clk_hz, partner):
    """(firmware frames, partner frames, all frames, stray edges)."""
    frames, stray = split_frames(edges, clk_hz)
    theirs = {r["start"] + 1 for r in partner.sent}     # set_ext shows on the pad a cycle later
    mine = [f for f in frames if not any(abs(f["start"] - t) <= 2 for t in theirs)]
    other = [f for f in frames if f not in mine]
    return mine, other, frames, stray


def timing_problems(edges, clk_hz, partner):
    mine, _, frames, stray = line(edges, clk_hz, partner)
    p = []
    prev = None
    for f in frames:
        if f in mine:
            p += frame_problems(f, clk_hz, prev)
        prev = f["end"] if f["ok"] else (f["last"])
    if stray:
        p.append("%d stray edges on CC outside frames, the first at %.2f us"
                 % (len(stray), stray[0][0] * 1e6 / clk_hz))
    return p


# ---------------------------------------------------------------- the partner

class Partner:
    """The port partner on CC (a line model on the Rig interface: rig.cycle,
    rig.level, rig.set_ext; rig.driven only when contention=True). It
    decodes every frame on the line and answers a valid one (good CRC, EOP)
    with a GoodCRC whose preamble starts delay_us after the frame's trailing
    edge, at `rate` bit/s, then holds low hold_us and releases. Modes:
    ack, silent (no answer), wrong_id (MessageID + 1), bad_crc (one CRC bit
    flipped). got: the payloads it received; sent: its answers; log: what
    it refused and any contention (the firmware driving CC while it sends)."""

    def __init__(self, clk_hz, mode="ack", rate=BIT_HZ, delay_us=DELAY_US, hold_us=HOLD_US,
                 pin=CC, contention=False, drive=None):
        assert mode in MODES, mode
        self.clk, self.mode, self.pin = clk_hz, mode, pin
        self.half = clk_hz / (2.0 * rate)
        self.delay = int(round(delay_us * 1e-6 * clk_hz))
        self.hold = int(round(hold_us * 1e-6 * clk_hz))
        self.idle = int(round(6e-6 * clk_hz))
        self.contention, self.drive = contention, drive
        self.run, self.level = [], None
        self.tx, self.tx_start, self.tx_end = collections.deque(), None, -1
        self.got, self.sent, self.log = [], [], []
        self.clash = False

    def _set(self, rig, v):
        if self.drive:
            self.drive(rig, v)
        else:
            rig.set_ext(self.pin, v)

    def __call__(self, rig):
        c = rig.cycle
        if self.tx_start is not None and self.tx_start <= c <= self.tx_end:
            while self.tx and self.tx[0][0] <= c:
                self._set(rig, self.tx.popleft()[1])
            if self.contention and not self.clash and rig.driven(self.pin):
                self.clash = True
                self.log.append("contention: the firmware drives CC at %.2f us while the partner sends"
                                % (c * 1e6 / self.clk))
            if c == self.tx_end:
                self.level = None
            return
        lv = rig.level(self.pin)
        if self.level is None:
            self.level = lv
            return
        if lv != self.level:
            self.level = lv
            self.run.append((c, lv))
        elif self.run and c - self.run[-1][0] > self.idle:
            run, self.run = self.run, []
            if len(run) >= 50:
                self._answer(run)

    def _answer(self, run):
        f = parse_run(run, self.clk)
        if not f["ok"] or not f["crc_ok"]:
            self.log.append("frame at %.1f us not answered: %s" % (
                f["start"] * 1e6 / self.clk, f["why"] or "bad CRC"))
            return
        self.got.append(f["payload"])
        if self.mode == "silent":
            return
        payload = goodcrc_header(f["header"], self.mode == "wrong_id").to_bytes(2, "little")
        crc = crc32(payload) ^ (0x00010000 if self.mode == "bad_crc" else 0)
        edges, info = frame_edges(payload, f["end"] + self.delay, self.half, self.hold, crc)
        self.tx.extend(edges)
        self.tx_start, self.tx_end = info["start"], info["release"]
        info.update(payload=payload, crc=crc)
        self.sent.append(info)


class IdealPort:
    """The judge's own waveform of the firmware's side (self-checks only):
    the first message 20 us after the start, each next one 40 us after the
    partner's answer was released, or 1.2 ms after its own frame when there
    is no answer."""

    def __init__(self, clk_hz, msgs, partner, drive):
        self.clk, self.queue, self.partner, self.drive = clk_hz, list(msgs), partner, drive
        self.half = clk_hz / (2.0 * BIT_HZ)
        self.tx, self.n, self.release = collections.deque(), 0, None

    def ready(self):
        if self.n == 0:
            return int(20e-6 * self.clk)
        r = self.release + int(1.2e-3 * self.clk)
        if len(self.partner.sent) >= self.n:
            r = min(r, self.partner.sent[self.n - 1]["release"] + int(40e-6 * self.clk))
        return r

    def done(self, rig):
        return not self.queue and not self.tx and rig.cycle >= self.ready()

    def __call__(self, rig):
        c = rig.cycle
        while self.tx and self.tx[0][0] <= c:
            self.drive(rig, self.tx.popleft()[1])
        if not self.tx and self.queue and c >= self.ready():
            edges, info = frame_edges(self.queue.pop(0), c + 1, self.half, int(2e-6 * self.clk))
            self.tx.extend(edges)
            self.release = info["release"]
            self.n += 1


class Wire:
    """Wired-AND of several Python drivers on one pin (self-checks only)."""

    def __init__(self, pin=CC):
        self.pin, self.d = pin, {}

    def driver(self, name):
        def drive(rig, v):
            self.d[name] = v
        return drive

    def __call__(self, rig):
        rig.set_ext(self.pin, min(self.d.values(), default=1))


# ---------------------------------------------------------------- sigrok

def decoded(edges, clk_hz, path):
    """(packets, warnings): sigrok's usb_power_delivery on the CC edges. A
    packet is (sop, header, data objects, CRC, EOP seen). The recording is
    extended 1.5 ms past its last edge: the decoder closes a packet on its
    1 ms wake-up (K17.21)."""
    t_end = edges[-1][0] + int(1.5e-3 * clk_hz)
    vcd = pj.write_vcd(path, clk_hz, {"cc": edges}, t_end)
    anns = pj.decode(vcd, ["usb_power_delivery:cc1=cc"])
    warnings = [a.text for a in anns if a.row == "Warnings"]
    packets = []
    for a in anns:
        if a.row != "Parts":
            continue
        t = a.text
        if t.startswith("SOP"):
            packets.append([t, None, [], None, False])
        elif not packets:
            continue
        elif t.startswith("H:"):
            packets[-1][1] = int(t[2:], 16)
        elif t.startswith("CRC:"):
            packets[-1][3] = int(t[4:], 16)
        elif t.startswith("["):
            packets[-1][2].append(int(t.split("]")[1], 16))
        elif t == "EOP":
            packets[-1][4] = True
    return [(s, h, tuple(d), c, e) for s, h, d, c, e in packets], warnings


def packet(payload, crc=None):
    p = bytes(payload)
    words = tuple(int.from_bytes(p[i:i + 4], "little") for i in range(2, len(p), 4))
    return ("SOP", int.from_bytes(p[:2], "little"), words, crc32(p) if crc is None else crc, True)


def expected(msgs):
    out = []
    for m in msgs:
        out += [packet(m), packet(goodcrc_header(int.from_bytes(m[:2], "little")).to_bytes(2, "little"))]
    return out


# ---------------------------------------------------------------- running

def frame_ns(payload):
    return (len(frame_bits(payload)[0]) + 2) * UI_NS


def budget(msgs, clk_hz):
    ns = sum(frame_ns(m) + 1_400_000 for m in msgs) + 200_000
    return int(ns * 1e-9 * clk_hz)


@functools.lru_cache(maxsize=None)
def run_fw(clk_hz, mode="ack", rate=BIT_HZ, delay_us=DELAY_US, n=6, path=None):
    """The firmware with the partner: n messages from messages(), run until
    every status byte is out and 300 us more (or the budget)."""
    msgs = messages(n=n)
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    partner = rig.add(Partner(clk_hz, mode, rate, delay_us, contention=True))
    rig.send(b"".join(msgs))
    rig.run(until=lambda r: len(r.out[0]) >= len(msgs), limit=budget(msgs, clk_hz))
    rig.run(cycles=int(300e-6 * clk_hz))
    return rig, partner, msgs


def status_problems(rig, partner, msgs, mode):
    """The status byte of each message and when it came (K17.16)."""
    clk = rig.clk_hz
    mine, _, _, _ = line(rig.edges(CC), clk, partner)
    mine = [f for f in mine if f["ok"]]
    out, at = rig.out[0], rig.out_at[0]
    want = 0x00 if mode == "ack" else 0x01
    p = []
    if len(out) != len(msgs):
        p.append("%d status bytes for %d messages: %s" % (len(out), len(msgs), bytes(out).hex()))
    for i in range(min(len(out), len(mine))):
        dt = (at[i] - mine[i]["end"]) * 1e9 / clk
        if out[i] != want:
            p.append("message %d: status %02x, expected %02x (partner %s)" % (i, out[i], want, mode))
        elif mode == "ack":
            if i < len(partner.sent) and at[i] < partner.sent[i]["eop"]:
                p.append("message %d: 0x00 before the GoodCRC's CRC was on the line" % i)
            if dt > RECEIVE_NS[1] + REPORT_NS:
                p.append("message %d: 0x00 %.1f us after the frame, over tReceive 1100 us (K17.16)" % (i, dt / 1e3))
        elif not RECEIVE_NS[0] <= dt <= RECEIVE_NS[1] + REPORT_NS:
            p.append("message %d: 0x01 %.1f us after the end of the frame, outside tReceive 900 to 1100 us "
                     "(+50 us to report, K17.16)" % (i, dt / 1e3))
    return p


# ---------------------------------------------------------------- tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_power_delivery_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_power_delivery_decodes(clk_hz, tmp_path):
    rig, partner, msgs = run_fw(clk_hz)
    pk, warnings = decoded(rig.edges(CC), clk_hz, tmp_path / "pd.vcd")
    assert not warnings, warnings[:5]
    assert pk == expected(msgs), "sent (and the GoodCRCs)\n%s\nsigrok read\n%s\npartner: %s" % (
        expected(msgs), pk, partner.log[:3])
    assert not partner.log, partner.log[:3]
    p = status_problems(rig, partner, msgs, "ack")
    assert not p, p[:5]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_power_delivery_timing(clk_hz):
    rig, partner, msgs = run_fw(clk_hz)
    mine, _, _, _ = line(rig.edges(CC), clk_hz, partner)
    assert len(mine) == len(msgs), "%d firmware frames on CC for %d messages" % (len(mine), len(msgs))
    p = timing_problems(rig.edges(CC), clk_hz, partner)
    assert not p, p[:6]


RECEIVE = [("ack", 270_000, 30.0), ("ack", 330_000, 190.0), ("silent", BIT_HZ, DELAY_US),
           ("wrong_id", BIT_HZ, DELAY_US), ("bad_crc", 330_000, DELAY_US)]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
@pytest.mark.parametrize("mode,rate,delay", RECEIVE)
def test_usb_power_delivery_receive(clk_hz, mode, rate, delay):
    """The firmware's verdict on the partner's answer: GoodCRCs at the ends
    of fBitRate and of the tInterFrameGap..tTransmit window are accepted;
    no answer, a wrong MessageID and a bad CRC are not (K17.15, K17.16)."""
    rig, partner, msgs = run_fw(clk_hz, mode, rate, delay, n=2)
    assert len(partner.got) == len(msgs), "the partner received %d of %d frames: %s" % (
        len(partner.got), len(msgs), partner.log[:3])
    p = status_problems(rig, partner, msgs, mode) + partner.log
    p += timing_problems(rig.edges(CC), clk_hz, partner)
    assert not p, p[:6]


@pj.need_sigrok()
def test_usb_power_delivery_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, partner, msgs = run_fw(clk)
    e = rig.edges(CC)
    f = next(f for f in line(e, clk, partner)[0] if f["ok"])
    t0 = f["starts"][f["sop"] + 20]                   # the header's first bit
    ui = f["starts"][f["sop"] + 21] - t0
    broken = pj.invert(e, t0 + ui // 4, t0 + 3 * ui // 4)
    pk, _ = decoded(broken, clk, tmp_path / "b.vcd")
    assert pk != expected(msgs)


def ideal_rig(clk, msgs, mode="ack"):
    null = os.path.join(tempfile.mkdtemp(), "null.s")
    with open(null, "w") as fh:
        fh.write("        halt\n")
    rig = pj.Rig(null, clk)
    wire = Wire()
    partner = Partner(clk, mode, contention=True, drive=wire.driver("partner"))
    port = rig.add(IdealPort(clk, msgs, partner, wire.driver("port")))
    rig.add(partner)
    rig.add(wire)
    assert rig.run(until=port.done, limit=budget(msgs, clk)), "the judge's own port did not finish"
    rig.run(cycles=int(300e-6 * clk))
    return rig, partner


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_power_delivery_selfcheck_model(clk_hz, tmp_path):
    msgs = messages()
    rig, partner = ideal_rig(clk_hz, msgs)
    e = rig.edges(CC)
    assert partner.got == msgs and not partner.log, partner.log
    pk, warnings = decoded(e, clk_hz, tmp_path / "m.vcd")
    assert not warnings and pk == expected(msgs), (warnings, pk)
    assert not timing_problems(e, clk_hz, partner)
    f = next(f for f in line(e, clk_hz, partner)[0])
    t0 = f["starts"][f["sop"] + 20]
    ui = f["starts"][f["sop"] + 21] - t0
    broken = pj.invert(e, t0 + ui // 4, t0 + 3 * ui // 4)
    pk, _ = decoded(broken, clk_hz, tmp_path / "mb.vcd")
    assert pk != expected(msgs)
    assert timing_problems(broken, clk_hz, partner)
    # the timing checks see a late edge, a short preamble and a short gap
    mid = f["grid"][len(f["grid"]) // 2][1]
    late = [(c + (20 if c == mid else 0), v) for c, v in e]
    assert any("bit grid" in s for s in timing_problems(late, clk_hz, partner))
    cut = [x for x in e if not f["start"] <= x[0] < f["starts"][2]]
    assert any("preamble" in s or "starts by driving low" in s for s in timing_problems(cut, clk_hz, partner))
    # rtl_case's check on the judge's own waveform, as recorded and as the
    # bench's analyser sees it (1 MS/s)
    rig, _ = ideal_rig(clk_hz, [RTL_MSG])
    rtl_case(clk_hz)["check"](rig)

    class Bench:
        def __init__(self, e):
            self.clk_hz, self._e = clk_hz, e

        def edges(self, pin):
            return self._e

        def ns(self, c):
            return c * 1e9 / self.clk_hz

        def cycles(self, ns):
            return int(round(ns * self.clk_hz / 1e9))

    us = clk_hz // 1_000_000
    q = []
    for c, v in rig.edges(CC):
        c = (c + us // 2) // us * us
        if q and q[-1][0] == c:
            q.pop()
        if not q or q[-1][1] != v:
            q.append((c, v))
    rtl_case(clk_hz)["check"](Bench(q))


def test_usb_power_delivery_selfcheck_partner():
    """The partner's other modes on the judge's own waveform: what it sends
    is what the receive tests expect the firmware to refuse."""
    clk = pj.CLOCKS[0]
    msgs = messages(n=2)
    for mode in ("wrong_id", "bad_crc"):
        rig, partner = ideal_rig(clk, msgs, mode)
        _, theirs, _, _ = line(rig.edges(CC), clk, partner)
        assert len(theirs) == 2
        for m, f in zip(msgs, theirs):
            good = goodcrc_header(int.from_bytes(m[:2], "little"))
            if mode == "wrong_id":
                assert f["crc_ok"] and f["header"] != good
            else:
                assert not f["crc_ok"] and f["header"] == good
    rig, partner = ideal_rig(clk, msgs, "silent")
    assert partner.got == msgs and not partner.sent
    # the status rules on outboxes written by hand
    ends = [f["end"] for f in line(rig.edges(CC), clk, partner)[0]]
    ms = lambda x: int(x * 1e-3 * clk)  # noqa: E731
    rig.out[0], rig.out_at[0] = [1, 1], [e + ms(1.0) for e in ends]
    assert not status_problems(rig, partner, msgs, "silent")
    rig.out_at[0] = [e + ms(0.5) for e in ends]
    assert status_problems(rig, partner, msgs, "silent")
    rig, partner = ideal_rig(clk, msgs, "ack")
    rig.out[0], rig.out_at[0] = [0, 0], [r["end"] + 10 for r in partner.sent]
    assert not status_problems(rig, partner, msgs, "ack")
    rig.out[0] = [0, 1]
    assert status_problems(rig, partner, msgs, "ack")


@pj.need_sigrok()
def test_usb_power_delivery_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    rig, partner, msgs = run_fw(clk, n=2, path=str(null))
    pk, _ = decoded(rig.edges(CC), clk, tmp_path / "n.vcd")
    assert pk != expected(msgs)
    assert status_problems(rig, partner, msgs, "ack")


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): one Request with one
    data object and the partner's GoodCRC. check() reads rig.edges,
    rig.clk_hz and rig.cycles only."""
    clk = clk_hz
    msg = RTL_MSG

    def check(rig):
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            pk, warnings = decoded(rig.edges(CC), rig.clk_hz, os.path.join(d, "rtl.vcd"))
        assert not warnings, warnings[:5]
        assert pk == expected([msg]), "sent %s and its GoodCRC, sigrok read %s" % (msg.hex(), pk)

    ns = 2 * frame_ns(msg) + DELAY_US * 1e3 + 250_000
    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg), models=[Partner(clk)],
                cycles=int(ns * 1e-9 * clk), pins={"cc": CC}, check=check)


@pj.need_sigrok()
def test_usb_power_delivery_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
