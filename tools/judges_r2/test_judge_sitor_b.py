"""Judge of R2-12, sitor_b: SITOR-B, the FEC broadcast mode ("mode B") of
Recommendation ITU-R M.625-4, collective B-mode, the mode NAVTEX uses
(docs/ROUND2.md; facts.md of this protocol, KR12.n).

The firmware is a half-duplex station with both roles of the mode: the sending
station (CBSS) on uo5 and the receiving station (CBRS) on ui3, with a pin
(uo6) that shows the CBRS condition. The host gives and gets ITA2 codes; all
of the 7-unit code, the time diversity, the phasing, the breaks, the
combining of the two copies and the return to stand-by are the firmware's.

Nothing here decodes with sigrok (it has no decoder for this). There are two
independent readings of the source in this file:
- tx_transmissions() / check_tx(): slices the recorded edges of uo5 and checks
  every rule of the sending station, without knowing what was sent;
- paper_receiver(): what a receiving station prints from a list of received
  signals; Station (a model that works on the pins, cycle by cycle) does the
  same from the wire, and the self-checks require both to agree.

Clocks. 100 Bd is 600,000 cycles a bit at 60 MHz and the shortest legal
transmission is over 4 s, so whole messages run with CLK_HZ = 40, 30 and
20 kHz, with the wire timing real. At 60 and 50 MHz the first bits of a
transmission and the phasing of the receiver are checked (test_*_timing_real).
"""

import collections
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "round2/sitor_b.s"
TX, PHASED, RX = 21, 22, 11            # uo5, uo6, ui3
BAUD = 100                             # KR12.1
SLOW = (40_000, 30_000, 20_000)
RTL_CLK_HZ = 20_000
END = 0xFF                             # host: end of the message
ERR = 0x80                             # to the host: the error character

# ------------------------------------------------------------ the code tables
# M.625-4 Table 1, combinations 1 to 32: ITA2 (A start, Z stop polarity) and
# the transmitted 7-unit signal, bit 1 first; B = 0, Y = 1.
TABLE1 = """
A ZZAAA BBBYYYB   B ZAAZZ YBYYBBB   C AZZZA BYBBBYY   D ZAAZA BBYYBYB
E ZAAAA YBBYBYB   F ZAZZA BBYBBYY   G AZAZZ BYBYBBY   H AAZAZ BYYBYBB
I AZZAA BYBBYYB   J ZZAZA BBBYBYY   K ZZZZA YBBBBYY   L AZAAZ BYBYYBB
M AAZZZ BYYBBBY   N AAZZA BYYBBYB   O AAAZZ BYYYBBB   P AZZAZ BYBBYBY
Q ZZZAZ YBBBYBY   R AZAZA BYBYBYB   S ZAZAA BBYBYYB   T AAAAZ YYBYBBB
U ZZZAA YBBBYYB   V AZZZZ YYBBBBY   W ZZAAZ BBBYYBY   X ZAZZZ YBYBBBY
Y ZAZAZ BBYBYBY   Z ZAAAZ BBYYYBB   CR AAAZA YYYBBBB  LF AZAAA YYBBYBB
LTRS ZZZZZ YBYBBYB  FIGS ZZAZZ YBBYBBY  SP AAZAA YYBBBYB  NUL AAAAA YBYBYBB
""".split()
# Table 2, the signals of mode B
BETA, ALPHA, PS2 = "BBYYBBY", "BBBBYYY", "YBBYYBB"
PS1 = ALPHA                            # "Phasing signal 1, Idle signal alpha"


def ita2(pattern):
    """The host's byte for an ITA2 pattern: bit k-1 is bit position k, Z = 1."""
    return sum(1 << i for i, c in enumerate(pattern) if c == "Z")


NAME = {n: ita2(p) for n, p in zip(TABLE1[0::3], TABLE1[1::3])}
ENC = {ita2(p): s for p, s in zip(TABLE1[1::3], TABLE1[2::3])}
DEC = {s: c for c, s in ENC.items()}
CR, LF = NAME["CR"], NAME["LF"]
BREAK = "2"                            # token: a break signal (phasing signal 2)


def text(s):
    """ITA2 codes of a string of letters and spaces."""
    return [NAME["SP" if c == " " else c] for c in s]


def bits_of(sig):
    return [1 if c == "Y" else 0 for c in sig]


def valid(sig):
    """The constant ratio check: 4 B and 3 Y."""
    return sig.count("Y") == 3


def code(tok):
    return {BREAK: PS2, "a": ALPHA}.get(tok) or ENC[tok]


def slots_of(tokens, pairs=16, alphas=15):
    """The signals of a whole transmission in time order, by the source: DX in
    the even places, and each signal again five places later (RX), where a
    phasing signal 2 is repeated as phasing signal 1. `tokens` is the traffic
    with its leading CR LF; `alphas` counts DX positions."""
    dx = [PS2] * pairs + [code(t) for t in tokens] + [ALPHA] * alphas
    out = []
    for i, s in enumerate(dx):
        out.append(s)
        old = dx[i - 2] if i >= 2 else PS2
        out.append(PS1 if old == PS2 else old)
    return out


def due_breaks(tokens, every=96):
    """A long traffic with four break signals after every `every` others."""
    out = []
    n = 0
    for t in tokens:
        if n == every:
            out += [BREAK] * 4
            n = 0
        out.append(t)
        n += 1
    return out


# ------------------------------------------------------- the sender's decoder

Trans = collections.namedtuple("Trans", "start end signals")     # cycles, cycles, ["YBB...", ...]


