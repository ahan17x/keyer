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


# ---------------------------------------------------------------- family: data clocked by a second pin

def _synth(name):
    return open(os.path.join(HERE, "learn_cases", "synth", name + ".s")).read()


CLOCKED = {
    #  name:    (source file,  pads,         bytes, messages back to back, cycles for one message, cycles after the last)
    "lrck":     ("lrck",       [18, 19, 20], 2, 4, 512, 2700),
    "freeclk":  ("freeclk",    [18, 19, 20], 2, 3, 840, 700),
    "preclk":   ("preclk",     [0, 1],       2, 2, 1740, 600),
    "bus4":     ("bus4",       [0, 1, 2, 3], 2, 2, 4200, 200),
    "ckdat":    ("ckdat",      [0, 1, 2],    3, 2, 1064, 200),
    "diffpair": ("diffpair",   [2, 3],       2, 3, 1056, 200),
    "twowire":  ("twowire",    [4, 5],       3, 2, 13320, 200),
    "fck5s":    ("fck5s",      [18, 19, 20], 2, 3, 240, 200),
    "fck6w32":  ("fck6w32",    [18, 19, 20], 4, 2, 484, 200),
    "fck8w32":  ("fck8w32",    [18, 19, 20], 4, 2, 662, 200),
    "fck12w16": ("fck12w16",   [0, 1, 2],    2, 3, 580, 200),
    "fck14w32": ("fck14w32",   [18, 19, 20], 4, 2, 1102, 200),
    "tap":      ("tap",        [18, 19, 20], 2, 3, 960, 600),
    "xy":       ("xy",         [18, 19, 20, 21], 4, 3, 800, 3400),
    "lj24":     ("lj24",       [18, 19, 20], 6, 2, 1792, 7400),
    "latch":    ("latch",      [18, 19, 20], 3, 3, 640, 300),
    "csbyte":   ("csbyte",     [18, 19, 20], 4, 3, 860, 300),
    "dual":     ("dual",       [18, 19, 20, 21], 3, 3, 330, 300),
    "w32m3":    ("w32m3",      [18, 19, 20], 4, 3, 800, 300),
    "nine":     ("nine",       [18, 19, 20], 3, 3, 760, 300),
    "wsalt":    ("wsalt",      [18, 19, 20], 4, 3, 870, 300),
    "hdr":      ("hdr",        [18, 19, 20], 2, 3, 720, 300),
    "twi":      ("twi",        [0, 1], 3, 3, 960, 300),
    "freeclk2": ("freeclk2",   [18, 19, 20], 1, 4, 338, 620),
    "tdm4":     ("tdm4",       [18, 19, 20], 1, 5, 192, 2700),
    "ddr":      ("ddr",        [18, 19, 20], 2, 3, 350, 300),
}
EXACT = ["ckdat", "diffpair", "fck5s", "fck6w32", "fck8w32", "fck12w16", "fck14w32", "freeclk", "preclk", "tap", "latch", "csbyte", "dual",
         "w32m3", "nine", "wsalt", "hdr", "twi", "ddr", "freeclk2"]


def record_clocked(name, seed=1, shuffle=False):
    """record() for a speaker of the table above; lines that never stop are
    recorded for some time after the message, as the rig's run would."""
    f, pads, nbytes, nmsg, cyc, tail = CLOCKED[name]
    SPEAKERS[name] = (_synth(f), pads, nbytes, nmsg, cyc + tail)
    try:
        return record(name, seed, shuffle)
    finally:
        del SPEAKERS[name]


@pytest.mark.parametrize("name", sorted(CLOCKED))
def test_clocked_speakers_are_learned(tmp_path, name):
    f, pads, nbytes, nmsg, cyc, tail = CLOCKED[name]
    res, out = learn(tmp_path, record_clocked(name))
    assert res["status"] == "learned", res["reason"]
    words = K.assemble((out / "program.s").read_text(), CLK)
    assert len(words) <= 256
    rng = random.Random(7)
    for trial in range(6):
        msgs = [[rng.randrange(256) for _ in range(nbytes)] for _ in range(nmsg if trial % 2 else 1)]
        end = cyc * len(msgs) + tail
        want = run(_synth(f), msgs, pads, end)
        got = run(words, msgs, pads, end)
        assert any(want)
        assert same_wave(want, got, 0 if name in EXACT else 2), (name, msgs)


