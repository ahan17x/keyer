# SPDX-License-Identifier: Apache-2.0
"""An outside judge for Keyer's 10BASE-T firmware, written from published
sources only (the fact rows PE.n are in the factory's peers/eth/facts.md;
none of this file was written from the project's firmware, models,
serializer or spec, and it imports none of them).

What it holds:

  * the frame check sequence: zlib's CRC-32 (binascii.crc32), appended
    least significant byte first (PE.7, PE.8);
  * encode(): frame bytes to a 10BASE-T line waveform (Manchester, the
    802.3 convention: a 1 is low then high, a 0 high then low, PE.3; bytes
    least significant bit first, PE.6), behind the preamble and SFD (PE.5),
    with a start-of-idle tail (PE.12), a clock offset in ppm and random or
    worst-case jitter in ns; offsets past PE.10 and jitter past PE.9 are
    refused unless asked for with beyond_limit=True;
  * sample(): that waveform sampled onto a clock grid, the way a
    synchronous input sees it: the level at one instant per cycle, so a
    transition is seen in the first cycle whose sampling instant is at or
    after it (a quantisation of up to one clock period, on top of the
    jitter);
  * decode(): per-cycle (or per-change) TX+ / TX- levels to link pulses
    and frames, with a phase-tracking bit clock; invert=True swaps the pair
    (the planted wrong decoder);
  * timing(): the zero crossings of a decoded frame against a fitted
    half-bit grid (bit rate in ppm, the largest deviation in ns);
  * write_pcap(): its own pcap writer (tcpdump.org pcap-savefile(5)):
    LINKTYPE_ETHERNET (1), each record the frame from the destination
    address to the FCS, the FCS included, and the header's FCS-length
    field set (P = 1, FCS len = 2 sixteen-bit words, PE.15, PE.16);
  * tshark(): runs TShark with its own FCS check on (eth.check_fcs, and
    eth.fcs:always or, on an older Wireshark, eth.assume_fcs:TRUE, PE.17)
    and returns, per frame, whether it parsed and the FCS status.

Nothing here needs the chip; tools/test_peers_eth.py checks it alone, and
test/test_peers_eth.py uses it on the chip's pads.
"""

import binascii
import os
import random
import re
import shutil
import struct
import subprocess

BIT_NS = 100.0              # 10 Mbit/s (PE.1)
HALF_NS = BIT_NS / 2
JITTER_LIMIT_NS = 13.5      # receiver jitter allowance per zero crossing (PE.9)
PPM_LIMIT = 100.0           # clock tolerance (PE.10, secondary and generic: unverified for clause 14)
TAIL_NS = 300.0             # start of idle sent by encode(): about 3 bit times positive (PE.12, unverified)
PREAMBLE = bytes([0x55] * 7 + [0xD5])       # PE.5
MIN_FRAME, MAX_FRAME = 64, 1518             # destination to FCS (PE.13)
BROADCAST = "ff:ff:ff:ff:ff:ff"
GAIN = 1 / 32                # decode(): the bit clock's phase correction per mid-bit change


# ---------------------------------------------------------------- frames

def fcs(frame):
    """The four FCS bytes of `frame` (destination to the end of the payload),
    in the order they are sent: CRC-32/ISO-HDLC (zlib), least significant
    byte first (PE.7, PE.8)."""
    return struct.pack("<I", binascii.crc32(bytes(frame)) & 0xFFFFFFFF)


def with_fcs(frame):
    return bytes(frame) + fcs(frame)


def fcs_ok(frame_with_fcs):
    b = bytes(frame_with_fcs)
    return len(b) >= 5 and fcs(b[:-4]) == b[-4:]


def need_scapy():
    """The scapy module, or None when it is not installed."""
    try:
        from scapy.layers.l2 import Ether  # noqa: F401
        from scapy.packet import Raw  # noqa: F401
    except Exception:
        return None
    import scapy
    return scapy


def scapy_frame(payload, dst=BROADCAST, src="02:4b:45:59:45:52", ethertype=0x88B5):
    """The frame without its FCS, built by scapy: Ether()/Raw(). scapy adds
    no Ethernet FCS of its own; with_fcs() appends it."""
    from scapy.layers.l2 import Ether
    from scapy.packet import Raw
    return bytes(Ether(dst=dst, src=src, type=ethertype) / Raw(load=bytes(payload)))


def bits_lsb_first(data):
    """The bits of `data` in the order they are sent: each byte least
    significant bit first (PE.6)."""
    return [(b >> i) & 1 for b in bytes(data) for i in range(8)]