def tx_transmissions(edges, clk_hz, t_end):
    """Cut the edges of the transmit line into transmissions. The line is 0 in
    stand-by; the first signal starts with a Y, so a transmission starts with
    a rise. From there the level in the middle of each 10 ms is one bit, seven
    bits are one signal, and the transmission ends at seven B in one signal
    place. Raises AssertionError on an edge off the 100 Bd grid."""
    b = clk_hz / BAUD
    e = [x for x in edges if x[0] > 0]
    assert edges and edges[0][1] == 0, "TX is not 0 when the recording starts"
    out = []
    i = 0
    while i < len(e):
        c0, v = e[i]
        assert v == 1, "TX falls at %d outside a transmission" % c0
        lv, j, n, sigs = 0, i, 0, []
        while True:
            sig = ""
            for _ in range(7):
                mid = c0 + (n + 0.5) * b
                assert mid < t_end, "the recording ends inside a transmission (from cycle %d)" % c0
                while j < len(e) and e[j][0] <= mid:
                    lv = e[j][1]
                    j += 1
                sig += "Y" if lv else "B"
                n += 1
            if sig == "BBBBBBB":
                break
            sigs.append(sig)
        end = c0 + len(sigs) * 7 * b
        for c, _ in e[i:j]:
            off = c - c0
            err = off - round(off / b) * b
            tol = 8 + 30e-6 * off                      # KR12.2 and the sheet's 8 cycles
            assert abs(err) <= tol, ("TX edge %d cycles after the first one is %.1f cycles off "
                                     "the 100 Bd grid (allowed %.1f)" % (off, err, tol))
        out.append(Trans(c0, end, sigs))
        i = j
    return out


Parsed = collections.namedtuple("Parsed", "pairs tokens alphas dx_start")


