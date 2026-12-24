"""Tests of tools/keyerlearn.py, the learner of docs/LEARN.md.

Everything here runs on the one-tile simulator in a few seconds: a small
made-up speaker is run with labelled messages (as the rig would record
it), the learner is given the recordings only, and its program is then
compared with the speaker on messages neither has seen. No catalogue
protocol, no judge and no rig is used: the speakers are written below.

Also checked: the learner's file imports only the standard library and
the chip's three tools, opens no path but its two arguments, names no
protocol of the pool, and declines (never crashes) on bad input.
"""
import ast
import builtins
import json
import os
import random
import re
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyerlearn as K  # noqa: E402

LEARNER = os.path.join(HERE, "keyerlearn.py")


# ---------------------------------------------------------------- made-up speakers

NRZ_PARITY = """
; start bit, 8 data bits LSB first, even parity, stop bit; two bytes a message
.equ TX, uo3
        ldi   r1, 40
        set   TX
loop:   ldi   r3, 2
byte:   pop   r0
        mov   r4, r0
        mov   r5, r0            ; parity of r0 into bit 0 of r5
        shr   r5
        shr   r5
        shr   r5
        shr   r5
        xor   r5, r0
        mov   r6, r5
        shr   r6
        shr   r6
        xor   r5, r6
        mov   r6, r5
        shr   r6
        xor   r5, r6
        sett  r1
        clr   TX
        waitd 1
        ldi   r2, 8
bit:    outr  TX, r4
        shr   r4
        waitd 1
        djnz  r2, bit
        outr  TX, r5
        waitd 1
        set   TX
        waitd 2
        dec   r3
        bne   byte
        bra   loop
"""

CLOCKED_XOR = """
; select low, 2 bytes MSB first on a clock, then their XOR, select high
.equ CS, uio0
.equ CK, uio1
.equ DO, uio2
        od    CS
        od    CK
        od    DO
        clr   CK
loop:   pop   r0
        pop   r3
        mov   r4, r0
        xor   r4, r3
        ldi   r1, 12
        sett  r1
        clr   CS
        waitd 1
        call  send
        mov   r0, r3
        call  send
        mov   r0, r4
        call  send
        set   CS
        waitd 3
        bra   loop
send:   rev8  r0
        ldi   r2, 8
s1:     outr  DO, r0
        shr   r0
        waitd 1
        set   CK
        waitd 1
        clr   CK
        djnz  r2, s1
        ret
"""

PULSE_DISTANCE = """
; a long low and a pause, then per bit a low pulse and a pause that is
; short for 0 and long for 1; one byte and its complement, LSB first
.equ TX, uo7
        ldi   r1, 50
        set   TX
loop:   pop   r0
        mov   r3, r0
        xori  r3, 0xFF
        swap  r3
        or    r0, r3
        sett  r1
        clr   TX
        waitd 8
        set   TX
        waitd 4
        ldi   r2, 16
sb:     clr   TX
        waitd 1
        set   TX
        shr   r0
        bcc   zero
        waitd 2
zero:   waitd 1
        djnz  r2, sb
        clr   TX
        waitd 1
        set   TX
        waitd 20
        bra   loop
"""

CRC8_FRAME = """
; clock and data, 2 bytes MSB first and a CRC-8 (x^8 + x^2 + x + 1) of them
.equ SCK, uo3
.equ SDA, uo4
        ldi   r1, 30
loop:   pop   r0
        ldi   r4, 0
        ldi   r3, 2
        bra   first
byte:   pop   r0
first:  sett  r1
        mov   r7, r0
        call  crcbyte
        mov   r0, r7
        waitd 6
        call  send
        djnz  r3, byte
        mov   r0, r4
        call  send
        clr   SDA
        waitd 6
        bra   loop
send:   swap  r0
        ldi   r2, 8
s1:     shl   r0
        wrc   SDA
        waitd 1
        set   SCK
        waitd 1
        clr   SCK
        djnz  r2, s1
        ret
crcbyte:
        xor   r4, r0
        ldi   r5, 8
c1:     shl   r4
        mov   r6, r4
        swap  r6
        shr   r6
        bcc   c2
        xori  r4, 0x07
c2:     andi  r4, 0xFF
        djnz  r5, c1
        ret
"""

TOGGLE_CODE = """
; the line changes at the start of every bit and again in the middle of a
; one; it is left where it ends
.equ TX, uo2
        ldi   r1, 30
        ldi   r5, 0
loop:   pop   r0
        sett  r1
        ldi   r2, 8
bit:    xori  r5, 1
        outr  TX, r5
        waitd 1
        shr   r0
        bcc   nomid
        xori  r5, 1
        outr  TX, r5
nomid:  waitd 1
        djnz  r2, bit
        waitd 8
        bra   loop
"""

SUM_FRAME = """
; start bit, 8 data bits LSB first, stop bit; 2 data bytes and the byte that
; makes the three add up to 0 modulo 256
.equ TX, uo5
        ldi   r1, 24
        set   TX
loop:   pop   r0
        mov   r4, r0
        call  send
        pop   r0
        add   r4, r0
        call  send
        neg   r4
        mov   r0, r4
        call  send
        bra   loop
send:   ldih  r0, 0xFF
        shl   r0
        ldi   r2, 10
        sett  r1
        waitd 1
        rcr   r0
s1:     wrc   TX
        rcr   r0
        waitd 1
        djnz  r2, s1
        ret
"""