def bytes_lsb_first(bits):
    out = bytearray()
    for k in range(len(bits) // 8):
        v = 0
        for i in range(8):
            v |= bits[8 * k + i] << i
        out.append(v)
    return bytes(out)


# ---------------------------------------------------------------- encoder

class LimitError(ValueError):
    """encode() refuses an offset or a jitter past the standard's limit."""


def halves(bits):
    """+1 / -1 for each half bit (positive differential = +1): a 1 is low
    then high, a 0 high then low (PE.3)."""
    out = []
    for b in bits:
        out += [-1, +1] if b else [+1, -1]
    return out


def encode(frame, ppm=0.0, jitter_ns=0.0, mode="uniform", seed=1, tail_ns=TAIL_NS,
           preamble=PREAMBLE, beyond_limit=False):
    """The line waveform of `frame` (the bytes after the SFD, FCS included):
    a list of (t_ns, level) changes, level +1 (positive), -1 (negative) or 0
    (idle), starting with the change from idle at t = 0 and ending with the
    return to idle after the start-of-idle tail.

    ppm: the transmitter's clock offset (positive = fast: every time is
    divided by 1 + ppm * 1e-6). jitter_ns: each change after the first is
    moved by up to that much: mode "uniform" (uniform in [-j, j], seeded),
    "sign" (+j or -j at random) or "alternate" (+j, -j, +j, ...: pulses
    alternately 2j wider and narrower, the corners PE.9 describes). Past
    PPM_LIMIT or JITTER_LIMIT_NS this raises LimitError unless
    beyond_limit; jitter that would reorder two changes raises ValueError."""
    if not beyond_limit:
        if abs(ppm) > PPM_LIMIT:
            raise LimitError("clock offset %g ppm is past the %g ppm limit (PE.10)" % (ppm, PPM_LIMIT))
        if abs(jitter_ns) > JITTER_LIMIT_NS:
            raise LimitError("jitter %g ns is past the %g ns limit (PE.9)" % (jitter_ns, JITTER_LIMIT_NS))
    hs = halves(bits_lsb_first(bytes(preamble) + bytes(frame)))
    # ideal changes: (time, new level)
    ch = [(0.0, hs[0])]
    for k in range(1, len(hs)):
        if hs[k] != hs[k - 1]:
            ch.append((k * HALF_NS, hs[k]))
    end_bits = len(hs) * HALF_NS
    if hs[-1] != +1:
        ch.append((end_bits, +1))
    ch.append((end_bits + tail_ns, 0))
    scale = 1.0 / (1.0 + ppm * 1e-6)
    rng = random.Random(seed)
    out = [(0.0, ch[0][1])]
    for k, (t, lv) in enumerate(ch[1:], 1):
        if mode == "uniform":
            j = rng.uniform(-jitter_ns, jitter_ns)
        elif mode == "sign":
            j = jitter_ns if rng.random() < 0.5 else -jitter_ns
        elif mode == "alternate":
            j = jitter_ns if k % 2 else -jitter_ns
        else:
            raise ValueError("mode %r" % mode)
        out.append((t * scale + j, lv))
    for (a, _), (b, _) in zip(out, out[1:]):
        if not b > a:
            raise ValueError("jitter %g ns reorders two changes (%g, %g)" % (jitter_ns, a, b))
    return out


def sample(wave, clk_ns, phase_ns=0.0, n=None):
    """Per-cycle levels of `wave` (encode()'s list): cycle k sees the level
    at phase_ns + k * clk_ns. A change at t is first seen in cycle
    ceil((t - phase_ns) / clk_ns). n cycles (default: to the end of the
    wave, plus one idle cycle)."""
    end = wave[-1][0]
    if n is None:
        n = int((end - phase_ns) / clk_ns) + 2
    out = [0] * n
    i, lv = 0, 0
    for k in range(n):
        t = phase_ns + k * clk_ns
        while i < len(wave) and wave[i][0] <= t:
            lv = wave[i][1]
            i += 1
        out[k] = lv
    return out


def comparator(levels):
    """What a comparator on the receive pair gives: 1 for a positive
    differential, 0 otherwise (negative and idle look the same)."""
    return [1 if v > 0 else 0 for v in levels]


def pair(levels):
    """Per-cycle (TX+, TX-) for +1 / -1 / 0 levels."""
    return [(1, 0) if v > 0 else (0, 1) if v < 0 else (0, 0) for v in levels]


# ---------------------------------------------------------------- decoder

def changes_from_pairs(pairs, start=0):
    """Run-length [(cycle, p, n)] of per-cycle (p, n) pairs."""
    out, prev = [], None
    for k, pn in enumerate(pairs):
        if pn != prev:
            out.append((start + k, pn[0], pn[1]))
            prev = pn
    return out


def _level(p, n):
    if p is None or n is None:
        return 0                    # not driven: no differential
    if p and not n:
        return +1
    if n and not p:
        return -1
    if p and n:
        return "B"                  # both high: not a 10BASE-T level
    return 0


def decode(changes, end_cycle, clk_ns, invert=False, bit_ns=BIT_NS):
    """Decode TX+ / TX- levels into events.

    changes: [(cycle, p, n)], the cycle at which the pair takes the levels
    (p, n) (1, 0 or None for not driven), in cycle order; the last level
    lasts to end_cycle. clk_ns: the clock period. invert swaps the pair.

    Returns a list of dicts, one per burst of non-idle line (each with
    'kind', 'start_ns', 'end_ns', 'errors'):
      kind 'pulse': 'level' (+1 or -1) and 'width_ns';
      kind 'frame': 'bytes' (after the SFD, FCS included), 'bits',
        'preamble_bits' (bits up to the end of the SFD), 'dribble' (bits
        past the last whole byte), 'tail_ns' (from the end of the last bit
        cell to idle) and 'tail_level', 'crossings' ((half-bit index, time) of each + / -
        change the bit clock placed).
    A burst with + / - changes is decoded with a bit clock started from the
    leading preamble changes (averaged), that predicts each mid-bit change
    one bit after the last and corrects its phase by GAIN of the error of
    every change, mid-bit or boundary: a change within a quarter bit of the
    prediction is the
    mid-bit change (rising = 1, falling = 0, PE.3), one a quarter bit
    earlier or more is a bit-boundary change, and a prediction passed by
    more than a quarter bit with no change ends the bits (a code violation
    when the line has not gone to idle at once)."""
    segs = []                                       # [t0, t1, level]
    for i, (c, p, n) in enumerate(changes):
        if invert:
            p, n = n, p
        lv = _level(p, n)
        c1 = changes[i + 1][0] if i + 1 < len(changes) else end_cycle
        if c1 <= c:
            continue
        if segs and segs[-1][2] == lv:
            segs[-1][1] = c1 * clk_ns
        else:
            segs.append([c * clk_ns, c1 * clk_ns, lv])
    events, i = [], 0
    while i < len(segs):
        if segs[i][2] == 0:
            i += 1
            continue
        j = i
        while j < len(segs) and segs[j][2] != 0:
            j += 1
        events.append(_burst(segs[i:j], bit_ns))
        i = j
    return events


def _burst(segs, T):
    start, end = segs[0][0], segs[-1][1]
    ev = {"start_ns": start, "end_ns": end, "errors": []}
    if any(s[2] == "B" for s in segs):
        ev["errors"].append("both lines high in %d segment(s)" % sum(s[2] == "B" for s in segs))
    trans = [(b[0], +1 if b[2] == +1 else -1) for a, b in zip(segs, segs[1:])
             if a[2] in (1, -1) and b[2] in (1, -1)]
    if not trans:
        ev.update(kind="pulse", level=segs[0][2], width_ns=end - start)
        return ev
    ev["kind"] = "frame"
    # the bit clock's start: the leading changes about one bit apart (the
    # preamble has only mid-bit changes, PE.5), at most 16, averaged
    n0 = 1
    while n0 < min(len(trans), 16) and 0.6 * T <= trans[n0][0] - trans[n0 - 1][0] <= 1.4 * T:
        n0 += 1
    phase = sum(trans[i][0] - i * T for i in range(n0)) / n0 + (n0 - 1) * T
    bits = [1 if trans[i][1] > 0 else 0 for i in range(n0)]
    grid = [(2 * i + 1, trans[i][0]) for i in range(n0)]      # (half-bit index, time)
    k = n0
    while k < len(trans):
        t, d = trans[k]
        m = phase + T
        if t <= m - T / 4:
            b = m - T / 2                   # the bit boundary
            if t < b - T / 4:
                ev["errors"].append("change %.1f ns after a mid-bit change at %.1f ns" % (t - phase, phase))
            else:
                grid.append((2 * len(bits), t))
                phase += (t - b) * GAIN
            k += 1
            continue
        if t <= m + T / 4:
            bits.append(1 if d > 0 else 0)
            grid.append((2 * len(bits) - 1, t))
            phase = m + (t - m) * GAIN
            k += 1
            continue
        ev["errors"].append("no mid-bit change near %.1f ns (bit %d); the next change is at %.1f ns"
                            % (m, len(bits), t))
        break
    last_end = phase + T / 2
    ev["tail_ns"] = end - last_end
    ev["tail_level"] = segs[-1][2]
    ev["bits"] = bits
    ev["crossings"] = grid
    # the SFD: the first two 1s in a row (preamble 1010..., SFD 10101011, PE.5)
    sfd = next((n for n in range(1, len(bits)) if bits[n] and bits[n - 1]), None)
    if sfd is None:
        ev["errors"].append("no SFD in %d bits" % len(bits))
        ev.update(bytes=b"", preamble_bits=len(bits), dribble=0)
        return ev
    pre = bits[:sfd + 1]
    if any(pre[n] == pre[n + 1] for n in range(len(pre) - 2)):
        ev["errors"].append("the preamble does not alternate")
    data = bits[sfd + 1:]
    ev.update(bytes=bytes_lsb_first(data), preamble_bits=len(pre), dribble=len(data) % 8)
    return ev


def frames(events):
    return [e for e in events if e["kind"] == "frame"]


def timing(ev, half_ns=HALF_NS):
    """The zero crossings of a decoded frame against a least-squares half-bit
    grid: (rate offset in ppm, positive = fast; the largest deviation from
    the fitted grid in ns; the number of crossings). Each crossing's place
    on the grid is the one the decoder gave it."""
    ks = [k for k, _ in ev["crossings"]]
    ts = [t for _, t in ev["crossings"]]
    n = len(ts)
    if n < 2:
        return 0.0, 0.0, n
    mk, mt = sum(ks) / n, sum(ts) / n
    sxx = sum((k - mk) ** 2 for k in ks)
    b = sum((k - mk) * (t - mt) for k, t in zip(ks, ts)) / sxx
    a = mt - b * mk
    dev = max(abs(t - (a + b * k)) for k, t in zip(ks, ts))
    return (half_ns / b - 1.0) * 1e6, dev, n


# ---------------------------------------------------------------- pcap

LINKTYPE_ETHERNET = 1
FCS_FIELD = (2 << 28) | (1 << 26)     # FCS len = 2 sixteen-bit words, P = 1 (PE.16)


def write_pcap(path, records, fcs_field=True):
    """records: [(frame bytes, time in ns)]; the frame from the destination
    to the FCS. Little-endian pcap 2.4, microsecond timestamps, snaplen
    65535, LINKTYPE_ETHERNET with the FCS-length field (PE.15, PE.16)."""
    lt = LINKTYPE_ETHERNET | (FCS_FIELD if fcs_field else 0)
    with open(path, "wb") as f:
        f.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, lt))
        for data, t_ns in records:
            us = int(round(t_ns / 1000.0))
            f.write(struct.pack("<IIII", us // 1000000, us % 1000000, len(data), len(data)))
            f.write(bytes(data))
    return path


# ---------------------------------------------------------------- tshark

def tshark_path():
    """KEYER_TSHARK (a path, or "none" for none), else tshark on PATH, else
    Homebrew's; None when there is none."""
    v = os.environ.get("KEYER_TSHARK")
    if v:
        return None if v == "none" else v
    return shutil.which("tshark") or (
        "/opt/homebrew/bin/tshark" if os.path.exists("/opt/homebrew/bin/tshark") else None)


_PREFS = {}


def fcs_prefs(tshark=None):
    """The -o options that make TShark treat the last four bytes as the FCS
    and check it (PE.17): eth.fcs:always where the preference exists
    (Wireshark 5.0.1 has it), else eth.assume_fcs:TRUE; and
    eth.check_fcs:TRUE."""
    tshark = tshark or tshark_path()
    if tshark not in _PREFS:
        out = subprocess.run([tshark, "-G", "defaultprefs"], capture_output=True, text=True,
                             timeout=120).stdout
        names = set(re.findall(r"^#?(eth\.[a-z_]+):", out, re.M))
        opts = []
        if "eth.fcs" in names:
            opts += ["-o", "eth.fcs:always"]
        elif "eth.assume_fcs" in names:
            opts += ["-o", "eth.assume_fcs:TRUE"]
        else:
            raise RuntimeError("this TShark has neither eth.fcs nor eth.assume_fcs")
        if "eth.check_fcs" not in names:
            raise RuntimeError("this TShark has no eth.check_fcs preference")
        opts += ["-o", "eth.check_fcs:TRUE"]
        _PREFS[tshark] = opts
    return list(_PREFS[tshark])


FIELDS = ("frame.number", "frame.len", "frame.protocols", "eth.dst", "eth.src", "eth.type",
          "eth.fcs", "eth.fcs.status", "_ws.malformed", "_ws.expert.message")
# eth.fcs.status is Wireshark's checksum status: 0 bad, 1 good, 2 unverified, 3 not present
FCS_STATUS = {"0": "bad", "1": "good", "2": "unverified", "3": "not present", "4": "illegal"}


def tshark(path, tshark=None):
    """Per frame of the pcap at `path`, as TShark dissects it with its FCS
    check on: a dict with 'number', 'len', 'protocols', 'dst', 'src',
    'type', 'fcs', 'fcs_status' ('good', 'bad', 'unverified', ...),
    'malformed', 'expert', and 'parsed' (an Ethernet layer, no malformed
    mark) and 'good' (parsed and the FCS status is good)."""
    tshark = tshark or tshark_path()
    cmd = [tshark, "-n", "-r", path] + fcs_prefs(tshark) + [
        "-T", "fields", "-E", "separator=\t", "-E", "occurrence=a", "-E", "aggregator=|"]
    for fld in FIELDS:
        cmd += ["-e", fld]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise RuntimeError("tshark failed (%d): %s" % (r.returncode, r.stderr))
    out = []
    for line in r.stdout.splitlines():
        v = line.split("\t")
        v += [""] * (len(FIELDS) - len(v))
        d = dict(number=int(v[0]), len=int(v[1]), protocols=v[2], dst=v[3], src=v[4], type=v[5],
                 fcs=v[6], fcs_status=FCS_STATUS.get(v[7], v[7] or None), malformed=bool(v[8]),
                 expert=v[9])
        d["parsed"] = "eth" in d["protocols"].split(":") and not d["malformed"]
        d["good"] = d["parsed"] and d["fcs_status"] == "good"
        out.append(d)
    return out


def tshark_text(path, tshark=None):
    """TShark's full dissection (-V) with the same preferences, for the record."""
    tshark = tshark or tshark_path()
    r = subprocess.run([tshark, "-n", "-r", path, "-V"] + fcs_prefs(tshark),
                       capture_output=True, text=True, timeout=600)
    return r.stdout + r.stderr


# ---------------------------------------------------------------- line models for a cycle loop

class PairRecorder:
    """on_cycle(m): records m.uio_out / m.uio_oe bits `p` and `n` (push-pull:
    a pin with its output enable off is not driven, None) as changes
    [(cycle, p, n)], m.cycle being the cycle whose pads m shows."""

    def __init__(self, p=0, n=1):
        self.p, self.n = p, n
        self.changes = []
        self.last = None
        self.cycle = 0

    def on_cycle(self, m):
        out, oe = m.uio_out, m.uio_oe
        lv = ((out >> self.p) & 1 if (oe >> self.p) & 1 else None,
              (out >> self.n) & 1 if (oe >> self.n) & 1 else None)
        self.cycle = m.cycle
        if lv != self.last:
            self.changes.append((m.cycle, lv[0], lv[1]))
            self.last = lv

    def last_change(self):
        return self.changes[-1][0] if self.changes else 0

    def decode(self, clk_ns, invert=False, end_cycle=None):
        return decode(self.changes, (self.cycle + 1) if end_cycle is None else end_cycle,
                      clk_ns, invert)


class RxDriver:
    """on_cycle(m): drives bit `bit` of m.ext_ui from queued per-cycle levels
    (0 when the queue is empty: the comparator's idle)."""

    def __init__(self, bit=3):
        self.bit = bit
        self.queue = []
        self.pos = 0
        self.started = []           # the cycle each send() began

    def send(self, levels):
        self.queue = list(levels)
        self.pos = 0
        self.started.append(None)

    def busy(self):
        return self.pos < len(self.queue)

    def on_cycle(self, m):
        v = 0
        if self.pos < len(self.queue):
            if self.pos == 0:
                self.started[-1] = m.cycle
            v = self.queue[self.pos] & 1
            self.pos += 1
        m.ext_ui = (m.ext_ui & ~(1 << self.bit) & 0xFF) | (v << self.bit)
