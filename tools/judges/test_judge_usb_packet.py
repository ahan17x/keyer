"""Hidden judge, catalogue tier 2, T2-37: sigrok's `usb_packet`, stacked on
`usb_signalling` (USB low-speed packets on D+/D-).

Keyer is a low-speed USB function with one interrupt IN endpoint, address
ADDR, endpoint EP. The judge plays the host in Python on the pins (Bus,
Host): every ROUND bit times it sends an IN token to the function; the
function answers NAK, or DATA0/DATA1 carrying the next message from thread
0's inbox; the host ACKs good data (once it withholds the ACK, and the
function must send the same packet again with the same PID). Between polls
the host sends traffic the function must ignore: an IN to another address,
an OUT and DATA0 to the function's IN-only endpoint, an IN to an endpoint
the function does not have, and an IN with a wrong CRC-5. The recording of
D+ and D- is decoded by usb_signalling (low-speed) and usb_packet at the
pinned commit; the whole bus transcript must be the expected one, with no
error annotation except the CRC-5 error of the deliberately bad token.

Facts: facts.md (KT37.n). Task sheet: TASK.md.
"""

import bisect
import os
import random
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "usb_packet.s"
DP, DM = 4, 5                 # uio4 = D+ (serializer pair 2, P), uio5 = D- (N)
PINS = {"dp": DP, "dm": DM}
PULLUPS = 0xFF & ~(1 << DP)   # the host's pull-down on D+, the function's pull-up on D- (KT37.3)
BIT_HZ = 1_500_000            # low speed (KT37.1)
BIT_NS = 1e9 / BIT_HZ
ADDR, EP = 44, 1              # the function's address and its interrupt IN endpoint
OTHER_ADDR = ADDR ^ 0x40      # 108: another function on the bus
OTHER_EP = 2                  # an endpoint the function does not have

T_START = 50                  # bit times from the start of the run to the first IN token
ROUND = 400                   # bit times from one poll to the next
DISTRACT_AT = 200             # bit times from a poll to that round's other traffic
ACK_DELAY = 3                 # host: its ACK starts 3 bit times after the function's SE0-to-J
HOST_GAP = 3                  # host: OUT token to its DATA0
HOST_TIMEOUT = 18             # host: waits 18 bit times for an answer (KT37.13)
SPARE = 3                     # polls the function may NAK before it is done
DEV_TURN = 4                  # the judge's own function model answers after 4 bit times

# limits on the function's packets (KT37.1, KT37.9, KT37.10, KT37.11, KT37.12)
RATE_TOL = 0.015
JIT_NEXT_NS = 25.0
JIT_PAIR_NS = 10.0
DEOP_NS = (-40.0, 100.0)
SE0_NS = (1250.0, 1500.0)
TURN_BITS = (2.0, 6.5)

STACK = ["usb_signalling:dp=dp:dm=dm:signalling=low-speed", "usb_packet:signalling=low-speed"]
SIG_OK = {"0", "1", "J", "K", "SE0", "SOP", "EOP", "Stuff bit: 0"}


def pid_byte(t):
    """PID: the 4-bit type, then its complement (KT37.15)."""
    return t | ((~t & 0xF) << 4)


PID = {"OUT": pid_byte(0x1), "IN": pid_byte(0x9), "DATA0": pid_byte(0x3), "DATA1": pid_byte(0xB),
       "ACK": pid_byte(0x2), "NAK": pid_byte(0xA)}
PID_NAME = {v: k for k, v in PID.items()}
OUT_DATA = bytes([0x00, 0xFF, 0xFF, 0x3C, 0xA5, 0x80, 0x01, 0x7E])   # the OUT's DATA0 (ignored)


def messages():
    """Four messages of 1 to 8 bytes; the first is 8 bytes and needs stuffing."""
    rng = random.Random(37)
    out = [bytes([0xFF, 0xFF, 0x00, rng.randrange(256), 0xFE, 0x7F, 0xFF, rng.randrange(256)])]
    for _ in range(3):
        out.append(bytes(rng.randrange(256) for _ in range(rng.randrange(1, 9))))
    return out