SPEAKERS = {
    #  name:         (source,        pads,      bytes, messages back to back, cycles for one message)
    "nrz_parity":     (NRZ_PARITY,     [19],      2, 2, 1400),
    "clocked_xor":    (CLOCKED_XOR,    [0, 1, 2], 2, 2, 900),
    "pulse_distance": (PULSE_DISTANCE, [23],      1, 2, 4500),
    "crc8":           (CRC8_FRAME,     [19, 20],  2, 2, 2400),
    "toggle":         (TOGGLE_CODE,    [18],      1, 3, 900),
    "sum":            (SUM_FRAME,      [21],      2, 2, 1100),
}
CLK = 12_000_000


def run(src_or_words, msgs, pads, cycles):
    words = K.assemble(src_or_words, CLK) if isinstance(src_or_words, str) else src_or_words
    inbox = [b for m in msgs for b in m]
    return K.pad_edges(K.simulate(words, inbox, cycles), pads, cycles)


def record(name, seed=1, shuffle=False):
    """The rig's training set (docs/LEARN.md section 5) for a made-up
    speaker: one random message, its one-bit flips, 16 more, 4 runs of
    several messages. Returns the recordings file as a dict."""
    src, pads, nbytes, nmsg, cyc = SPEAKERS[name]
    words = K.assemble(src, CLK)
    rng = random.Random(seed)
    rnd = lambda: [rng.randrange(256) for _ in range(nbytes)]
    base = rnd()
    lists = [[base]]
    for i in range(nbytes):
        for b in range(8):
            m = list(base)
            m[i] ^= 1 << b
            lists.append([m])
    lists += [[rnd()] for _ in range(16)]
    nsingle = len(lists)
    lists += [[rnd() for _ in range(nmsg)] for _ in range(4)]
    recs = []
    for msgs in lists:
        run_end = cyc * len(msgs) + 200
        edges = run(words, msgs, pads, run_end)
        # "end" is the listener's last capture entry: the last change, or an idle entry
        # (one every 4095 cycles) after it; it is not the length of the run
        last = max([e[-1][0] for e in edges if e] or [0])
        end = last + 4095 * ((run_end - last) // 4095)
        recs.append(dict(messages=msgs, end=end, windows=[],
                         edges=[[[-1, 1 if p < 8 else 0]] + [[t, v] for t, v in e] for p, e in zip(pads, edges)]))
    if shuffle:
        labels = [r["messages"] for r in recs[:nsingle]]
        for k in range(nsingle):
            recs[k]["messages"] = labels[(k + 1) % nsingle]
    return dict(format=1, case=0, clock_hz=CLK, pullups_on_uio=True, channels=[dict(pad=p) for p in pads],
                message_bytes=nbytes, recordings=recs)


def learn(tmp_path, recordings, sub="out"):
    rec = tmp_path / ("%s.json" % sub)
    rec.write_text(json.dumps(recordings))
    out = tmp_path / sub
    assert K.main(["keyerlearn.py", str(rec), str(out)]) == 0
    res = json.loads((out / "result.json").read_text())
    assert (out / "description.md").exists()
    return res, out


def same_wave(a, b, tol=2):
    for x, y in zip(a, b):
        if len(x) != len(y) or any(u[1] != v[1] or abs(u[0] - v[0]) > tol for u, v in zip(x, y)):
            return False
    return True


# ---------------------------------------------------------------- end to end on the simulator

@pytest.mark.parametrize("name", sorted(SPEAKERS))
def test_learns_and_speaks_new_messages(tmp_path, name):
    src, pads, nbytes, nmsg, cyc = SPEAKERS[name]
    res, out = learn(tmp_path, record(name))
    assert res["status"] == "learned", res["reason"]
    prog = (out / "program.s").read_text()
    words = K.assemble(prog, CLK)
    assert len(words) <= 256
    rng = random.Random(99)
    for trial in range(6):
        msgs = [[rng.randrange(256) for _ in range(nbytes)] for _ in range(nmsg if trial % 2 else 1)]
        end = cyc * len(msgs) + 200
        want = run(src, msgs, pads, end)
        got = run(words, msgs, pads, end)
        assert any(want), "the speaker made no change"
        assert same_wave(want, got), (name, msgs)


@pytest.mark.parametrize("name,words_in_description", [
    ("nrz_parity", ["parity", "least significant first"]),
    ("clocked_xor", ["XOR of message bytes 0, 1", "most significant first"]),
    ("crc8", ["CRC", "polynomial 0x7"]),
    ("sum", ["sum", "modulo 256"]),
    ("pulse_distance", ["time between", "inverted" if False else "message byte 0"]),
])
def test_description_says_what_was_found(tmp_path, name, words_in_description):
    res, out = learn(tmp_path, record(name))
    assert res["status"] == "learned", res["reason"]
    text = (out / "description.md").read_text()
    for w in words_in_description:
        assert w in text, (w, text)


def test_wrong_program_is_not_the_speakers_wave(tmp_path):
    """The control of docs/LEARN.md section 8 on the simulator: the learned
    program with the first inbox byte complemented does not make the
    speaker's wave."""
    src, pads, nbytes, nmsg, cyc = SPEAKERS["clocked_xor"]
    res, out = learn(tmp_path, record("clocked_xor"))
    prog = (out / "program.s").read_text()
    lines = prog.split("\n")
    k = next(i for i, x in enumerate(lines) if re.search(r"\bpop\s+r\d", x))
    reg = re.search(r"\bpop\s+(r\d)", lines[k]).group(1)
    lines.insert(k + 1, "        xori %s, 255" % reg)
    bad = K.assemble("\n".join(lines), CLK)
    msgs = [[0x3C, 0xA5]]
    assert not same_wave(run(src, msgs, pads, cyc + 200), run(bad, msgs, pads, cyc + 200), tol=8)


@pytest.mark.parametrize("name", ["nrz_parity", "clocked_xor", "pulse_distance"])
def test_shuffled_labels_are_not_learned(tmp_path, name):
    """Recordings whose labels are moved one place along: the learner
    declines, or its program does not speak the speaker's format."""
    src, pads, nbytes, nmsg, cyc = SPEAKERS[name]
    res, out = learn(tmp_path, record(name, shuffle=True))
    if res["status"] == "declined":
        assert res["reason"]
        return
    words = K.assemble((out / "program.s").read_text(), CLK)
    rng = random.Random(5)
    bad = 0
    for _ in range(8):
        msgs = [[rng.randrange(256) for _ in range(nbytes)]]
        bad += not same_wave(run(src, msgs, pads, cyc + 200), run(words, msgs, pads, cyc + 200))
    assert bad >= 7


# ---------------------------------------------------------------- the parts

def test_affine_fit_finds_bits_and_parities():
    rng = random.Random(3)
    msgs = [[rng.randrange(256), rng.randrange(256)] for _ in range(30)]
    aff = K.Affine(msgs)
    assert aff.checks == 30 - 17 and not aff.free

    def column(f):
        return sum(f(m) << r for r, m in enumerate(msgs))

    assert aff.solve(column(lambda m: (m[1] >> 3) & 1)) == 1 << (1 + 11)
    assert aff.solve(column(lambda m: 1 ^ (m[0] & 1))) == 1 | (1 << 1)
    par = aff.solve(column(lambda m: bin(m[0]).count("1") & 1))
    assert par == 0x1FE
    assert aff.solve(column(lambda m: (m[0] & 1) & ((m[0] >> 1) & 1))) is None   # an AND is no affine function
    assert K.expr_value(par, K.msg_bits([0x07, 0xFF])) == 1


def test_affine_reports_bits_it_cannot_see():
    msgs = [[b, 0x10] for b in (0, 1, 2, 4, 8, 16, 32, 64, 128, 255)]
    aff = K.Affine(msgs)
    assert set(aff.free) == set(range(8, 16))


def test_crc_search_recovers_polynomial_and_range():
    def crc8(data, poly=0x31, init=0xFF):
        c = init
        for b in data:
            c ^= b
            for _ in range(8):
                c = ((c << 1) ^ poly) & 0xFF if c & 0x80 else (c << 1) & 0xFF
        return c

    rng = random.Random(8)
    msgs = [[rng.randrange(256) for _ in range(3)] for _ in range(40)]
    aff = K.Affine(msgs)
    rows = []
    for bit in range(7, -1, -1):                       # sent MSB first, over bytes 1 and 2 only
        vec = sum(((crc8(m[1:]) >> bit) & 1) << r for r, m in enumerate(msgs))
        e = aff.solve(vec)
        assert e is not None
        site = K.Site("L", e, vec)
        site.ev = 100 + (7 - bit)
        rows.append(dict(key=("x", e >> 1), sites=[site], vec=vec, mask=e >> 1))
    fd = K.h_crc(rows, msgs, aff, [], 3)
    assert fd is not None and fd["kind"] == "crc"
    assert "polynomial 0x31" in fd["text"] and "bytes 1 to 2" in fd["text"] and "start value 0xFF" in fd["text"]
    for m in ([1, 2, 3], [255, 0, 77]):
        got = fd["value"](m)
        want = crc8(m[1:])
        assert all(((got >> fd["bits"][r]) & 1) == ((want >> (7 - r)) & 1) for r in range(8))


def test_sum_and_xor_fields_are_told_apart():
    rng = random.Random(4)
    msgs = [[rng.randrange(256) for _ in range(3)] for _ in range(40)]
    aff = K.Affine(msgs)

    def rows_of(f):
        rows = []
        for bit in range(8):
            vec = sum(((f(m) >> bit) & 1) << r for r, m in enumerate(msgs))
            e = aff.solve(vec)
            site = K.Site("L", e, vec)
            site.ev = 50 + bit
            rows.append(dict(key=None, sites=[site], vec=vec, mask=None if e is None else e >> 1))
        return rows

    fd = K.explain_one(rows_of(lambda m: m[0] ^ m[1] ^ m[2]), msgs, aff, [], 3)
    assert fd["kind"] == "xor"
    fd = K.explain_one(rows_of(lambda m: (-(m[0] + m[1] + m[2])) & 255), msgs, aff, [], 3)
    assert fd["kind"] == "sum" and fd["value"]([1, 2, 3]) == 250
    fd = K.explain_one(rows_of(lambda m: (m[0] + m[2] + 7) & 255), msgs, aff, [], 3)
    assert fd["kind"] == "sum" and fd["value"]([1, 99, 3]) == 11

    def ones(m):
        s = sum(m)
        s = (s & 255) + (s >> 8)
        s = (s & 255) + (s >> 8)
        return s ^ 255

    fd = K.explain_one(rows_of(ones), msgs, aff, [], 3)
    assert fd["kind"] == "sum1c" and fd["value"]([200, 100, 50]) == ones([200, 100, 50])
    assert K.explain_one(rows_of(lambda m: (m[0] * m[1]) & 255), msgs, aff, [], 3) is None


@pytest.mark.parametrize("n", [0, 1, 2, 3, 255, 256, 257, 512, 513, 1000, 65538, 65539, 70000, 140000])
def test_pad_code_takes_exactly_n_slots(n):
    lines = []
    count = [0]

    def lab(m):
        return "P%d_%s" % (count[0], m.group(1))

    for x in K.pad_code(n):
        lines.append(re.sub(r"\{(\w+)\}", lab, x))
    src = "set 18\n%s\nclr 18\nhalt\n" % "\n".join(lines)
    words = K.assemble(src, CLK)
    e = K.pad_edges(K.simulate(words, [], 2 * n + 100), [18], 2 * n + 100)[0]
    assert e[1][0] - e[0][0] == 2 * (n + 1)
    assert K.count_words("\n".join(lines)) == len(words) - 3


def test_fast_simulation_is_the_plain_one(tmp_path):
    """simulate() steps over waits arithmetically; the pin events must be
    those of stepping every cycle."""
    for name in ("pulse_distance", "nrz_parity"):
        src, pads, nbytes, nmsg, cyc = SPEAKERS[name]
        res, out = learn(tmp_path, record(name), sub=name)
        for text in (src, (out / "program.s").read_text()):
            words = K.assemble(text, CLK)
            inbox = [0x5A, 0xC3, 0x0F, 0x81][:2 * nbytes]
            assert K.simulate(words, inbox, 2 * cyc + 200, fast=True) == K.simulate(words, inbox, 2 * cyc + 200, fast=False)


def test_compress_folds_a_repeat_into_a_loop():
    seq = []
    for k in range(8):
        seq.append(dict(k="w", t=100 + 40 * k, text="outr 18, r0", words=1))
        seq.append(dict(k="f", text="shr r0", ready=0, deadline=0, slots=1, words=1))
    out = K.compress(seq)
    assert len(out) == 1 and out[0]["k"] == "loop" and out[0]["n"] == 8 and out[0]["period"] == 40
    seq[6]["t"] += 2                                 # one write off the grid: no single loop any more
    out = K.compress([dict(x) for x in seq])
    assert not (len(out) == 1 and out[0]["n"] == 8)


def test_cluster_bounds_merges_a_wobble_but_not_a_pulse():
    class R(object):
        pass

    def rec(edges):
        r = R()
        r.edges = [edges]
        return r

    a = rec([(100, 1), (200, 0)])
    b = rec([(102, 1), (200, 0)])
    rep, where, spread = K.cluster_bounds([a, a, b], 0, 4)
    assert rep == [100, 200] and where[102] == 0 and spread == 2
    c = rec([(100, 1), (102, 0)])                    # a two-cycle pulse is two changes, not a wobble
    rep, where, spread = K.cluster_bounds([a, c], 0, 4)
    assert where[100] != where[102]
    rep, where, spread = K.cluster_bounds([a, b], 0, 0)
    assert len(rep) == 3


# ---------------------------------------------------------------- never crashes, reads nothing else

def test_bad_input_is_a_decline_not_a_crash(tmp_path):
    for k, text in enumerate(["", "{}", "[1, 2]", json.dumps(dict(clock_hz=1, channels=[], message_bytes=1, recordings=[]))]):
        rec = tmp_path / ("bad%d.json" % k)
        rec.write_text(text)
        out = tmp_path / ("bad%d" % k)
        assert K.main(["keyerlearn.py", str(rec), str(out)]) == 0
        res = json.loads((out / "result.json").read_text())
        assert res["status"] == "declined" and res["reason"]
        assert not (out / "program.s").exists()


def test_noise_is_declined(tmp_path):
    rng = random.Random(2)
    recs = []
    for _ in range(20):
        t, e, v = 0, [[-1, 0]], 0
        for _ in range(30):
            t += 2 * rng.randrange(3, 200)
            v ^= 1
            e.append([t, v])
        recs.append(dict(messages=[[rng.randrange(256)]], end=t, windows=[], edges=[e]))
    res, out = learn(tmp_path, dict(format=1, case=0, clock_hz=CLK, channels=[dict(pad=18)], message_bytes=1,
                                    recordings=recs))
    assert res["status"] == "declined"


def test_triggered_recordings_are_accepted(tmp_path):
    """"origin": "trigger": cycle 0 of every recording is its first change;
    the time from reset to it is unknown and is not asked of the program."""
    src, pads, nbytes, nmsg, cyc = SPEAKERS["toggle"]
    d = record("toggle")
    d["origin"] = "trigger"
    for r in d["recordings"]:
        t0 = min(e[1][0] for e in r["edges"] if len(e) > 1)
        for e in r["edges"]:
            e[1:] = [[t - t0, v] for t, v in e[1:]]
        r["end"] -= t0
    res, out = learn(tmp_path, d)
    assert res["status"] == "learned", res["reason"]
    words = K.assemble((out / "program.s").read_text(), CLK)
    msgs = [[0x96]]
    want = run(src, msgs, pads, cyc)
    got = run(words, msgs, pads, cyc + K.TRIGGER_LEAD)
    shift = got[0][0][0] - want[0][0][0]
    assert same_wave(want, [[(t - shift, v) for t, v in e] for e in got])


def test_no_recordings_is_a_clean_decline(tmp_path):
    """Runs that do not fit the capture memory are absent from the file; it may hold none."""
    d = record("toggle")
    d["recordings"] = []
    res, out = learn(tmp_path, d)
    assert res["status"] == "declined" and "capture memory" in res["reason"]
    d = record("toggle")
    d["recordings"] = d["recordings"][:2]
    res, out = learn(tmp_path, d, "two")
    assert res["status"] == "declined" and "too few" in res["reason"]


def test_learns_without_runs_of_several_messages(tmp_path):
    src, pads, nbytes, nmsg, cyc = SPEAKERS["nrz_parity"]
    d = record("nrz_parity")
    d["recordings"] = [r for r in d["recordings"] if len(r["messages"]) == 1]
    res, out = learn(tmp_path, d)
    assert res["status"] == "learned", res["reason"]
    words = K.assemble((out / "program.s").read_text(), CLK)
    msgs = [[0x3C, 0xA7]]
    assert same_wave(run(src, msgs, pads, cyc), run(words, msgs, pads, cyc))
    assert "not known" in (out / "description.md").read_text()


# ---------------------------------------------------------------- a source that is not on the chip's clock

def foreign_uart(msgs, unit, rng, jitter, gap_units=5.0):
    """Start bit, eight bits least significant first, stop bit, the line
    idling high, from a source with its own clock: a bit lasts `unit`
    cycles (not a whole number), every edge is seen at a whole cycle and
    wobbles by up to `jitter` cycles. Cycle 0 is the first change."""
    t, lvl, edges = rng.random(), 1, []
    for msg in msgs:
        for byte in msg:
            for bit in [0] + [(byte >> k) & 1 for k in range(8)] + [1]:
                if bit != lvl:
                    edges.append([int(t) + rng.randint(-jitter, jitter), bit])
                    lvl = bit
                t += unit
        t += gap_units * unit
    t0 = edges[0][0]
    return [[x - t0, v] for x, v in edges]


def foreign_recordings(unit, nbytes=2, jitter=1, seed=5, pad=18):
    rng = random.Random(seed)
    rnd = lambda: [rng.randrange(256) for _ in range(nbytes)]
    base = rnd()
    lists = [[base]]
    for i in range(nbytes):
        for b in range(8):
            m = list(base)
            m[i] ^= 1 << b
            lists.append([m])
    lists += [[rnd()] for _ in range(16)]
    lists += [[rnd(), rnd()] for _ in range(4)]
    recs = []
    for msgs in lists:
        e = foreign_uart(msgs, unit, rng, jitter)
        recs.append(dict(messages=msgs, end=e[-1][0], windows=[], edges=[[[-1, 1]] + e]))
    return dict(format=1, case=0, origin="trigger", clock_hz=CLK, pullups_on_uio=True, channels=[dict(pad=pad)],
                message_bytes=nbytes, recordings=recs)


def uart_bytes(edges, unit, start_after=0):
    """Read a wave as start bit, eight bits, stop bit: the bytes, and how
    far the worst edge lies from the bit grid of its own start bit."""
    def level(t):
        lvl = 1
        for x, v in edges:
            if x <= t:
                lvl = v
        return lvl

    out, worst, cursor = [], 0.0, start_after
    while True:
        start = next((x for x, v in edges if x >= cursor and v == 0), None)
        if start is None:
            return out, worst
        out.append(sum(level(start + (1.5 + k) * unit) << k for k in range(8)))
        assert level(start + 9.5 * unit) == 1, "no stop bit"
        for x, v in edges:
            if start <= x < start + 9.5 * unit:
                k = (x - start) / unit
                worst = max(worst, abs(k - round(k)) * unit)
        cursor = start + 9.5 * unit


@pytest.mark.parametrize("unit,jitter", [(4050.22, 0), (4050.22, 2), (1041.67, 1), (333.4, 1)])
def test_a_source_on_its_own_clock(tmp_path, unit, jitter):
    """Bit times that are not whole cycles, edges that wobble between
    recordings, recordings that begin at the line's first change: the
    program idles the line high from the start and speaks new messages on
    the same grid, without the error growing along the frame."""
    res, out = learn(tmp_path, foreign_recordings(unit, jitter=jitter))
    assert res["status"] == "learned", res["reason"]
    words = K.assemble((out / "program.s").read_text(), CLK)
    assert len(words) <= 256
    allowed = max(3.0, unit / 100) + 2
    for msgs in ([[0xA5, 0x3C]], [[0x00, 0xFF]], [[0x81, 0x7E], [0x55, 0xAA]]):
        end = int(len(msgs) * 30 * unit) + 2 * K.TRIGGER_LEAD
        got = run(words, msgs, [18], end)[0]
        assert got and got[0][1] == 1 and got[0][0] < 64, "the line is not put at its idle level at the start"
        assert got[1][0] > 1000, "the first message begins before the line has idled"
        data, worst = uart_bytes(got[1:], unit)
        assert data == [b for m in msgs for b in m]
        assert worst <= allowed, (worst, allowed)
    text = (out / "description.md").read_text()
    assert "idle level" in text


def test_exact_recordings_stay_exact(tmp_path):
    """Where the recordings agree to the cycle the self-check stays at the cycle."""
    res, out = learn(tmp_path, record("nrz_parity"))
    assert res["status"] == "learned"
    assert "do not agree to the cycle" not in (out / "description.md").read_text()


def test_imports_only_the_standard_library_and_the_chips_tools():
    tree = ast.parse(open(LEARNER).read())
    allowed = {"heapq", "json", "os", "re", "sys", "time", "traceback", "keyerasm", "keyersim", "keyer_isa"}
    seen = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            seen |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            seen.add((node.module or "").split(".")[0])
        elif isinstance(node, ast.Name):
            assert node.id not in ("eval", "exec", "__import__", "compile"), node.id
    assert seen <= allowed, seen - allowed
    std = getattr(sys, "stdlib_module_names", None)
    if std:
        assert seen - {"keyerasm", "keyersim", "keyer_isa"} <= set(std)


def test_opens_no_path_but_its_arguments(tmp_path, monkeypatch):
    rec = tmp_path / "rec.json"
    rec.write_text(json.dumps(record("toggle")))
    out = tmp_path / "out"
    opened = []
    real = builtins.open

    def spy(path, *a, **k):
        opened.append(os.path.abspath(str(path)))
        return real(path, *a, **k)

    monkeypatch.setattr(builtins, "open", spy)
    assert K.main(["keyerlearn.py", str(rec), str(out)]) == 0
    monkeypatch.undo()
    assert opened
    for p in opened:
        assert p == str(rec) or p.startswith(str(out) + os.sep), p


def test_runs_alone_in_a_directory_with_the_four_files(tmp_path):
    """As the experiment runs it: python3 -I in a directory that holds the
    learner, the chip's three tools and the recordings, and nothing else."""
    for f in ("keyerlearn.py", "keyerasm.py", "keyer_isa.py", "keyersim.py"):
        shutil.copy(os.path.join(HERE, f), str(tmp_path / f))
    (tmp_path / "recordings.json").write_text(json.dumps(record("clocked_xor")))
    p = subprocess.run([sys.executable, "-I", "keyerlearn.py", "recordings.json", "out"], cwd=str(tmp_path),
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    assert p.returncode == 0, p.stderr.decode()
    assert json.loads((tmp_path / "out" / "result.json").read_text())["status"] == "learned"
    left = sorted(x for x in os.listdir(str(tmp_path)) if x != "__pycache__")
    assert left == ["keyer_isa.py", "keyerasm.py", "keyerlearn.py", "keyersim.py", "out", "recordings.json"]


def test_names_no_protocol_of_the_pool():
    """The learner holds no table keyed on a protocol: none of the pool's
    ids (docs/LEARN.md section 3) is a word of its source."""
    doc = os.path.join(HERE, "..", "docs", "LEARN.md")
    if not os.path.exists(doc):
        pytest.skip("docs/LEARN.md is not here")
    text = open(doc).read()
    m = re.search(r"58 of the 109 judges\*\*:\s*(.*?)\n\n", text, re.S)
    assert m
    ids = [x.strip(" .") for x in m.group(1).replace("\n", " ").split(",")]
    assert len(ids) == 58
    src = open(LEARNER).read().lower()
    for name in ids + ["uart"]:
        assert not re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(name.lower()), src), name


# ---------------------------------------------------------------- family f6: program size and registers (the back end)

ASYNC_FIXED = """
; start bit, 8 bits LSB first, stop bit; five message bytes with a different fixed byte between each two
.equ TX, uo5
        ldw   r1, 300
        set   TX
loop:   pop   r0
        call  send
        ldi   r0, 0x2C
        call  send
        pop   r0
        call  send
        ldi   r0, 0x3B
        call  send
        pop   r0
        call  send
        ldi   r0, 0x7C
        call  send
        pop   r0
        call  send
        ldi   r0, 0x5E
        call  send
        pop   r0
        call  send
        sett  r1
        waitd 30
        bra   loop
send:   ldi   r2, 8
        sett  r1
        clr   TX
bit:    waitd 1
        outr  TX, r0
        shr   r0
        djnz  r2, bit
        waitd 1
        set   TX
        waitd 1
        ret
"""

SELECT_PER_BYTE = """
; fifteen bytes, each in its own chip select pulse, MSB first, data set up before the rising clock edge
.equ CS, uo2
.equ SCK, uo3
.equ MOSI, uo4
        ldi   r1, 12
        set   CS
loop:   ldi   r4, 15
byte:   pop   r0
        swap  r0
        ldi   r2, 8
        sett  r1
        clr   CS
bit:    shl   r0
        wrc   MOSI
        waitd 1
        set   SCK
        waitd 1
        clr   SCK
        djnz  r2, bit
        clr   MOSI
        waitd 1
        set   CS
        waitd 3
        addi  r4, -1
        bne   byte
        waitd 40
        bra   loop
"""

SPEAKERS["async_fixed"] = (ASYNC_FIXED, [21], 5, 2, 9 * 10 * 300 + 30 * 300 + 2000)
SPEAKERS["select_per_byte"] = (SELECT_PER_BYTE, [18, 19, 20], 15, 1, 15 * 22 * 12 + 40 * 12 + 600)


@pytest.mark.parametrize("name,limit", [("async_fixed", 80), ("select_per_byte", 48)])
def test_long_frames_are_small_programs(tmp_path, name, limit):
    """A frame of many bytes is one loop round or one shared stretch a
    byte, fixed bytes included: the program stays far below the tile's
    256 words and speaks new messages as the speaker does."""
    src, pads, nbytes, nmsg, cyc = SPEAKERS[name]
    res, out = learn(tmp_path, record(name))
    assert res["status"] == "learned", res["reason"]
    words = K.assemble((out / "program.s").read_text(), CLK)
    assert len(words) <= limit, len(words)
    rng = random.Random(7)
    for trial in range(4):
        msgs = [[rng.randrange(256) for _ in range(nbytes)] for _ in range(nmsg)]
        end = cyc * len(msgs) + 200
        assert same_wave(run(src, msgs, pads, end), run(words, msgs, pads, end), 0), (name, msgs)


def _stretches():
    """Three bytes sent at uneven distances, each with the same operations."""
    nodes = []
    for t in (100, 700, 1500):
        nodes.append(dict(k="f", text="pop r0", ready=0, deadline=0, slots=1, words=1))
        for k in range(3):
            nodes.append(dict(k="w", t=t + 40 * k, text="outr 18, r0", words=1))
            nodes.append(dict(k="f", text="shr r0", ready=0, deadline=0, slots=1, words=1))
        nodes.append(dict(k="w", t=t + 130, text="set 19", words=1))
        nodes.append(dict(k="w", t=t + 150, text="clr 19", words=1))
    return nodes


def test_a_repeated_stretch_is_written_once_and_times_stay():
    case = dict(clk=CLK, pads=[18, 19])
    plain, _ = K.emit_program(case, [], _stretches(), 4000, [])
    nodes = _stretches()
    K.share([nodes])
    assert sum(1 for nd in nodes if nd["k"] == "call") == 3
    shared, _ = K.emit_fixing(case, [], nodes, 4000, [], 0)
    assert "call S1" in shared and shared.rstrip().endswith("ret")
    a, b = K.assemble(plain, CLK), K.assemble(shared, CLK)
    assert len(b) < len(a)
    inbox = [0xA5, 0x3C, 0x0F, 0x81, 0x7E, 0x55]
    assert K.pad_edges(K.simulate(a, inbox, 9000), [18, 19], 9000) == K.pad_edges(K.simulate(b, inbox, 9000), [18, 19], 9000)


def test_a_call_without_room_is_written_out_in_place():
    """Where the pin writes leave no slot for CALL and RET the stretch is
    not shared: the program is the plain one."""
    def tight():
        nodes = []
        for t in (100, 112, 124, 300, 312, 324):
            nodes.append(dict(k="w", t=t, text="set 18", words=1))
            nodes.append(dict(k="w", t=t + 2, text="clr 18", words=1))
            nodes.append(dict(k="w", t=t + 4, text="set 19", words=1))
            nodes.append(dict(k="w", t=t + 6, text="clr 19", words=1))
        return nodes
    case = dict(clk=CLK, pads=[18, 19])
    plain, _ = K.emit_program(case, [], tight(), 2000, [])
    nodes = tight()
    K.share([nodes])
    text, _ = K.emit_fixing(case, [], nodes, 2000, [], 0)
    a, b = K.assemble(plain, CLK), K.assemble(text, CLK)
    assert K.pad_edges(K.simulate(a, [1, 2], 5000), [18, 19], 5000) == K.pad_edges(K.simulate(b, [1, 2], 5000), [18, 19], 5000)


@pytest.mark.parametrize("n", [0, 1, 255, 256, 257, 512, 513, 1000, 65538, 65539, 70000, 140000, 17000000])
def test_pad_code7_takes_exactly_n_slots_and_leaves_r6(n):
    lines = []

    def lab(m):
        return "P_%s" % m.group(1)

    for x in K.pad_code7(n):
        lines.append(re.sub(r"\{(\w+)\}", lab, x))
    assert not any("r6" in x for x in lines)
    src = "ldi r6, 77\nset 18\n%s\nclr 18\noutr 19, r6\nhalt\n" % "\n".join(lines)
    words = K.assemble(src, CLK)
    e = K.pad_edges(K.simulate(words, [], 2 * n + 100), [18, 19], 2 * n + 100)
    assert e[0][1][0] - e[0][0][0] == 2 * (n + 1)
    assert e[1] and e[1][0][1] == 1                       # r6 kept its odd value over the wait


def test_registers_are_given_out_in_a_fixed_order_and_come_back():
    r = K.Regs(["r4", "r5", "r3"], ordered=True)
    a, b, c = r.get("x"), r.get("y"), r.get("z")
    assert (a, b, c) == ("r4", "r5", "r3")
    r.put(c)
    r.put(a)
    assert r.get("again") == "r4" and r.get("again") == "r3"
    with pytest.raises(K.Late):
        r.get("one too many")


def test_fixed_bits_become_a_unit_only_where_the_wave_is_a_data_bytes(tmp_path):
    """const_units adds units of fixed bits and leaves the model it was
    given as it was; a wave without fixed bytes gets none."""
    rec = tmp_path / "r.json"
    rec.write_text(json.dumps(record("async_fixed")))
    case = K.load(str(rec))
    singles = [r for r in case["recs"] if len(r.msgs) == 1]
    aff = K.Affine([r.msgs[0] for r in singles])
    model = K.build_grid(case, singles, aff)
    sites, units, runs = K.find_units(model, case["nbytes"], len(singles), aff)
    before = [dict(e) for e in model.events]
    got = K.const_units(case, model, units, 1)
    assert got is not None and model.events == before
    fixed = [u.src[1] for u in got[1] if u.src[0] == "k"]
    assert fixed == [0x2C, 0x3B, 0x7C, 0x5E]
    K.renumber(model, units)


_SYNTH = os.path.join(os.path.dirname(os.path.abspath(K.__file__)), "learn_cases", "synth")
SPEAKERS["half_byte_parity"] = (open(os.path.join(_SYNTH, "nibpar.s")).read(), [21], 3, 2, 36 * 600 + 4000)
SPEAKERS["nine_bytes_twice"] = (open(os.path.join(_SYNTH, "twice9.s")).read(), [21], 9, 1, (2 * (90 + 14) + 30) * 600 + 4000)


@pytest.mark.parametrize("name,uses_r6", [("half_byte_parity", False), ("nine_bytes_twice", True)])
def test_frames_that_need_more_registers_than_four(tmp_path, name, uses_r6):
    """Six parity bits, each a stream of its own for a few bits, share the
    registers one after another; nine bytes that are said again are kept
    two to a register with r6 as the fifth. Both speak new messages to
    the cycle."""
    src, pads, nbytes, nmsg, cyc = SPEAKERS[name]
    res, out = learn(tmp_path, record(name))
    assert res["status"] == "learned", res["reason"]
    prog = (out / "program.s").read_text()
    assert ("R6" in prog) == uses_r6
    assert ("r6 holds data" in (out / "description.md").read_text()) == uses_r6
    words = K.assemble(prog, CLK)
    assert len(words) <= 256
    rng = random.Random(11)
    for trial in range(4):
        msgs = [[rng.randrange(256) for _ in range(nbytes)] for _ in range(nmsg)]
        end = cyc * len(msgs) + 200
        assert same_wave(run(src, msgs, pads, end), run(words, msgs, pads, end), 0), (name, msgs)


def test_a_run_of_one_operation_is_a_counted_loop_only_where_it_is_safe():
    f = lambda text: dict(k="f", text=text, ready=0, deadline=0, slots=1, words=1)
    w = lambda t: dict(k="w", t=t, text="set 18", words=1)
    # room, and r7 is loaded before it is read again: one loop of three words
    gaps = [[f("pop r0")] + [f("shr r0") for _ in range(5)], [f("mov r7, r0")], []]
    K.fold_runs(gaps, [40, 40, 40], 2, [w(100), w(200)])
    assert [x["text"] for x in gaps[0]] == ["pop r0", "ldi r7, 5\n{X}: shr r0\ndjnz r7, {X}"]
    assert (gaps[0][1]["slots"], gaps[0][1]["words"]) == (11, 3)
    src = "ldi r0, 255\nset 18\n%s\nclr 18\noutr 19, r0\nhalt\n" % gaps[0][1]["text"].replace("{X}", "X")
    e = K.pad_edges(K.simulate(K.assemble(src, CLK), [], 200), [18, 19], 200)
    assert e[0][1][0] - e[0][0][0] == 2 * (11 + 1)       # the slots the node says it takes
    assert e[1] and e[1][0][1] == 1                       # 255 shifted five times is odd
    # no room for the six more slots
    gaps = [[f("shr r0") for _ in range(5)], []]
    K.fold_runs(gaps, [9, 40], 2, [w(100)])
    assert len(gaps[0]) == 5
    # r7 is read later without being loaded
    gaps = [[f("shr r0") for _ in range(5)], [f("xor r0, r7")], []]
    K.fold_runs(gaps, [40, 40, 40], 2, [w(100), w(200)])
    assert len(gaps[0]) == 5
    # the same run at two places, room at one only: neither, so that the two stay one stretch
    gaps = [[f("shr r0") for _ in range(4)], [f("shr r0") for _ in range(4)], []]
    K.fold_runs(gaps, [40, 6, 40], 0, [w(100), w(200)])
    assert len(gaps[0]) == 4 and len(gaps[1]) == 4
    # three are left as they are
    gaps = [[f("shr r0") for _ in range(3)], []]
    K.fold_runs(gaps, [40, 40], 0, [w(100)])
    assert len(gaps[0]) == 3


SPEAKERS["fixed_word_16"] = (open(os.path.join(_SYNTH, "sync16.s")).read(), [22], 2, 2, 43 * 600 + 3000)
SPEAKERS["top_bits"] = (open(os.path.join(_SYNTH, "topbits.s")).read(), [21], 2, 2, 15 * 600 + 4000)


@pytest.mark.parametrize("name,limit,has", [("fixed_word_16", 70, "ldw r0, "), ("top_bits", 44, "djnz r7, ")])
def test_fixed_bits_of_a_two_level_code_and_shifts_to_place(tmp_path, name, limit, has):
    """Sixteen fixed bits in Manchester code go out as one loaded word
    with the operations of the data bits; six shifts that bring a bit to
    its place are one counted loop. Both speak new messages to the cycle."""
    src, pads, nbytes, nmsg, cyc = SPEAKERS[name]
    res, out = learn(tmp_path, record(name))
    assert res["status"] == "learned", res["reason"]
    prog = (out / "program.s").read_text()
    assert has in prog
    words = K.assemble(prog, CLK)
    assert len(words) <= limit, len(words)
    rng = random.Random(13)
    for trial in range(4):
        msgs = [[rng.randrange(256) for _ in range(nbytes)] for _ in range(nmsg)]
        end = cyc * len(msgs) + 200
        assert same_wave(run(src, msgs, pads, end), run(words, msgs, pads, end), 0), (name, msgs)