def parse_transmission(t, clk_hz):
    """Check one transmission against 4.2, 4.4.2, 4.6.1, 4.6.2 and 4.6.7.1
    and return (phasing pairs, traffic tokens without the leading CR LF,
    signals from the first DX alpha to the end, start cycle of each token)."""
    s = t.signals
    for i, x in enumerate(s):
        assert valid(x), "signal %d of the transmission is %s: not 4 B and 3 Y" % (i, x)
    dx = s[0::2]
    for i in range(1, len(s), 2):
        d = dx[(i - 5) // 2] if i >= 5 else PS2
        want = PS1 if d == PS2 else d
        assert s[i] == want, ("signal %d (RX) is %s; the DX signal five places before it wants %s"
                              % (i, s[i], want))
    pairs = 0
    while pairs < len(dx) and dx[pairs] == PS2:
        pairs += 1
    assert 16 <= pairs <= 18, "%d phasing pairs before the traffic, 16 to 18 wanted" % pairs
    body = dx[pairs:]
    assert body[:2] == [ENC[CR], ENC[LF]], "the first two traffic signals are %s, not CR LF" % body[:2]
    assert ALPHA in body, "no idle signal alpha in the DX position: no end of transmission"
    a = body.index(ALPHA)
    assert all(x == ALPHA for x in body[a:]), "a DX signal other than alpha after the first alpha"
    alphas = len(s) - 2 * (pairs + a)
    assert 29 <= alphas <= 35, ("%d signals from the first DX alpha to the end, 29 (2 s) to 35 wanted"
                                % alphas)
    toks = []
    for x in body[2:a]:
        assert x == PS2 or x in DEC, "DX signal %s during the traffic" % x
        toks.append(BREAK if x == PS2 else DEC[x])
    at = [t.start + (pairs + 2 + k) * 14 * clk_hz / BAUD for k in range(len(toks))]
    return Parsed(pairs, toks, alphas, at)


def check_tx(edges, clk_hz, t_end, messages, pushed=None):
    """`messages`: for each message the list of its parts (ITA2 codes); the
    host kept the bytes of each further part back until the inbox had run
    empty. `pushed`: for each message the cycle at which the first byte of
    each part was given (None: queued behind the message before it)."""
    ms = clk_hz / 1000.0
    got = tx_transmissions(edges, clk_hz, t_end)
    assert len(got) == len(messages), "%d transmissions on TX for %d messages" % (len(got), len(messages))
    for n, (t, parts) in enumerate(zip(got, messages)):
        p = parse_transmission(t, clk_hz)
        sent = [c for part in parts for c in part]
        read = [c for c in p.tokens if c != BREAK]
        assert read == sent, "message %d: sent %s, TX carries %s" % (n, bytes(sent).hex(), bytes(read).hex())
        when = (pushed or [[0]] * len(messages))[n]
        if when[0] is not None:
            late = (t.start - when[0]) / ms
            assert 0 <= late <= 100, "message %d starts %.1f ms after its first byte" % (n, late)
        if n:
            gap = (t.start - got[n - 1].end) / ms
            assert gap >= 140 - 1, "only %.1f ms of stand-by before message %d" % (gap, n)
            if when[0] is None:
                assert gap <= 1000, "%.1f ms of stand-by before a waiting message" % gap
        # breaks: where the host paused, and four signals at least every 96
        starts = {}                    # characters before the pause: cycle of the next byte
        k = 0
        for part, w in zip(parts[:-1], when[1:]):
            k += len(part)
            starts[k] = w
        done = 0                       # traffic characters before this token
        since = 2                      # other DX signals since the last run of four
        i = 0
        while i <= len(p.tokens):
            if i == len(p.tokens):
                assert since <= 96, "%d DX signals without four phasing pairs" % since
                break
            if p.tokens[i] != BREAK:
                done += 1
                since += 1
                assert since <= 96, "more than 96 DX signals without four phasing pairs"
                i += 1
                continue
            j = i
            while j < len(p.tokens) and p.tokens[j] == BREAK:
                j += 1
            if done in starts:
                late = (p.dx_start[j] - starts.pop(done)) / ms
                assert late <= 420, "a byte given in a break is sent %.1f ms later" % late
            else:
                assert j - i == 4, "a break of %d signals with bytes waiting (4 wanted)" % (j - i)
                assert since >= 64, "a break after only %d signals with bytes waiting" % since
            if j - i >= 4:
                since = 0
            i = j
        assert not starts, "no phasing signals in the pause after %s characters" % sorted(starts)
    return got


# --------------------------------------------------------- the receiving side

def combine(dx, rx):
    """What the pair of copies gives: a code, ERR or None (4.3, 4.6.5)."""
    vd, vr = valid(dx), valid(rx)
    if vd and vr:
        if dx == PS2 and rx == PS1:
            return None
        return DEC.get(dx) if dx == rx else ERR
    if vd or vr:
        return DEC.get(dx if vd else rx)
    return ERR


Print = collections.namedtuple("Print", "byte slot")
Heard = collections.namedtuple("Heard", "prints sync alpha2 loss_from loss_to")


def paper_receiver(slots):
    """What the source has a receiving station do with these signals, heard
    from the first one: the bytes and the RX place of each, the place of the
    fourth phasing signal, and either the place of the second consecutive DX
    alpha or the places between which the loss rule of the sheet ends the
    reception (8 of 16 successive signals, any alignment of the 16)."""
    k = next((k for k in range(len(slots) - 3)
              if [slots[k + i] for i in range(4)] in ([PS2, PS1] * 2, [PS1, PS2] * 2)), None)
    if k is None:
        return Heard([], None, None, None, None)
    even = 0 if slots[k] == PS2 else 1
    first = k + 4
    bad = [0 if valid(s) else 1 for s in slots]
    loss_from = next((j for j in range(first, len(slots)) if sum(bad[max(first, j - 15):j + 1]) >= 8), None)
    alphas = 0
    alpha2 = None
    prints, printing = [], False
    for j in range(first, len(slots)):
        if alpha2 is not None and j > alpha2 + 3:
            break
        if loss_from is not None and j >= loss_from:
            break
        if (j - k) % 2 == even:
            alphas = alphas + 1 if slots[j] == ALPHA else 0
            if alphas == 2:
                alpha2 = j
            continue
        if j < 5:
            continue                    # its DX was before the first signal heard
        c = combine(slots[j - 5], slots[j])
        if c is None:
            continue
        printing = printing or c in (CR, LF)
        if printing:
            prints.append(Print(c, j))
    if alpha2 is not None:
        return Heard(prints, k + 3, alpha2, None, None)
    if loss_from is None:
        return Heard(prints, k + 3, None, None, None)
    late = 0
    for o in range(16):
        s = first + o - 16
        while sum(bad[max(first, s):s + 16]) < 8:
            s += 16
            assert s < len(slots) + 16, "the plan's loss is too short"
        late = max(late, s + 15)
    return Heard(prints, k + 3, None, loss_from, late)


class Plan:
    """One transmission for the firmware's receiver: junk bits, then the
    signals (or whatever is left of them), on ui3."""

    def __init__(self, slots, lead=(), cut=0.0, ppm=0.0):
        self.slots = list(slots)
        self.lead = list(lead)          # bits before the first whole signal
        self.cut = cut                  # part of a bit lost where the lead ends
        self.ppm = ppm
        self.heard = paper_receiver(self.slots)
        h = self.heard
        if h.sync is not None and h.loss_from is None:
            assert h.alpha2 is not None, "the plan does not end"
            assert len(self.slots) >= h.alpha2 + 9, "the plan's alphas end too early"

    def place(self, t0, clk_hz):
        """Put it on the time line from cycle t0; returns its last cycle."""
        self.clk_hz, self.t0 = clk_hz, t0
        self.bit = clk_hz / BAUD * (1 + self.ppm * 1e-6)
        self.sig0 = t0 + (len(self.lead) - (self.cut if self.lead else 0)) * self.bit
        pts = [(t0 + i * self.bit, v) for i, v in enumerate(self.lead)]
        for n, s in enumerate(self.slots):
            pts += [(self.sig0 + (7 * n + i) * self.bit, v) for i, v in enumerate(bits_of(s))]
        pts.append((self.end_of(len(self.slots) - 1), 0))
        self.edges = []
        lv = 0
        for c, v in pts:
            if v != lv:
                self.edges.append((int(round(c)), v))
                lv = v
        return int(pts[-1][0]) + 1

    def end_of(self, slot):
        return self.sig0 + 7 * (slot + 1) * self.bit

    def windows(self):
        """((earliest, latest) rise, (earliest, latest) fall) of PHASED, or
        None if the receiver must stay in stand-by."""
        h, ms = self.heard, self.clk_hz / 1000.0
        if h.sync is None:
            return None
        e = self.end_of(h.sync)
        rise = (e - self.bit - 4, e + (210 if self.lead else 70) * ms)
        if h.alpha2 is not None:
            e = self.end_of(h.alpha2)
            return rise, (e + 210 * ms - 4, e + 560 * ms)
        return rise, (self.end_of(h.loss_from) - self.bit - 4, self.end_of(h.loss_to) + 70 * ms)


def player(plans):
    """A model that plays placed plans on ui3."""
    ev = collections.deque(sorted(e for p in plans for e in p.edges))

    def model(rig):
        while ev and rig.cycle >= ev[0][0]:
            rig.set_ext(RX, ev.popleft()[1])
    return model


def check_phased(edges, plans):
    """uo6 is 1 from the phasing to the return to stand-by, and only then."""
    assert edges and edges[0][1] == 0, "uo6 is not 0 when the recording starts"
    e = [x for x in edges if x[0] > 0]
    want = [w for w in (p.windows() for p in plans) if w]
    assert len(e) == 2 * len(want), ("uo6 (phased) changes %d times for %d receptions: %s"
                                     % (len(e), len(want), e[:8]))
    for n, (rise, fall) in enumerate(want):
        for (c, v), (lo, hi), what in ((e[2 * n], rise, "rises"), (e[2 * n + 1], fall, "falls")):
            assert v == (what == "rises"), "uo6 edges out of order"
            assert lo <= c <= hi, ("reception %d: uo6 %s at cycle %d, allowed %d to %d"
                                   % (n, what, c, lo, hi))


def received(out):
    assert not (out[0] and out[1]), "bytes in both outboxes"
    return 0 if out[0] else 1


def check_rx(out, out_at, phased_edges, plans):
    """The bytes given to the host, each no later than 70 ms after the end of
    its second copy, and uo6."""
    check_phased(phased_edges, plans)
    t = received(out)
    got = list(zip(out[t], out_at[t]))
    for n, p in enumerate(plans):
        ms = p.clk_hz / 1000.0
        stop = plans[n + 1].t0 if n + 1 < len(plans) else float("inf")
        mine = [x for x in got if p.t0 <= x[1] < stop]
        want = p.heard.prints
        if p.heard.loss_from is not None:
            clean = [w for w in want if w.byte != ERR]
            assert want[:len(clean)] == clean, "judge: a loss plan has other errors"
            tail = [b for b, _ in mine[len(clean):]]
            if clean:
                assert 1 <= len(tail) <= 11 and set(tail) == {ERR}, (
                    "reception %d: after the signal was lost the host got %s, error characters wanted"
                    % (n, bytes(tail).hex()))
            else:
                assert not tail, "reception %d: %s printed without a CR or LF" % (n, bytes(tail).hex())
            mine, want = mine[:len(clean)], clean
        a, b = bytes(x[0] for x in mine), bytes(w.byte for w in want)
        assert a == b, "reception %d: sent %s, the host got %s" % (n, b.hex(), a.hex())
        for (v, c), w in zip(mine, want):
            late = (c - p.end_of(w.slot)) / ms
            assert late <= 70, "byte %02x reaches the host %.1f ms after its second copy" % (v, late)
    early = [x for x in got if x[1] < plans[0].t0]
    assert not early, "bytes before the first reception: %s" % early


# ----------------------------------------------------------------- the plans

def mutilate(sig, rng):
    i = rng.randrange(7)
    return sig[:i] + ("B" if sig[i] == "Y" else "Y") + sig[i + 1:]


def transpose(sig, rng):
    """Another traffic signal, two bits away: passes the ratio check."""
    near = [s for s in DEC if s != sig and sum(a != b for a, b in zip(s, sig)) == 2]
    return rng.choice(sorted(near))


def damage(slots, dx_index, kind, rng):
    """Damage the copies of the DX signal number dx_index."""
    d, r = 2 * dx_index, 2 * dx_index + 5
    if kind in ("dx", "both"):
        slots[d] = mutilate(slots[d], rng)
    if kind in ("rx", "both"):
        slots[r] = mutilate(slots[r], rng)
    if kind == "swapdx":
        slots[d] = transpose(slots[d], rng)
    if kind == "swaprx":
        slots[r] = transpose(slots[r], rng)


def rand_text(rng, n):
    return [rng.randrange(32) for _ in range(n)]


def quiet(plan):
    """No reception in this plan is near the loss limit."""
    h = plan.heard
    bad = [0 if valid(s) else 1 for s in plan.slots[h.sync + 1:h.alpha2 + 9]]
    assert max(sum(bad[i:i + 16]) for i in range(len(bad))) <= 7
    return plan


def figure10_plan():
    """Figure 10: MESSAGE, a break of three, MESSAGE; the receiver loses four
    DX and three RX signals in a row and prints one error symbol."""
    toks = [CR, LF] + text("MESSAGE") + [BREAK] * 3 + text("MESSAGE")
    s = slots_of(toks)
    rng = random.Random(10)
    m = 16 + 2 + 7 + 3                  # DX number of the second M
    for i in range(4):
        s[2 * (m + i)] = mutilate(s[2 * (m + i)], rng)
    for i in (1, 3, 5):
        s[2 * m + i] = mutilate(s[2 * m + i], rng)
    return quiet(Plan(s, ppm=30))


def plans_short():
    rng = random.Random(1201)
    return [quiet(Plan(slots_of([CR, LF] + text("E"), pairs=16), ppm=60)),
            quiet(Plan(slots_of([CR, LF] + list(range(32)), pairs=17), ppm=-60)),
            figure10_plan(),
            quiet(Plan(slots_of([LF] + rand_text(rng, 7), pairs=16, alphas=17)))]


def plans_long():
    rng = random.Random(1202)
    toks = due_breaks([CR, LF] + rand_text(rng, 230))
    return [quiet(Plan(slots_of(toks, pairs=16), ppm=60))]


def plans_join():
    """Late joins: into the traffic (the four pairs of a break phase the
    receiver, and it prints from the next CR or LF), and after other bits at
    another bit phase."""
    letters = text("THE QUICK BROWN FOX")
    s = slots_of([CR, LF] + letters + [BREAK] * 4 + text("WARNING") + [LF] + text("GALE NORTH"))
    cut = s[2 * (16 + 2 + 5) + 1:]
    lead = bits_of(s[2 * (16 + 2 + 5)])[3:]
    a = quiet(Plan(cut, lead=lead, ppm=-60))
    rng = random.Random(1210)
    junk = [1] + [rng.randrange(2) for _ in range(44)]
    b = quiet(Plan(slots_of([CR, LF] + text("STORM"), pairs=16), lead=junk, cut=0.4, ppm=20))
    return [a, b]


def plans_damaged():
    rng = random.Random(1203)
    toks = [CR, LF] + rand_text(rng, 40) + [BREAK] * 6 + rand_text(rng, 6)
    s = slots_of(toks)
    kinds = ["dx", "rx", "both", "swapdx", "swaprx"]
    for n, i in enumerate(range(19, 16 + 42, 3)):
        damage(s, i, kinds[n % 5], rng)
    m = 16 + 42
    damage(s, m + 1, "dx", rng)
    damage(s, m + 2, "rx", rng)
    damage(s, m + 4, "both", rng)
    out = [quiet(Plan(s, ppm=-30))]
    # CR lost in both copies: the printing starts with LF
    s = slots_of([CR, LF] + text("NAVAREA"))
    damage(s, 16, "both", rng)
    out.append(quiet(Plan(s)))
    # the second DX alpha lost: the two consecutive ones are the third and fourth
    toks = [CR, LF] + text("END")
    s = slots_of(toks)
    damage(s, 16 + len(toks) + 1, "dx", rng)
    out.append(quiet(Plan(s)))
    return out


def plans_lost():
    """The signal goes away in the traffic; a selective call for another
    station (all signals inverted, 4.5.2: every one mutilated here); then an
    ordinary message, which must be received."""
    s = slots_of([CR, LF] + text("SIGNAL LOST"))
    lost = Plan(s[:2 * (16 + 9)] + ["BBBBBBB"] * 36)
    call = [NAME[c] for c in "ZFST"]
    dx = [PS2] * 16
    inv = str.maketrans("BY", "YB")
    sel = ([ENC[c].translate(inv) for c in call] + [BETA.translate(inv)]) * 6
    sel += [ENC[c].translate(inv) for c in [CR, LF] + text("MESSAGE")] + [ALPHA.translate(inv)] * 15
    dx += sel
    s = []
    for i, d in enumerate(dx):
        s += [d, PS1 if i < 2 or dx[i - 2] == PS2 else dx[i - 2]]
    return [lost, Plan(s), quiet(Plan(slots_of([CR, LF] + text("OK"))))]


def place_all(plans, clk_hz, start_ms=37.3, gap_ms=1234.5):
    t = start_ms * clk_hz / 1000.0
    for p in plans:
        t = p.place(t, clk_hz) + gap_ms * clk_hz / 1000.0
    return int(t)


# ------------------------------------------------------------------ the runs

def fw_rig(clk_hz, path=None, host_gap=pj.HOST_GAP):
    return pj.Rig(path or pj.fw_path(FW), clk_hz, max_words=512, host_gap=host_gap)


def do_rx(rig, plans):
    """Play the plans to the station and check everything."""
    t = place_all(plans, rig.clk_hz)
    rig.add(player(plans))
    rig.run(cycles=t)
    check_rx(rig.out, rig.out_at, rig.edges(PHASED), plans)
    assert len(rig.edges(TX)) == 1, "TX moves while the station only receives"


def tx_messages(group):
    rng = random.Random(1204)
    if group == "short":
        return [[text("E")], [list(range(32))], [rand_text(rng, 5)]]
    return [[rand_text(rng, 230)]]


def do_tx(rig, messages, pause=None):
    """Give the messages to thread 0 and run until the line has been in
    stand-by for 1.2 s. pause: the first message is in two parts, the second
    one given 1 s after the first part must have been sent."""
    ms = rig.clk_hz / 1000.0
    pushed = [[0]] + [[None] for _ in messages[1:]]
    state = dict(last=0, low=True, n=0)
    if pause:
        assert len(messages) == 1
        first, second = messages[0]
        at = int((100 + 140 * (18 + 2 + len(first)) + 1000) * ms)
        rig.send(first)
        pushed[0].append(at)

        def later(r):
            if r.cycle >= at and state["n"] == 0:
                state["n"] = 1
                r.send(second + [END])
        rig.add(later)
    else:
        for (part,) in messages:
            rig.send(part + [END])
    total = sum(sum(len(p) for p in m) for m in messages)
    limit = (total * 1.05 + 60 * len(messages)) * 140 * ms + (3000 + (3000 if pause else 0)) * ms

    def ended(r):
        c, p = r.trace[-1]
        return (r.cycle - c > 1200 * ms and not (p >> TX) & 1 and not r.pending()
                and len(r.trace) > 1 and (not pause or state["n"]))
    rig.run(until=ended, limit=int(limit))
    got = check_tx(rig.edges(TX), rig.clk_hz, rig.cycle, messages, pushed)
    assert len(rig.edges(PHASED)) == 1, "uo6 moves without a signal on ui3"
    assert not rig.out[0] and not rig.out[1], "bytes to the host while only sending"
    return got


def do_exchange(rig):
    """Both ways in one run: receive, answer, receive."""
    ms = rig.clk_hz / 1000.0
    a = quiet(Plan(slots_of([CR, LF] + text("QRU")), ppm=45))
    b = quiet(Plan(slots_of([CR, LF] + text("ROGER OUT")), ppm=-45))
    reply = text("QRU K")
    t1 = a.place(20 * ms, rig.clk_hz) + 100 * ms
    t2 = t1 + (100 + 140 * (18 + 2 + len(reply)) + 35 * 70 + 200) * ms
    end = b.place(t2, rig.clk_hz) + 700 * ms
    rig.add(player([a, b]))
    st = []

    def host(r):
        if not st and r.cycle >= t1:
            st.append(r.cycle)
            r.send(reply + [END])
    rig.add(host)
    rig.run(cycles=int(end))
    check_rx(rig.out, rig.out_at, rig.edges(PHASED), [a, b])
    check_tx(rig.edges(TX), rig.clk_hz, rig.cycle, [[reply]], [[st[0]]])


def do_tx_real(rig):
    """At the chip's clock: the start of a transmission, up to the first Y of
    the second signal (11 bits)."""
    rig.send(text("E") + [END])
    b = rig.clk_hz // BAUD
    seen = [0, 0]

    def enough(r):
        if len(r.trace) != seen[0]:
            seen[0], seen[1] = len(r.trace), len(r.edges(TX))
        return seen[1] >= 6
    ok = rig.run(until=enough, limit=22 * b)
    e = rig.edges(TX)
    assert ok, "TX has %d changes in the first 220 ms, 5 wanted (phasing signals 2 and 1)" % (len(e) - 1)
    check_tx_real(e, rig.clk_hz)


def check_tx_real(e, clk_hz):
    b = clk_hz // BAUD
    c0 = e[1][0]
    assert e[0][1] == 0 and c0 <= 10 * b, "the transmission starts at cycle %d" % c0
    for (c, v), (k, want) in zip(e[1:6], ((0, 1), (1, 0), (3, 1), (5, 0), (11, 1))):
        tol = 8 + 30e-6 * k * b
        assert v == want and abs(c - c0 - k * b) <= tol, (
            "TX edge to %d at %d cycles, %d +-%.0f wanted" % (v, c - c0, k * b, tol))


def do_rx_real(rig):
    """At the chip's clock: the receiver phases on the first four signals."""
    p = Plan(slots_of([CR, LF] + text("E")), ppm=60)
    p.place(0.0013 * rig.clk_hz, rig.clk_hz)
    rig.add(player([p]))
    (lo, hi), _ = p.windows()
    n = [1]

    def rose(r):
        if len(r.trace) == n[0]:
            return False
        n[0] = len(r.trace)
        return bool((r.trace[-1][1] >> PHASED) & 1)
    ok = rig.run(until=rose, limit=int(hi) + 1)
    assert ok, "uo6 (phased) is still 0 one signal after the fourth phasing signal"
    assert lo <= rig.cycle <= hi, "uo6 rises at %d, allowed %d to %d" % (rig.cycle, lo, hi)


# ----------------------------------------------------------- firmware's tests

@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sitor_b_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz, max_words=512)
    assert words <= 512
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report
    for w in ("LATE", "UNBOUNDED", "LIMIT"):
        assert not any(w in line for line in report.splitlines()), report