@pytest.mark.parametrize("name", ["lrck", "freeclk"])
def test_lines_that_never_stop_go_to_the_second_thread(tmp_path, name):
    res, out = learn(tmp_path, record_clocked(name))
    assert res["status"] == "learned", res["reason"]
    text = (out / "description.md").read_text()
    assert "never stops and does not depend on the message" in text and "second thread" in text
    prog = (out / "program.s").read_text()
    assert "start" in prog and "t1loop" in prog


def test_a_late_message_stays_in_step_with_the_free_clock(tmp_path):
    """The claim of the description: with no message waiting the first
    thread looks for one once per clock period, so a message that comes
    late is sent at the same place of the clock as one that waited."""
    f, pads, nbytes, nmsg, cyc, tail = CLOCKED["freeclk"]
    res, out = learn(tmp_path, record_clocked("freeclk"))
    assert res["status"] == "learned", res["reason"]
    words = K.assemble((out / "program.s").read_text(), CLK)
    import keyersim
    for late in (1500, 1507, 1522, 1543):
        m = keyersim.Machine()
        m.load(words)
        m.ext_uio = 0xFF
        m.host_run(0, True)
        while m.cycle < 3000:
            if m.cycle == late:
                m.host_inbox_push(0, 0xFF)
                m.host_inbox_push(0, 0xFF)
            m.step()
        clk, sel, dat = K.pad_edges(m.pin_events, pads, 3000)
        first = next(t for t, v in dat if v == 1)       # the first data bit, a 1
        assert late < first < late + 300
        # where on the clock: as for a message that waits (data changes 5 cycles after a falling edge)
        fall = max(t for t, v in clk if v == 0 and t <= first)
        assert first - fall == 5, (late, first, fall)


def test_a_clock_that_stops_is_not_taken_as_running_free(tmp_path):
    d = record_clocked("preclk")
    case_path = tmp_path / "r.json"
    case_path.write_text(json.dumps(d))
    case = K.load(str(case_path))
    assert K.free_running(case, case["recs"]) == {}
    d = record_clocked("freeclk")
    case_path.write_text(json.dumps(d))
    case = K.load(str(case_path))
    assert sorted(K.free_running(case, case["recs"])) == [0]


@pytest.mark.parametrize("name", ["lrck", "freeclk"])
def test_shuffled_labels_are_not_learned_clocked(tmp_path, name):
    res, out = learn(tmp_path, record_clocked(name, shuffle=True))
    assert res["status"] == "declined", name


@pytest.mark.parametrize("name", ["bus4", "ckdat", "diffpair"])
def test_pins_that_change_together_are_written_together(tmp_path, name):
    res, out = learn(tmp_path, record_clocked(name))
    assert res["status"] == "learned", res["reason"]
    assert "one write of the whole port" in (out / "description.md").read_text()
    assert "outb r7" in (out / "program.s").read_text()


def test_port_write_only_where_the_other_pins_are_known():
    """One write of the port sets every uio pin: it is used only where the
    pins that do not change are at a level known without the message."""
    c = lambda t, ch, v: dict(t=t, ch=ch, w="c", v=v, site=None, dsite=None, extra=0)
    site = K.Site("L", 2, 0)
    site.unit = object()
    lv = lambda t, ch: dict(t=t, ch=ch, w="L", v=None, site=site, dsite=None, extra=0)
    pads = [0, 1, 2]
    # clock and select fall together while the data pin is at its idle level, to which it returns
    assert sorted(K.port_groups([c(10, 0, 0), c(10, 1, 0), lv(20, 2), c(30, 2, 1)], pads, [1, 1, 1], 0)) == [0]
    # ... but not if a message leaves the data pin at its last bit: the next message would find it there
    assert K.port_groups([c(10, 0, 0), c(10, 1, 0), lv(20, 2)], pads, [1, 1, 1], 0) == {}
    # ... and again while the data pin holds a bit: not known, so no port write
    ev = [lv(10, 2), c(20, 0, 0), c(20, 1, 0)]
    assert K.port_groups(ev, pads, [1, 1, 1], 0) == {}
    # a pin outside the port cannot be written with it
    assert K.port_groups([c(10, 0, 0), c(10, 1, 0)], [0, 18], [1, 0], 0) == {}
    # a second message finds a pin where the first left it, not where it was at the start
    ev = [c(10, 0, 0), c(10, 1, 0), c(30, 0, 1), c(30, 1, 1), c(40, 2, 0)]
    assert K.port_groups(ev, pads, [1, 1, 1], 0) == {}
    # what is done once, before the first message, has no second time
    assert sorted(K.port_groups(ev, pads, [1, 1, 1], 2)) == [0]