# ---------------------------------------------------------------- bits and symbols

def bits_of(data):
    return [(b >> i) & 1 for b in data for i in range(8)]        # least significant bit first (KT37.14)


def crc_bits(bits, poly, init, width):
    """USB CRC, reflected: seeded with ones, sent inverted, LSb first (KT37.17, KT37.18)."""
    r = init
    for b in bits:
        fb = (r ^ b) & 1
        r >>= 1
        if fb:
            r ^= poly
    r ^= init
    return [(r >> i) & 1 for i in range(width)]


def crc5(bits):
    return crc_bits(bits, 0x14, 0x1F, 5)


def crc16(bits):
    return crc_bits(bits, 0xA001, 0xFFFF, 16)


def token_bits(pid, addr, ep, bad_crc=False):
    f = [(addr >> i) & 1 for i in range(7)] + [(ep >> i) & 1 for i in range(4)]
    c = crc5(f)
    if bad_crc:
        c[4] ^= 1
    return bits_of([0x80, PID[pid]]) + f + c


def data_bits(pid, data):
    d = bits_of(data)
    return bits_of([0x80, PID[pid]]) + d + crc16(d)


def handshake_bits(pid):
    return bits_of([0x80, PID[pid]])


def symbols(bits):
    """Bit stuffing (a 0 after six 1s, the SYNC's last 1 counted, also before
    the EOP), NRZI from J, then the EOP: SE0, SE0, J (KT37.4 to KT37.7)."""
    out, line, ones = [], "J", 0

    def emit(b):
        nonlocal line
        if not b:
            line = "K" if line == "J" else "J"
        out.append(line)

    for b in bits:
        emit(b)
        ones = ones + 1 if b else 0
        if ones == 6:
            emit(0)
            ones = 0
    return out + ["0", "0", "J"]


LEVELS = {"J": (0, 1), "K": (1, 0), "0": (0, 0)}             # low speed (KT37.2)


def sym_of(dp, dm):
    return {(0, 1): "J", (1, 0): "K", (0, 0): "0", (1, 1): "1"}[(dp, dm)]


def runs_to_bits(runs, bitc):
    """runs: [(symbol, cycles)] of J and K from the SOP to the EOP's SE0.
    NRZI decoded and unstuffed: (bits, stuff error)."""
    raw, prev = [], "J"
    for s, n in runs:
        k = max(1, int(round(n / bitc)))
        raw += [0 if s != prev else 1] + [1] * (k - 1)
        prev = s
    out, ones, err = [], 0, False
    for b in raw:
        if ones == 6:
            err = err or b == 1
            ones = 0
            continue
        out.append(b)
        ones = ones + 1 if b else 0
    return out, err


def parse(bits, stuff_err=False):
    """A packet's fields from its unstuffed bits."""
    p = {"bits": bits, "stuff_err": stuff_err, "sync": None, "pid": None, "name": None}
    if len(bits) < 16:
        return p
    by = [sum(bits[i + k] << k for k in range(8)) for i in range(0, len(bits) - 7, 8)]
    p["sync"], p["pid"] = by[0], by[1]
    p["name"] = PID_NAME.get(by[1])
    if p["name"] in ("IN", "OUT"):
        if len(bits) == 32:
            f = bits[16:27]
            p["addr"] = sum(f[i] << i for i in range(7))
            p["ep"] = sum(f[7 + i] << i for i in range(4))
            p["crc_ok"] = crc5(f) == bits[27:32]
        else:
            p["crc_ok"] = False
    elif p["name"] in ("DATA0", "DATA1"):
        d = bits[16:-16]
        p["data"] = bytes(by[2:-2]) if len(bits) >= 32 else b""
        p["crc_ok"] = len(bits) >= 32 and len(d) % 8 == 0 and crc16(d) == bits[-16:]
    p["ok"] = (not stuff_err and p["sync"] == 0x80 and p["name"] is not None
               and p.get("crc_ok", len(bits) == 16))
    return p


# ---------------------------------------------------------------- the bus in Python