@pytest.mark.parametrize("clk_hz", SLOW)
@pytest.mark.parametrize("group", ["short", "long"])
def test_sitor_b_decodes_sent(clk_hz, group):
    do_tx(fw_rig(clk_hz), tx_messages(group))


@pytest.mark.parametrize("clk_hz", SLOW)
def test_sitor_b_decodes_sent_with_break(clk_hz):
    do_tx(fw_rig(clk_hz), [[text("MESSAGE"), text("MESSAGE")]], pause=True)


@pytest.mark.parametrize("clk_hz", SLOW)
@pytest.mark.parametrize("plans", [plans_short, plans_long, plans_join])
def test_sitor_b_decodes_received(clk_hz, plans):
    do_rx(fw_rig(clk_hz), plans())


@pytest.mark.parametrize("clk_hz", SLOW)
def test_sitor_b_decodes_exchange(clk_hz):
    do_exchange(fw_rig(clk_hz))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sitor_b_timing_real_sent(clk_hz):
    do_tx_real(fw_rig(clk_hz))


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sitor_b_timing_real_received(clk_hz):
    do_rx_real(fw_rig(clk_hz))


@pytest.mark.parametrize("clk_hz", SLOW)
@pytest.mark.parametrize("plans", [plans_damaged, plans_lost])
def test_sitor_b_errors(clk_hz, plans):
    do_rx(fw_rig(clk_hz), plans())