def test_writing_together_does_not_make_a_program_late(tmp_path):
    """Putting the port's byte together takes slots; where the wave leaves
    none before its first change the pins are written one after the other,
    on time."""
    f, pads, nbytes, nmsg, cyc, tail = CLOCKED["twowire"]
    res, out = learn(tmp_path, record_clocked("twowire"))
    assert res["status"] == "learned", res["reason"]
    assert "later after reset" not in (out / "description.md").read_text()


def _read_think(edges):
    """The frames of the made-up speaker `think` as a receiver reads them:
    the data line at every rising clock edge."""
    ck, dat = edges

    def level(t):
        v = 0
        for x in dat:
            if x[0] > t:
                break
            v = x[1]
        return v

    return [level(t) for t, v in ck if v == 1]


def test_a_pause_of_changing_length_after_a_fixed_beginning(tmp_path):
    """The speaker `think` sends clock pulses once, then takes a time that
    depends on the data before each frame (it works out its CRC in a loop
    with a branch). The recordings agree change for change up to the
    pause and are laid on each other after it."""
    SPEAKERS["think"] = (_synth("think"), [18, 19], 2, 3, 2400)
    try:
        d = record("think")
        res, out = learn(tmp_path, d)
        assert res["status"] == "learned", res["reason"]
        text = (out / "description.md").read_text()
        assert "does not always take the same time" in text and "CRC" in text
        words = K.assemble((out / "program.s").read_text(), CLK)
        rng = random.Random(5)
        for trial in range(4):
            msgs = [[rng.randrange(256) for _ in range(2)] for _ in range(3 if trial % 2 else 1)]
            end = 2400 * len(msgs)
            want = _read_think(run(_synth("think"), msgs, [18, 19], end))
            got = _read_think(run(words, msgs, [18, 19], end))
            assert len(want) == 8 + 26 * len(msgs) and got == want, msgs
        res, out = learn(tmp_path, record("think", shuffle=True), sub="shuffled")
        assert res["status"] == "declined"
    finally:
        del SPEAKERS["think"]


def test_pause_inside_needs_a_common_beginning():
    r = lambda edges: type("R", (), dict(edges=edges, msgs=[[0]], complete=True, end=1000, init=[0, 0]))()
    same = [(10, 1), (20, 0), (30, 1), (40, 0)]
    a = r([same, [(100, 1), (130, 0)]])
    b = r([same, [(108, 1), (138, 0)]])
    assert K.pause_inside([a, b]) == (4, [100, 108])
    # nothing in common before the first difference: that is the plain late start, handled elsewhere
    c = r([[], [(100, 1), (130, 0)]])
    e = r([[], [(108, 1), (138, 0)]])
    assert K.pause_inside([c, e]) is None
    # a different pin goes first: not the same wave moved
    f = r([same + [(104, 1)], [(130, 0)]])
    assert K.pause_inside([a, f]) is None


def test_two_data_lines_and_an_idle_frame(tmp_path):
    """The speaker `xy`: a clock that never stops, two data lines sending
    a word each at the same time, an idle frame when no message waits. The
    register of the first byte's stream serves the second byte, and the
    work before a frame is kept to the room the frame before leaves."""
    res, out = learn(tmp_path, record_clocked("xy"))
    assert res["status"] == "learned", res["reason"]
    assert "never stops" in (out / "description.md").read_text()
    res, out = learn(tmp_path, record_clocked("xy", shuffle=True), sub="shuffled")
    assert res["status"] == "declined"


def test_quiet_time_looks_past_an_idle_pattern():
    r = lambda edges: type("R", (), dict(edges=edges))()
    # a message (changes at 10..50), then the same idle pulse every 100 cycles
    idle = [(t, v) for k in range(1, 6) for t, v in ((100 * k, 1), (100 * k + 20, 0))]
    msg = [(10, 1), (30, 0), (50, 1), (70, 0)]
    assert K.quiet_time(r([msg + idle]), [0]) <= 120
    # no idle pattern: the last change
    assert K.quiet_time(r([msg]), [0]) == 70
    # one repeat only is no pattern
    assert K.quiet_time(r([msg + idle[:3]]), [0]) == 200


@pytest.mark.parametrize("name", ["latch", "csbyte"])
def test_a_first_message_right_behind_the_start(tmp_path, name):
    """Where the first message follows what the device does once at the
    start so closely that a loop's set-up does not fit before its first
    change, the loop's first round is written out straight, and the
    program is on time (not declared late)."""
    res, out = learn(tmp_path, record_clocked(name))
    assert res["status"] == "learned", res["reason"]
    assert "later after reset" not in (out / "description.md").read_text()