class Agent:
    """One side of the bus run by a script (a generator) that yields
    ("until", cycle), ("send", bits) -> the cycle of the EOP's SE0-to-J, or
    ("listen", deadline or None) -> a parsed packet with "sop", "se0", "end", or None."""

    def __init__(self, clk_hz):
        self.bitc = clk_hz / BIT_HZ
        self.gen = self.script()
        self.wait = self.gen.send(None)
        self.tx = None                  # (cycle of each symbol boundary, symbols)
        self.rx = None                  # [(symbol, start cycle)] while a packet comes in
        self.prev = "J"
        self.done = False

    def cyc(self, bits):
        return int(round(bits * self.bitc))

    def drive(self, c):
        if self.tx is None:
            return None
        bounds, syms = self.tx
        i = bisect.bisect_right(bounds, c) - 1
        return syms[i] if 0 <= i < len(syms) else None

    def _resume(self, value):
        try:
            self.wait = self.gen.send(value)
        except StopIteration:
            self.wait, self.done = None, True

    def tick(self, c, lv):
        """Called once a cycle with the bus symbol seen now."""
        prev, self.prev = self.prev, lv
        for _ in range(4):                       # a script may take several steps in one cycle
            w = self.wait
            if w is None:
                return
            kind = w[0]
            if kind == "until":
                if c < w[1]:
                    return
                self._resume(c)
            elif kind == "send":
                if self.tx is None:
                    syms = symbols(w[1])
                    bounds = [c + self.cyc(i) for i in range(len(syms) + 1)]
                    self.tx = (bounds, syms)
                    self.tx_eop = bounds[len(syms) - 1]
                    return
                if c < self.tx[0][-1]:
                    return
                self.tx = None
                self._resume(self.tx_eop)
            elif kind == "listen":
                if self.rx is None:
                    if lv == "K" and prev == "J":
                        self.rx = [("K", c)]
                        return
                    if w[1] is not None and c >= w[1]:
                        self._resume(None)
                        continue
                    return
                if lv != self.rx[-1][0]:
                    if self.rx[-1][0] == "0" and lv != "0":
                        rx, self.rx = self.rx, None
                        runs = [(s, rx[i + 1][1] - t) for i, (s, t) in enumerate(rx[:-1])]
                        p = parse(*runs_to_bits(runs, self.bitc))
                        p.update(sop=rx[0][1], se0=rx[-1][1], end=c)
                        self._resume(p)
                        continue
                    self.rx.append((lv, c))
                return


class Host(Agent):
    """The judge's USB host (KT37.12, KT37.13, KT37.21)."""

    def __init__(self, clk_hz, n_msgs, drop=1, max_rounds=None):
        self.n, self.drop = n_msgs, drop
        self.max_rounds = max_rounds if max_rounds is not None else n_msgs + (drop is not None) + 1 + SPARE
        self.acked, self.dropped = 0, False
        self.ack_sop = []               # cycle each ACK the host sent began
        self.got = []                   # data the host accepted
        self.answers = []               # (round, parsed packet or None) for each poll
        self.collisions = 0
        super().__init__(clk_hz)

    def script(self):
        final = None
        for r in range(self.max_rounds):
            yield ("until", self.cyc(T_START + r * ROUND))
            end = yield ("send", token_bits("IN", ADDR, EP))
            p = yield ("listen", end + self.cyc(HOST_TIMEOUT))
            self.answers.append((r, p))
            if p is not None and p["ok"] and p["name"] in ("DATA0", "DATA1") and len(p["data"]) <= 8:
                if self.acked == self.drop and not self.dropped:
                    self.dropped = True          # as if the data had arrived corrupted (KT37.21)
                else:
                    self.ack_sop.append((yield ("until", p["end"] + self.cyc(ACK_DELAY))))
                    yield ("send", handshake_bits("ACK"))
                    self.acked += 1
                    self.got.append(p["data"])
            yield ("until", self.cyc(T_START + r * ROUND + DISTRACT_AT))
            k = r % 4
            if k == 0:
                yield ("send", token_bits("IN", OTHER_ADDR, EP))
            elif k == 1:
                e = yield ("send", token_bits("OUT", ADDR, EP))
                yield ("until", e + self.cyc(HOST_GAP))
                yield ("send", data_bits("DATA0", OUT_DATA))
            elif k == 2:
                yield ("send", token_bits("IN", ADDR, OTHER_EP))
            else:
                yield ("send", token_bits("IN", ADDR, EP, bad_crc=True))
            if final is None and self.acked >= self.n:
                final = r + 1                    # one more poll: the function must NAK it
            elif final is not None and r >= final:
                break
        yield ("until", self.cyc(T_START + (r + 1) * ROUND))