def do_broken(rig):
    """One bit inverted in the recording: the signal fails the ratio check.
    The same bit inverted in both copies: a receiving station prints an error."""
    msg = text("BROKEN")
    got = do_tx(rig, [[msg]])[0]
    clk, b = rig.clk_hz, rig.clk_hz / BAUD
    e = rig.edges(TX)
    k = 2 * (parse_transmission(got, clk).pairs + 2 + 3)          # the DX place of the K
    one = pj.invert(e, int(got.start + (7 * k + 2) * b), int(got.start + (7 * k + 3) * b))
    with pytest.raises(AssertionError):
        check_tx(one, clk, rig.cycle, [[msg]])
    sigs = tx_transmissions(one, clk, rig.cycle)[0].signals
    assert bytes(p.byte for p in paper_receiver(sigs).prints) == bytes([CR, LF] + msg)
    k += 5
    two = pj.invert(one, int(got.start + (7 * k + 2) * b), int(got.start + (7 * k + 3) * b))
    sigs = tx_transmissions(two, clk, rig.cycle)[0].signals
    want = bytes([CR, LF] + msg)
    assert bytes(p.byte for p in paper_receiver(got.signals).prints) == want
    assert bytes(p.byte for p in paper_receiver(sigs).prints) == want[:5] + bytes([ERR]) + want[6:]