def test_peel_lead_marks_the_first_loop_only():
    w = lambda t: dict(k="w", t=t, text="set 18", words=1)
    f = dict(k="f", text="pop r0", slots=1, words=1)
    inner = dict(k="loop", n=7, period=20, body=[w(10)], sig=None)
    outer = dict(k="loop", n=3, period=200, body=[inner, w(150)], sig=None)
    later = dict(k="loop", n=4, period=20, body=[w(700)], sig=None)
    nodes = [f, outer, later]
    assert K.peel_lead(nodes) and outer.get("peel_first") and not inner.get("peel_first")
    assert K.peel_lead(nodes) and inner.get("peel_first") and not later.get("peel_first")
    assert not K.peel_lead(nodes) and not later.get("peel_first")
    assert not K.peel_lead([w(5), later])


def test_a_late_message_stays_in_step_with_another_free_clock(tmp_path):
    """The same claim on the speaker `freeclk2` (another clock period, one
    byte, an enable line): wherever in the clock period the message comes,
    its first bit sits where that of a message that waited sits."""
    f, pads, nbytes, nmsg, cyc, tail = CLOCKED["freeclk2"]
    res, out = learn(tmp_path, record_clocked("freeclk2"))
    assert res["status"] == "learned", res["reason"]
    assert "second thread" in (out / "description.md").read_text()
    words = K.assemble((out / "program.s").read_text(), CLK)
    import keyersim
    where = []
    for late in (0, 1500, 1507, 1519, 1533, 1548):
        m = keyersim.Machine()
        m.load(words)
        m.ext_uio = 0xFF
        if not late:
            m.host_inbox_push(0, 0xFF)
        m.host_run(0, True)
        while m.cycle < 3000:
            if late and m.cycle == late:
                m.host_inbox_push(0, 0xFF)
            m.step()
        clk, en, dat = K.pad_edges(m.pin_events, pads, 3000)
        first = next(t for t, v in dat if v == 1)       # the first data bit, a 1
        assert late < first < late + 200
        fall = max(t for t, v in clk if v == 0 and t <= first)
        where.append(first - fall)
    assert len(set(where)) == 1, where



def test_a_frame_sync_that_starts_out_of_step_and_slots(tmp_path):
    """The speaker `tdm4`: a bit clock and a frame sync that never stop,
    the frame sync's first pulse not yet in step with the later ones (the
    device starts it before its bit timer runs); a message of one byte
    goes into whichever of the four slots comes next. Both lines go to
    the second thread, the first pulse written once; the first thread
    looks for a message once a slot."""
    res, out = learn(tmp_path, record_clocked("tdm4"))
    assert res["status"] == "learned", res["reason"]
    text = (out / "description.md").read_text()
    assert "after 2 change(s) at the start" in text and "second thread" in text
    res, out = learn(tmp_path, record_clocked("tdm4", shuffle=True), sub="shuffled")
    assert res["status"] == "declined"


def test_free_running_allows_a_start_out_of_step():
    R = lambda edges, end: type("R", (), dict(edges=edges, msgs=[[0]], complete=True, end=end, init=[0, 0, 0]))()
    clk = [(11 + 12 * i, 1 - i % 2) for i in range(160)]
    sync = [(14, 1), (216, 0)] + [(794 + 768 * k + d, v) for k in range(2) for d, v in ((0, 1), (190, 0))]
    data = [(66, 1), (114, 0)]
    case = dict(pads=[18, 19, 20])
    free = K.free_running(case, [R([clk, sync, data], 1930), R([clk, sync, [(90, 1), (138, 0)]], 1930)])
    assert sorted(free) == [0]                      # two periods of the sync are not enough to call it periodic
    sync += [(794 + 768 * 2, 1), (794 + 768 * 2 + 190, 0)]
    clk = [(11 + 12 * i, 1 - i % 2) for i in range(230)]
    free = K.free_running(case, [R([clk, sync, data], 2770), R([clk, sync, [(90, 1), (138, 0)]], 2770)])
    assert sorted(free) == [0, 1]
    assert free[1]["pre"] == [(14, 1), (216, 0)] and free[1]["period"] == 768 and free[0]["pre"] == []
    # the second thread's writes: one pin every 2 cycles, on its own cycles
    once, body, Pt = K.free_nodes(case, free, [0, 0, 0], False)
    ts = [n["t"] for n in once if n["k"] == "w"] + [n["t"] for n in body]
    assert all(t % 2 == 1 for t in ts) and all(b - a >= 2 for a, b in zip(ts, ts[1:]))
    assert Pt == 768