class Function(Agent):
    """The judge's own low-speed function (the self-check): answers an IN to
    ADDR/EP after DEV_TURN bit times, keeps its toggle until it sees an ACK.
    Like a device on a crystal, its bit time is a whole number of cycles
    (33 at 50 MHz: +1.0%)."""

    def __init__(self, clk_hz, msgs):
        self.msgs, self.i, self.toggle = list(msgs), 0, 0
        super().__init__(clk_hz)
        self.bitc = round(clk_hz / BIT_HZ)

    def script(self):
        while True:
            p = yield ("listen", None)
            if not (p["ok"] and p["name"] == "IN" and p["addr"] == ADDR and p["ep"] == EP):
                continue
            yield ("until", p["end"] + self.cyc(DEV_TURN))
            if self.i >= len(self.msgs):
                yield ("send", handshake_bits("NAK"))
                continue
            e = yield ("send", data_bits("DATA%d" % self.toggle, self.msgs[self.i]))
            q = yield ("listen", e + self.cyc(17))
            if q is not None and q["ok"] and q["name"] == "ACK":
                self.i += 1
                self.toggle ^= 1


class Bus:
    """The Rig model: the host (and the judge's own function, if any) drive the
    pads through set_ext; undriven, the resistors hold J (D+ low, D- high)."""

    def __init__(self, host, function=None):
        self.host, self.function = host, function

    def __call__(self, rig):
        c = rig.cycle
        lv = sym_of(rig.level(DP), rig.level(DM))
        agents = [self.host] + ([self.function] if self.function else [])
        for a in agents:
            a.tick(c, lv)
        d = self.host.drive(c)
        if d is not None and ((rig.m.uio_oe >> DP) & 1 or (rig.m.uio_oe >> DM) & 1):
            self.host.collisions += 1
        if d is None and self.function is not None:
            d = self.function.drive(c)
        dp, dm = LEVELS[d] if d is not None else LEVELS["J"]
        rig.set_ext(DP, dp)
        rig.set_ext(DM, dm)


# ---------------------------------------------------------------- the recording

def bus_timeline(dp_edges, dm_edges):
    """[(cycle, symbol)] on every change of the pair."""
    ev = sorted([(c, 0, v) for c, v in dp_edges] + [(c, 1, v) for c, v in dm_edges])
    out, lv, i = [], [None, None], 0
    while i < len(ev):
        c = ev[i][0]
        while i < len(ev) and ev[i][0] == c:
            lv[ev[i][1]] = ev[i][2]
            i += 1
        if None not in lv:
            s = sym_of(*lv)
            if not out or out[-1][1] != s:
                out.append((c, s))
    return out


def packets(dp_edges, dm_edges, clk_hz):
    """The packets of a recording, decoded in Python: parsed dicts with
    "sop", "trans" (cycles of every J/K change), "se0", "end"; and the
    cycles of any SE1 (both lines high) after the bus first showed J."""
    bitc = clk_hz / BIT_HZ
    tl = bus_timeline(dp_edges, dm_edges)
    out, se1, started, cur = [], [], False, None
    for i, (c, s) in enumerate(tl):
        if not started:
            started = s == "J"
            continue
        if s == "1":
            se1.append(c)
            cur = None
            continue
        if cur is None:
            if s == "K" and tl[i - 1][1] == "J":
                cur = [(c, s)]
            continue
        if cur[-1][1] == "0" and s != "0":
            runs = [(cur[k][1], cur[k + 1][0] - cur[k][0]) for k in range(len(cur) - 1)]
            p = parse(*runs_to_bits(runs, bitc))
            p.update(sop=cur[0][0], trans=[t for t, x in cur if x != "0"], se0=cur[-1][0], end=c,
                     nbits=sum(max(1, int(round(n / bitc))) for _, n in runs))
            out.append(p)
            cur = None
            continue
        cur.append((c, s))
    return out, se1