def test_sitor_b_broken():
    do_broken(fw_rig(SLOW[0]))


# ------------------------------------------------------------ the RTL's case

def rtl_case(clk_hz=RTL_CLK_HZ):
    """One message each way in one run: the two characters in the inbox are
    sent; 120 ms after the line has gone back to stand-by the judge sends a
    message that the receiver joins three pairs before the traffic."""
    path = pj.fw_path(FW)
    image, _, words = pj.assemble(path, clk_hz, max_words=512)
    used = max([i + 1 for i, w in enumerate(image) if w] or [0])
    msg, reply = text("QK"), text("GOT")
    b = clk_hz / BAUD
    plan = quiet(Plan(slots_of([CR, LF] + reply, pairs=3, alphas=6), ppm=60))
    st = dict(last=0, level=0, seen=False, play=None)

    def model(rig):
        if st["play"]:
            st["play"](rig)
            return
        v = rig.level(TX)
        if v != st["level"]:
            st["level"], st["last"], st["seen"] = v, rig.cycle, True
        elif st["seen"] and not v and rig.cycle - st["last"] > 12 * b:
            plan.place(rig.cycle + 0.3 * b, clk_hz)
            st["play"] = player([plan])

    def check(rig):
        check_tx(rig.edges(TX), clk_hz, st["last"] + 12 * b if st["seen"] else rig.cycle, [[msg]])
        assert st["play"], "TX never went back to stand-by, so nothing was sent to ui3"
        check_phased(rig.edges(PHASED), [plan])
        got = rig.out[received(rig.out)]
        want = bytes(p.byte for p in plan.heard.prints)
        assert bytes(got) == want == bytes([CR, LF] + reply), (
            "sent %s to ui3, the host read %s" % (want.hex(), bytes(got).hex()))

    sent = 10 + 7 * (2 * (18 + 2 + len(msg)) + 35) + 12
    return dict(fw=FW, clk_hz=clk_hz, symbols={}, inbox=msg + [END], models=[model],
                cycles=int((sent + 7 * len(plan.slots) + 5) * b) + 3000,
                pins={"tx": TX, "phased": PHASED, "rx": RX}, check=check, drain=True,
                max_words=512 if max(words, used) > 256 else 256)


def do_rtl_case(case, rig):
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)


def test_sitor_b_rtl_case():
    case = rtl_case()
    assert case["cycles"] < 170_000
    do_rtl_case(case, pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0,
                             max_words=case["max_words"]))


# ----------------------------------------------- a station written in Python