def roles(pks):
    """Which packets the function sent: a NAK, or a DATA packet that follows an
    IN token (a DATA packet after an OUT and every token and ACK are the host's).
    Anything else after an IN token, and any packet the host cannot have sent,
    also counts as the function's."""
    out = []
    for i, p in enumerate(pks):
        prev = pks[i - 1] if i else None
        if p["name"] in ("IN", "OUT", "ACK"):
            out.append("host")
        elif p["name"] in ("DATA0", "DATA1") and prev is not None and prev["name"] == "OUT":
            out.append("host")
        else:
            out.append("function")
    return out


def timing_problems(dp_edges, dm_edges, clk_hz):
    """The limits the decoder does not check, on the function's packets."""
    ns = 1e9 / clk_hz
    pks, se1 = packets(dp_edges, dm_edges, clk_hz)
    probs = ["SE1 (D+ and D- both high) at cycle %d" % c for c in se1[:3]]
    rl = roles(pks)
    nfun = 0
    for i, (p, who) in enumerate(zip(pks, rl)):
        if who != "function":
            continue
        nfun += 1
        at = "the function's packet at cycle %d (%s)" % (p["sop"], p["name"])
        t = (p["se0"] - p["sop"]) * ns / p["nbits"]               # its bit time, ns
        if abs(t / BIT_NS - 1) > RATE_TOL:
            probs.append("%s: bit time %.1f ns, more than 1.5%% from %.1f" % (at, t, BIT_NS))
        tr = p["trans"]
        for a, b in zip(tr, tr[1:]):
            d = (b - a) * ns
            if abs(d - round(d / t) * t) > JIT_NEXT_NS:
                probs.append("%s: transitions %.0f ns apart, %.1f ns off the bit grid" % (at, d, d - round(d / t) * t))
        for a, b in zip(tr, tr[2:]):
            d = (b - a) * ns
            if abs(d - round(d / t) * t) > JIT_PAIR_NS:
                probs.append("%s: paired transitions %.0f ns apart, %.1f ns off" % (at, d, d - round(d / t) * t))
        d = (p["se0"] - tr[-1]) * ns
        off = d - round(d / t) * t
        if not DEOP_NS[0] <= off <= DEOP_NS[1]:
            probs.append("%s: SE0 starts %.1f ns off the bit grid" % (at, off))
        w = (p["end"] - p["se0"]) * ns
        if not SE0_NS[0] <= w <= SE0_NS[1]:
            probs.append("%s: EOP SE0 %.0f ns wide" % (at, w))
        if i == 0 or rl[i - 1] != "host":
            probs.append("%s follows no host packet" % at)
        else:
            g = (p["sop"] - pks[i - 1]["end"]) * ns / t
            if not TURN_BITS[0] <= g <= TURN_BITS[1]:
                probs.append("%s: starts %.2f bit times after the host's EOP" % (at, g))
    return probs, nfun


# ---------------------------------------------------------------- sigrok's transcript

def sigrok_packets(anns):
    """[(text, [field texts])] from usb_packet, and the problem annotations
    of both layers: (start ns, text)."""
    pk = [a for a in anns if a.pd.startswith("usb_packet") and a.row == "Packets"]
    fields = [a for a in anns if a.pd.startswith("usb_packet") and a.row != "Packets"]
    out = [(a.text, [f.text for f in fields if a.start <= f.start < a.end]) for a in pk]
    probs = [(a.start, a.text) for a in anns if a.pd.startswith("usb_signalling") and a.text not in SIG_OK]
    probs += [(a.start, a.text) for a in fields + pk
              if "ERR" in a.text or "rror" in a.text or "Invalid" in a.text or "UNKNOWN" in a.text]
    return out, probs


def data_text(pid, data):
    return "%s [%s ]" % (pid, "".join(" %02X" % b for b in data))


def transcript_problems(anns, msgs, drop):
    """Checks sigrok's reading of the bus against the expected conversation.
    Returns a list of problems (empty when it is right)."""
    pk, probs = sigrok_packets(anns)
    bad = []
    tok = "IN ADDR %d EP %d" % (ADDR, EP)
    distract = [["IN ADDR %d EP %d" % (OTHER_ADDR, EP)],
                ["OUT ADDR %d EP %d" % (ADDR, EP), data_text("DATA0", OUT_DATA)],
                ["IN ADDR %d EP %d" % (ADDR, OTHER_EP)],
                [tok]]
    expected_err = 0
    i, r, delivered, toggle, acks, dropped, nak_after = 0, 0, 0, 0, 0, False, False

    def at(k):
        return pk[k][0] if k < len(pk) else "the end of the recording"

    while i < len(pk) and not bad:
        if pk[i][0] != tok or any("ERR" in f for f in pk[i][1]):
            bad.append("round %d: expected the host's %r, read %r" % (r, tok, at(i)))
            break
        i += 1
        txt = at(i)
        if txt == "NAK":
            i += 1
            if delivered == len(msgs):
                nak_after = True
        elif txt.startswith("DATA0 [") or txt.startswith("DATA1 ["):
            if delivered >= len(msgs):
                bad.append("round %d: %r after every message was delivered (expected NAK)" % (r, txt))
                break
            want = data_text("DATA%d" % toggle, msgs[delivered])
            if txt != want:
                bad.append("round %d: the function sent %r, expected %r" % (r, txt, want))
                break
            i += 1
            if acks == drop and not dropped:
                dropped = True
                if at(i) == "ACK":
                    bad.append("round %d: an ACK the host withheld" % r)
                    break
            else:
                if at(i) != "ACK":
                    bad.append("round %d: expected the host's ACK after %r, read %r" % (r, txt, at(i)))
                    break
                i += 1
                acks += 1
                delivered += 1
                toggle ^= 1
        else:
            bad.append("round %d: the IN token got %r, expected NAK, DATA0 or DATA1" % (r, txt))
            break
        for want in distract[r % 4]:
            if at(i) != want:
                bad.append("round %d: expected the host's %r, read %r (the function must not answer it)"
                           % (r, want, at(i)))
                break
            if r % 4 == 3:
                expected_err += 1
            i += 1
        r += 1
    if not bad and delivered < len(msgs):
        bad.append("%d of %d messages delivered in %d rounds" % (delivered, len(msgs), r))
    if not bad and not nak_after:
        bad.append("no IN token answered with NAK after the last message")
    errs = [p for p in probs if not p[1].startswith("CRC5 ERROR")]
    if errs:
        bad.append("error annotations: %s" % errs[:5])
    n5 = len(probs) - len(errs)
    if not bad and n5 != expected_err:
        bad.append("%d CRC5 errors read, %d tokens with a bad CRC-5 sent" % (n5, expected_err))
    return bad


# ---------------------------------------------------------------- runs

def fw_file():
    path = pj.fw_path(FW)
    if not os.path.exists(path):
        pytest.fail("%s not found: the firmware has not been written yet" % path)
    return path


def run(clk_hz, path=None, msgs=None, drop=1, function_model=False):
    """Runs the firmware (or a halting core plus the judge's own function
    model) against the host; returns (rig, host, msgs)."""
    msgs = messages() if msgs is None else msgs
    rig = pj.Rig(path or fw_file(), clk_hz, pullups=PULLUPS)
    if not function_model:
        for m in msgs:
            rig.send([len(m)] + list(m))
    host = Host(clk_hz, len(msgs), drop)
    rig.add(Bus(host, Function(clk_hz, msgs) if function_model else None))
    limit = int(round((T_START + (host.max_rounds + 1) * ROUND) * clk_hz / BIT_HZ))
    rig.run(until=lambda rg: host.done, limit=limit)
    return rig, host, msgs


_RUNS = {}