class Station:
    """A half-duplex SITOR-B station behind the interface of the golden model
    that proto_judge.Rig uses, so the self-checks go through the same runs and
    checks as the firmware. It works on the pins: nothing is shared with the
    plans. Its options put it at the limits of TASK.md, or past them."""

    def __init__(self, clk_hz, pairs=16, alphas=30, start_ms=5, gap_ms=300, every=96, ppm=0.0, jitter=0,
                 no_rx_copy=False, swap=False, standby_ms=280, rise_ms=0, out_ms=0, sliding=True,
                 no_combine=False, no_crlf_gate=False):
        self.__dict__.update({k: v for k, v in locals().items() if k != "self"})
        self.cycle = 0
        self.ext_ui, self.ext_uio, self.uio_oe = 0, 0xFF, 0
        self.b = clk_hz / BAUD
        self.ms = clk_hz / 1000.0
        self.inbox, self.outbox = collections.deque(), collections.deque()
        self.tx = self.ph = 0
        self.sending = None
        self.ready = None               # the cycle from which a message may start
        # receiver
        self.lv = [0, 0, 0]
        self.sample = self.b / 2
        self.bits = ""
        self.phase = None
        self.later = []                 # (cycle, what)

    # what proto_judge.Rig calls
    def pad(self):
        return self.ext_uio | (self.ext_ui << 8) | (self.tx << TX) | (self.ph << PHASED)

    def host_inbox_push(self, tid, v):
        if tid or len(self.inbox) >= 16:
            return False
        self.inbox.append(v)
        return True

    def host_outbox_pop(self, tid):
        return self.outbox.popleft() if tid == 0 and self.outbox else None

    def step(self):
        c = self.cycle
        self.transmit(c)
        self.receive(c)
        while self.later and min(x[0] for x in self.later) <= c:
            i = min(range(len(self.later)), key=lambda k: self.later[k][0])
            _, what = self.later.pop(i)
            if what in ("up", "down"):
                self.ph = int(what == "up")
            else:
                self.outbox.append(what)
        self.cycle += 1

    # ---- sending
    def signals(self):
        """Every signal in time order; reads the inbox at each DX place."""
        hist = [PS2, PS2]
        plan = [PS2] * self.pairs + [ENC[CR], ENC[LF]]
        since, brk, end = -self.pairs, 0, None
        n = 0
        while True:
            if plan:
                d = plan.pop(0)
            elif end is not None:
                d = ALPHA
            elif brk:
                d, brk = PS2, brk - 1
            elif self.inbox and self.inbox[0] == END:
                self.inbox.popleft()
                end, d = 0, ALPHA
            elif since == self.every:
                d, brk, since = PS2, 3, -4
            elif self.inbox:
                d = ENC[self.inbox.popleft()]
            else:
                d = PS2
            since += 1
            yield d
            if end is not None:
                end += 1
                if end == self.alphas:
                    return
            r = hist.pop(0)
            hist.append(d)
            r = PS1 if r == PS2 or self.no_rx_copy else r
            yield r
            if end is not None:
                end += 1
                if end == self.alphas:
                    return
            n += 1

    def transmit(self, c):
        if self.sending is None:
            if not self.inbox:
                return
            if self.ready is None or c > self.ready:
                self.ready = max(self.ready or 0, c + self.start_ms * self.ms)
            if c < int(self.ready):
                return
            self.sending = self.signals()
            self.t0, self.n, self.cur = c, 0, ""
        due = self.t0 + self.n * self.b * (1 + self.ppm * 1e-6)
        if self.n % 2:
            due += self.jitter
        if c < int(round(due)):
            return
        if self.n % 7 == 0:
            self.cur = next(self.sending, None)
            if self.cur is None:
                self.tx, self.sending = 0, None
                self.ready = c + self.gap_ms * self.ms
                return
        i = self.n % 7
        self.tx = int(self.cur[6 - i if self.swap else i] == "Y")
        self.n += 1

    # ---- receiving
    def receive(self, c):
        lv = self.lv
        lv[0], lv[1], lv[2] = (self.ext_ui >> (RX - 8)) & 1, lv[0], lv[1]
        if lv[1] != lv[2]:
            self.sample = c + self.b / 2
        elif c >= self.sample:
            self.sample += self.b
            self.bits = (self.bits + "BY"[lv[1]])[-28:]
            if self.phase is None:
                if self.bits in ((PS2 + PS1) * 2, (PS1 + PS2) * 2):
                    self.phase = 0
                    self.dx_next = self.bits.startswith(PS2)      # the fifth is DX again
                    self.dx = [PS2, PS2, PS2]
                    self.alpha = self.count = 0
                    self.bad = []
                    self.printing = False
                    self.left = None
                    self.later.append((c + self.rise_ms * self.ms, "up"))
            else:
                self.phase += 1
                if self.phase == 7:
                    self.phase = 0
                    self.signal(self.bits[-7:], c)

    def signal(self, s, c):
        self.bad.append(not valid(s))
        self.count += 1
        if self.left is None:
            if self.sliding:
                lost = sum(self.bad[-16:]) >= 8
            else:
                lost = self.count % 16 == 0 and sum(self.bad[-16:]) >= 8
            if lost:
                self.later.append((c, "down"))
                self.phase = None
                self.bits = ""
                return
        if self.dx_next:
            self.dx = self.dx[1:] + [s]
            self.alpha = self.alpha + 1 if s == ALPHA else 0
            if self.alpha == 2 and self.left is None:
                self.left = 4
                self.later.append((c + self.standby_ms * self.ms, "down"))
        else:
            v = combine(s if self.no_combine else self.dx[0], s)
            if v in (CR, LF):
                self.printing = True
            if v is not None and (self.printing or self.no_crlf_gate):
                self.later.append((c + self.out_ms * self.ms, v))
        self.dx_next = not self.dx_next
        if self.left is not None:
            self.left -= 1
            if self.left < 0:
                self.phase = None
                self.bits = ""


class StationRig(pj.Rig):
    """proto_judge.Rig with a Station in place of the chip."""

    def __init__(self, clk_hz, host_gap=pj.HOST_GAP, **options):
        self.clk_hz = int(clk_hz)
        self.m = Station(self.clk_hz, **options)
        self.host_gap = host_gap
        self.models = []
        self.feed = {0: collections.deque(), 1: collections.deque()}
        self._next_push = {0: 0, 1: 0}
        self.out = {0: [], 1: []}
        self.out_at = {0: [], 1: []}
        self.trace = [(0, self.m.pad())]


# ----------------------------------------------------------------- selfchecks