def fw_run(clk_hz):
    if clk_hz not in _RUNS:
        _RUNS[clk_hz] = run(clk_hz)
    return _RUNS[clk_hz]


def decode(rig, d, edges=None):
    return pj.decode(rig.vcd(os.path.join(str(d), "usb.vcd"), PINS, edges=edges), STACK)


def halt_fw(tmp_path):
    p = tmp_path / "halt.s"
    p.write_text("        halt\n")
    return str(p)


def broken_edges(rig):
    """The recording with one symbol of the function's first DATA packet's
    payload turned over (J and K swapped for one bit time), chosen so that the
    packet still has valid stuffing: the decoder must report a CRC-16 error."""
    dp, dm = rig.edges(DP), rig.edges(DM)
    pks, _ = packets(dp, dm, rig.clk_hz)
    rl = roles(pks)
    p = next(p for p, who in zip(pks, rl) if who == "function" and p["name"] in ("DATA0", "DATA1"))
    t = (p["se0"] - p["sop"]) / p["nbits"]
    for k in range(18, 40):
        c0, c1 = int(round(p["sop"] + k * t)), int(round(p["sop"] + (k + 1) * t))
        bdp, bdm = pj.invert(dp, c0, c1), pj.invert(dm, c0, c1)
        q = [x for x in packets(bdp, bdm, rig.clk_hz)[0] if x["sop"] == p["sop"]]
        if q and not q[0]["stuff_err"] and q[0]["bits"] != p["bits"] and len(q[0]["bits"]) == len(p["bits"]):
            return {"dp": bdp, "dm": bdm}
    raise AssertionError("no symbol to break in the packet at cycle %d" % p["sop"])


# ---------------------------------------------------------------- tests

def faults(report):
    """LATE, UNBOUNDED and LIMIT lines, waived or not (the CI refuses them)."""
    return [ln for ln in report.splitlines() if ln.split()[:1] and ln.split()[0] in ("LATE", "UNBOUNDED", "LIMIT")]


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_packet_fits(clk_hz):
    path = fw_file()
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    assert not faults(report), "check-timing at %d Hz: %s" % (clk_hz, faults(report))


def test_usb_packet_fits_nodefine():
    """--check-timing with no -D (the CI's form): no LATE, UNBOUNDED or LIMIT line."""
    import subprocess
    path = fw_file()
    p = subprocess.run([sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"],
                       capture_output=True, text=True, timeout=120)
    out = p.stdout + p.stderr
    assert p.returncode == 0, out
    assert not faults(out), faults(out)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_packet_decodes(clk_hz, tmp_path):
    rig, host, msgs = fw_run(clk_hz)
    bad = transcript_problems(decode(rig, tmp_path), msgs, drop=1)
    assert not bad, bad
    assert host.got == msgs, host.got
    # the host interface: one outbox byte per delivered message, its length,
    # once the host's ACK (SYNC and PID, 16 bit times) has been on the wire
    assert rig.out[0] == [len(m) for m in msgs], "outbox %s, expected %s" % (
        rig.out[0], [len(m) for m in msgs])
    for k, (c, a) in enumerate(zip(rig.out_at[0], host.ack_sop)):
        e = a + int(round(16 * clk_hz / BIT_HZ))
        assert c >= e, "outbox byte %d at cycle %d, before the host's ACK PID ended at %d" % (k, c, e)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_packet_timing(clk_hz):
    rig, host, msgs = fw_run(clk_hz)
    probs, nfun = timing_problems(rig.edges(DP), rig.edges(DM), clk_hz)
    assert not probs, probs[:8]
    assert host.collisions == 0, "the function drove D+ or D- during %d cycles of the host's packets" % host.collisions
    polls = [p for _, p in host.answers]
    assert polls and all(p is not None for p in polls), "an IN token got no answer within %d bit times" % HOST_TIMEOUT
    assert nfun >= len(polls), (nfun, len(polls))


@pj.need_sigrok()
def test_usb_packet_broken(tmp_path):
    rig, host, msgs = fw_run(pj.CLOCKS[0])
    anns = decode(rig, tmp_path, broken_edges(rig))
    assert any(a.text.startswith("CRC16 ERROR") for a in anns), "no CRC16 error read from the broken copy"
    assert transcript_problems(anns, msgs, drop=1)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_usb_packet_selfcheck_model(clk_hz, tmp_path):
    rig, host, msgs = run(clk_hz, halt_fw(tmp_path), function_model=True)
    anns = decode(rig, tmp_path)
    assert transcript_problems(anns, msgs, drop=1) == []
    probs, nfun = timing_problems(rig.edges(DP), rig.edges(DM), clk_hz)
    assert probs == [] and nfun == len(host.answers)
    assert host.got == msgs and host.collisions == 0
    anns = decode(rig, tmp_path, broken_edges(rig))
    assert any(a.text.startswith("CRC16 ERROR") for a in anns)
    assert transcript_problems(anns, msgs, drop=1)


def test_usb_packet_selfcheck_crc():
    """The judge's CRCs against the USB-IF white paper's examples (KT37.19)
    and the pinned decoder's own functions."""
    f = [int(x) for x in "10101000111"]                  # setup addr 15 endp e
    assert crc5(f) == [int(x) for x in "10111"]          # in the order sent
    f = [int(x) for x in "00001110010"]                  # in addr 70 endp 4
    assert crc5(f) == [int(x) for x in "01110"]
    assert crc16(bits_of([0, 1, 2, 3])) == [int(x) for x in "1111011101011110"]
    assert crc16(bits_of([0x23, 0x45, 0x67, 0x89])) == [int(x) for x in "0111000000111000"]
    src = pj.decoder_source("usb_packet", "pd.py")
    ns = {}
    exec(compile(src.split("class Decoder")[0].replace("import sigrokdecode as srd", ""), "pd", "exec"), ns)
    rng = random.Random(5)
    for _ in range(50):
        f = [rng.randrange(2) for _ in range(11)]
        assert ns["bitstr_to_num"]("".join(map(str, crc5(f)))) == ns["calc_crc5"]("".join(map(str, f)))
        d = bits_of(bytes(rng.randrange(256) for _ in range(rng.randrange(0, 9))))
        assert ns["bitstr_to_num"]("".join(map(str, crc16(d)))) == ns["calc_crc16"]("".join(map(str, d)))


@pj.need_sigrok()
def test_usb_packet_selfcheck_null(tmp_path):
    clk = pj.CLOCKS[0]
    rig, host, msgs = run(clk, halt_fw(tmp_path))
    assert transcript_problems(decode(rig, tmp_path), msgs, drop=1)
    probs, nfun = timing_problems(rig.edges(DP), rig.edges(DM), clk)
    assert nfun == 0 and all(p is None for _, p in host.answers)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py): one message, one
    delivery and one NAKed poll. The bench (tools/bench_catalogue.py) cannot
    run it: the host is a model on the wire, and the analyser's 1 MS/s is
    below the 1.5 Mbit/s line rate."""
    clk = clk_hz
    msg = bytes([0x4B, 0x65, 0x79, 0xFF, 0xFF, 0x00, 0x2C, 0x01])
    rounds = 1 + 1 + 2                       # the delivery, the NAK, two spare
    host = Host(clk, 1, drop=None, max_rounds=rounds)

    def check(rig):
        probs, _ = timing_problems(rig.edges(DP), rig.edges(DM), rig.clk_hz)
        assert not probs, probs[:8]
        if not pj.sigrok_ready():
            return
        with tempfile.TemporaryDirectory() as d:
            anns = pj.decode(rig.vcd(os.path.join(d, "rtl.vcd"), PINS), STACK)
        bad = transcript_problems(anns, [msg], drop=None)
        assert not bad, bad

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=[len(msg)] + list(msg), models=[Bus(host)],
                cycles=int(round((T_START + rounds * ROUND) * clk / BIT_HZ)), pins=dict(PINS), check=check)


@pj.need_sigrok()
def test_usb_packet_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(fw_file(), case["clk_hz"], case["symbols"], host_gap=0, pullups=PULLUPS)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