def test_sitor_b_selfcheck_vectors():
    """What the source prints: Tables 1 and 2, Figure 2, Figure 10."""
    all35 = list(ENC.values()) + [ALPHA, BETA, PS2]
    assert len(ENC) == 32 and set(ENC) == set(range(32))
    assert len(set(all35)) == 35 and all(len(s) == 7 and valid(s) for s in all35)
    assert (NAME["A"], NAME["E"], NAME["CR"], NAME["LF"], NAME["SP"]) == (3, 1, 8, 2, 4)
    # Figure 2: DX M E S S A G E, the RX copies start after four other signals
    fig2 = slots_of(text("MESSAGE"), pairs=0, alphas=3)
    dx, rx = [DEC.get(s) for s in fig2[0::2]], [DEC.get(s) for s in fig2[1::2]]
    assert dx[:7] == text("MESSAGE") and rx == [None, None] + text("MESSAGE") + [None]
    assert fig2[0] == fig2[5]                                    # 5 places of 70 ms: 280 ms between
    # Figure 10, both stations
    p = figure10_plan()
    col = [("2" if s == PS2 else "1a"[i % 2 == 0] if s == ALPHA else DEC[s])
           for i, s in enumerate(slots_of([CR, LF] + text("MESSAGE") + [BREAK] * 3 + text("MESSAGE")))]
    m = text("MESSAGE")
    assert col[0::2][:16 + 2 + 7 + 3 + 7 + 2] == ["2"] * 16 + [CR, LF] + m + ["2"] * 3 + m + ["a"] * 2
    assert col[1::2][:18 + 2 + 7 + 3 + 7 + 1] == ["1"] * 18 + [CR, LF] + m + ["1"] * 3 + m + ["1"]
    assert [x.byte for x in p.heard.prints] == [CR, LF] + m + [ERR] + m[1:]
    assert sum(not valid(s) for s in p.slots) == 7
    assert (p.heard.alpha2 - 2 * (16 + 2 + 7 + 3 + 7)) == 2       # the second DX alpha


LIMITS = [
    dict(),
    dict(pairs=18, alphas=35, start_ms=95, gap_ms=990, every=64, ppm=28, standby_ms=550, rise_ms=70, out_ms=70,
         sliding=False),
    dict(pairs=17, alphas=29, gap_ms=145, ppm=-28, jitter=5, standby_ms=220, rise_ms=3)]


@pytest.mark.parametrize("options", LIMITS)
def test_sitor_b_selfcheck_model(options, clk_hz=20_000):
    """A station in Python passes every run and check, in the middle of the
    limits and at both ends."""
    do_tx(StationRig(clk_hz, **options), tx_messages("short"))
    do_tx(StationRig(clk_hz, **options), tx_messages("long"))
    do_tx(StationRig(clk_hz, **options), [[text("MESSAGE"), text("MESSAGE")]], pause=True)
    for plans in (plans_short, plans_long, plans_join, plans_damaged, plans_lost):
        do_rx(StationRig(clk_hz, **options), plans())
    do_exchange(StationRig(clk_hz, **options))
    do_broken(StationRig(clk_hz, **options))


@pytest.mark.parametrize("options,run", [
    (dict(pairs=15), "tx"), (dict(pairs=19), "tx"), (dict(alphas=28), "tx"), (dict(alphas=36), "tx"),
    (dict(start_ms=110), "tx"), (dict(gap_ms=100), "tx"), (dict(gap_ms=1100), "tx"),
    (dict(ppm=60), "long"), (dict(ppm=-60), "long"), (dict(jitter=12), "tx"), (dict(no_rx_copy=True), "tx"),
    (dict(swap=True), "tx"), (dict(every=97), "long"), (dict(every=60), "long"),
    (dict(standby_ms=205), "rx"), (dict(standby_ms=570), "rx"), (dict(rise_ms=80), "rx"),
    (dict(out_ms=80), "rx"), (dict(no_combine=True), "damaged"), (dict(no_crlf_gate=True), "join")])
def test_sitor_b_selfcheck_model_past_limits(options, run):
    """The same station past each limit, or with a rule left out, fails."""
    rig = StationRig(20_000, **options)
    with pytest.raises(AssertionError):
        if run in ("tx", "long"):
            do_tx(rig, tx_messages("short" if run == "tx" else "long"))
        else:
            do_rx(rig, {"rx": plans_short, "damaged": plans_damaged, "join": plans_join}[run]())


def test_sitor_b_selfcheck_model_real_clock():
    """The real-clock checks, on edge lists made here at 60 and 50 MHz, and
    their runs with the station at a low clock."""
    for o in LIMITS:
        do_tx_real(StationRig(40_000, **o))
        do_rx_real(StationRig(40_000, **o))
    for o in (dict(start_ms=110), dict(swap=True)):
        with pytest.raises(AssertionError):
            do_tx_real(StationRig(40_000, **o))
    with pytest.raises(AssertionError):
        do_rx_real(StationRig(40_000, rise_ms=80))
    for clk in pj.CLOCKS:
        b = clk // BAUD

        def wave(scale=1.0, shift=0):
            ks = ((0, 1), (1, 0), (3, 1), (5, 0), (11, 1))
            return [(0, 0)] + [(int(round(5000 + k * b * scale)) + (shift if k else 0), v) for k, v in ks]
        check_tx_real(wave(), clk)
        check_tx_real(wave(1 + 30e-6), clk)
        check_tx_real(wave(1, 8), clk)
        for bad in (wave(1 + 50e-6), wave(1 - 50e-6), wave(1, 30), wave(1.01)):
            with pytest.raises(AssertionError):
                check_tx_real(bad, clk)


def test_sitor_b_selfcheck_model_rtl_case(tmp_path, monkeypatch):
    """rtl_case()'s models, length and check with the station at the slow end
    of the limits (its firmware file is only a placeholder here)."""
    monkeypatch.setenv("KEYER_FW_DIR", str(tmp_path))
    (tmp_path / "round2").mkdir()
    (tmp_path / FW).write_text("        halt\n")
    for options in (dict(), dict(pairs=18, alphas=35, start_ms=95, standby_ms=550, out_ms=70, rise_ms=60)):
        case = rtl_case()
        do_rtl_case(case, StationRig(case["clk_hz"], host_gap=0, **options))


def test_sitor_b_selfcheck_null(tmp_path):
    """A firmware that only halts fails every run."""
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = 20_000
    with pytest.raises(AssertionError):
        do_tx(fw_rig(clk, str(null)), [[text("E")]])
    for plans in (plans_join, plans_lost):
        with pytest.raises(AssertionError):
            do_rx(fw_rig(clk, str(null)), plans())
    with pytest.raises(AssertionError):
        do_exchange(fw_rig(clk, str(null)))
    with pytest.raises(AssertionError):
        do_tx_real(fw_rig(clk, str(null)))
    with pytest.raises(AssertionError):
        do_rx_real(fw_rig(clk, str(null)))
