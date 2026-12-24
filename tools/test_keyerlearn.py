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


# ---------------------------------------------------------------- family: frame structure with parity, checksum and CRC search

SYNTH_DIR = os.path.join(HERE, "learn_cases", "synth")
F5_CASES = {
    #  name:    (pads,      message bytes (values each may take), messages back to back, cycles a message, clock, words of the description)
    "crc24":    ([0, 1, 2], [256] * 5, 2, 7000, 12_000_000, ["24-bit CRC", "polynomial 0x864CFB", "start value 0xB704CE"]),
    "crc24f":   ([19],      [256] * 6, 2, 5600, 60_000_000, ["24-bit CRC", "polynomial 0x800063"]),
    "crc32":    ([18],      [256] * 4, 2, 62000, 12_000_000, ["32-bit CRC", "polynomial 0x4C11DB7", "each taken LSB first"]),
    "crc32m":   ([22],      [256] * 3, 2, 47000, 12_000_000, ["32-bit CRC", "polynomial 0x4C11DB7", "each taken MSB first"]),
    "crc5":     ([18, 19],  [128, 16], 2, 1500, 12_000_000, ["5-bit CRC", "polynomial 0x5"]),
    "crc7":     ([20, 21],  [64, 256, 256, 256], 2, 4600, 12_000_000, ["7-bit CRC", "polynomial 0x9"]),
    "crcrev":   ([1, 2, 3], [256] * 3, 2, 4200, 12_000_000, ["16-bit CRC", "polynomial 0x8005", "each taken LSB first"]),
    "linlike":  ([18],      [64, 256, 256], 2, 50500, 12_000_000, ["parity", "carry out of 8 bits added back", "bytes as sent"]),
    "sum2c":    ([4, 5, 6], [128, 256, 256], 2, 1600, 12_000_000, ["parity", "bytes as sent", "modulo 256"]),
    "fletch":   ([20],      [256] * 5, 2, 27000, 12_000_000, ["two check bytes", "modulo 255", "running sums"]),
    "fletch8":  ([18, 19],  [256] * 4, 2, 2700, 12_000_000, ["two check bytes", "modulo 256"]),
    "nibsum":   ([20],      [16, 256, 256], 2, 52500, 12_000_000, ["sum, modulo 16", "half bytes"]),
    "rowcol":   ([21],      [256] * 3, 2, 23000, 12_000_000, ["parity", "XOR of the half bytes", "column parities"]),
    "evenodd":  ([18, 19, 20], [256] * 3, 2, 1800, 12_000_000, ["over the even bits"]),
    "gray":     ([21, 22],  [16, 256], 2, 1300, 12_000_000, ["XOR of two message bits", "Gray code"]),
}


def f5_words(name, clk):
    return K.assemble(open(os.path.join(SYNTH_DIR, name + ".s")).read(), clk)


def f5_run(words, msgs, pads, cycles):
    return K.pad_edges(K.simulate(words, [b for m in msgs for b in m], cycles), pads, cycles)


def f5_record(name, seed=1, shuffle=False):
    """The rig's training set for a made-up speaker of tools/learn_cases/synth."""
    pads, ranges, nmsg, cyc, clk, _ = F5_CASES[name]
    words = f5_words(name, clk)
    rng = random.Random(seed)
    rnd = lambda: [rng.randrange(n) for n in ranges]
    base = rnd()
    lists = [[base]]
    for i, n in enumerate(ranges):
        for b in range(8):
            if base[i] ^ (1 << b) < n:
                m = list(base)
                m[i] ^= 1 << b
                lists.append([m])
    lists += [[rnd()] for _ in range(16)]
    nsingle = len(lists)
    lists += [[rnd() for _ in range(nmsg)] for _ in range(4)]
    recs = []
    for msgs in lists:
        run_end = cyc * len(msgs) + 2000
        edges = f5_run(words, msgs, pads, run_end)
        last = max([e[-1][0] for e in edges if e] or [0])
        end = last + 4095 * ((run_end - last) // 4095)
        recs.append(dict(messages=msgs, end=end, windows=[],
                         edges=[[[-1, 1 if p < 8 else 0]] + [[t, v] for t, v in e] for p, e in zip(pads, edges)]))
    if shuffle:
        labels = [r["messages"] for r in recs[:nsingle]]
        for k in range(nsingle):
            recs[k]["messages"] = labels[(k + 1) % nsingle]
    return dict(format=1, case=0, clock_hz=clk, pullups_on_uio=True, channels=[dict(pad=p) for p in pads],
                message_bytes=len(ranges), recordings=recs)


@pytest.mark.parametrize("name", sorted(F5_CASES))
def test_f5_check_fields_are_learned_and_spoken(tmp_path, name):
    pads, ranges, nmsg, cyc, clk, said = F5_CASES[name]
    res, out = learn(tmp_path, f5_record(name))
    assert res["status"] == "learned", res["reason"]
    text = (out / "description.md").read_text()
    for w in said:
        assert w in text, (w, text)
    words = K.assemble((out / "program.s").read_text(), clk)
    assert len(words) <= 256
    speaker = f5_words(name, clk)
    rng = random.Random(77)
    for trial in range(8):
        msgs = [[rng.randrange(n) for n in ranges] for _ in range(nmsg if trial % 2 else 1)]
        end = cyc * len(msgs) + 2000
        want = f5_run(speaker, msgs, pads, end)
        assert any(want), "the speaker made no change"
        assert same_wave(want, f5_run(words, msgs, pads, end)), (name, msgs)
        # the changed-message control: one bit of one message changed is another wave
        i = rng.randrange(len(ranges))
        b = rng.randrange(ranges[i].bit_length() - 1)
        other = [list(m) for m in msgs]
        other[0][i] ^= 1 << b
        assert not same_wave(want, f5_run(words, other, pads, end)), (name, msgs, i, b)


@pytest.mark.parametrize("name", ["crc24", "linlike", "rowcol", "fletch"])
def test_f5_shuffled_labels_are_declined_quickly(tmp_path, name):
    import time
    t0 = time.time()
    res, out = learn(tmp_path, f5_record(name, shuffle=True))
    assert time.time() - t0 < 30
    assert res["status"] == "declined" and res["reason"]


def _f5_rows(f, w, msgs, aff, ev=50, order=None):
    rows = []
    for r, bit in enumerate(order or range(w)):
        vec = sum(((f(m) >> bit) & 1) << k for k, m in enumerate(msgs))
        e = aff.solve(vec)
        site = K.Site("L", e, vec)
        site.ev = ev + r
        rows.append(dict(key=None, sites=[site], vec=vec, mask=None if e is None else e >> 1))
    return rows


def test_f5_wide_crc_code_is_the_crc_and_takes_the_same_time():
    """The generated step of a CRC kept in two registers, run on the chip's
    simulator: it computes CRC-32 and CRC-24, with the polynomial in
    registers or as immediates, in a number of slots that does not depend
    on the data."""
    import keyersim

    def reflect(x, w):
        return int(("{:0%db}" % w).format(x)[::-1], 2)

    def crc(data, w, poly):
        v = 0
        for byte in data:
            v ^= byte
            for _ in range(8):
                v = (v >> 1) ^ (poly if v & 1 else 0)
        return v

    rng = random.Random(3)
    for w, usual in ((32, 0x04C11DB7), (24, 0x864CFB), (17, 0x1002D), (32, 0x000000AF)):
        poly = reflect(usual & ((1 << w) - 1), w)
        for quick in (True, False):
            fd = dict(poly=poly, hreg="r5", plreg="r3", phreg="r2",
                      more_regs=[("hreg", ""), ("plreg", ""), ("phreg", "")] if quick else [("hreg", "")])
            step = K._wide_step(fd, "r4")
            src = ["ldw r3, %d" % (poly & 0xFFFF), "ldw r2, %d" % (poly >> 16), "ldi r4, 0", "ldi r5, 0"]
            data = [rng.randrange(256) for _ in range(2)]
            for byte in data:
                src += ["ldi r7, %d" % byte, "xor r4, r7"] + step * 8
            src.append("halt")
            words = K.assemble("\n".join(src), 12_000_000)
            m = keyersim.Machine()
            m.load(words)
            m.host_run(0, True)
            n = 0
            while m.threads[0].running and n < 10000:
                m.step()
                n += 1
            want = crc(data, w, poly)
            assert (m.threads[0].regs[4], m.threads[0].regs[5]) == (want & 0xFFFF, want >> 16), (w, quick)
            assert len(step) <= (8 if quick else 16)


def test_f5_small_and_turned_crcs_are_found():
    """CRCs of 3 to 7 bits, sent either way round or inverted."""
    def crc(data, w, poly, init):
        v = init
        for byte in data:
            for j in range(7, -1, -1):
                top = ((v >> (w - 1)) ^ (byte >> j)) & 1
                v = ((v << 1) & ((1 << w) - 1)) ^ (poly if top else 0)
        return v

    rng = random.Random(12)
    msgs = [[rng.randrange(256) for _ in range(3)] for _ in range(44)]
    aff = K.Affine(msgs)
    for w, poly, init, xor, order in ((3, 0x3, 0, 0, None), (4, 0x3, 0xF, 0, None), (5, 0x15, 0, 0x1F, None),
                                      (6, 0x27, 0x3F, 0, "rev"), (7, 0x09, 0, 0, None), (7, 0x65, 0x7F, 0x7F, "rev")):
        f = lambda m: crc(m, w, poly, init) ^ xor
        bits = list(range(w - 1, -1, -1)) if order is None else list(range(w))
        fd = K.h_crc(_f5_rows(f, w, msgs, aff, order=bits), msgs, aff, [], 3)
        assert fd is not None and fd["kind"] == "crc", (w, poly)
        assert "polynomial 0x%X" % poly in fd["text"], fd["text"]
        for m in ([1, 2, 3], [200, 0, 255], [0, 0, 0]):
            got, want = fd["value"](m), f(m)
            assert all(((got >> fd["bits"][r]) & 1) == ((want >> bits[r]) & 1) for r in range(w)), (w, poly, m)


def test_f5_sum_pairs_and_piece_xors_are_told_apart():
    rng = random.Random(21)
    base = [rng.randrange(256) for _ in range(4)]
    msgs = [base] + [[b ^ (1 << j) if i == k else b for k, b in enumerate(base)] for i in range(4) for j in range(8)]
    msgs += [[rng.randrange(256) for _ in range(4)] for _ in range(16)]
    aff = K.Affine(msgs)

    def fletcher(mod):
        def f(m):
            a = b = 0
            for x in m[1:]:
                a = (a + x) % mod
                b = (b + a) % mod
            return a | b << 8
        return f

    for mod in (255, 256):
        fd = K.explain_one(_f5_rows(fletcher(mod), 16, msgs, aff), msgs, aff, [], 4)
        assert fd is not None and "two check bytes over message bytes 1 to 3" in fd["text"] and "modulo %d" % mod in fd["text"]
        assert fd["value"]([9, 250, 251, 252]) == fletcher(mod)([9, 250, 251, 252])
    # the pair sent the other way round, and the second sum first
    f = fletcher(256)
    fd = K.explain_one(_f5_rows(lambda m: (f(m) >> 8) | (f(m) & 255) << 8, 16, msgs, aff), msgs, aff, [], 4)
    assert fd is not None and "sum of sums is sent first" in fd["text"]
    # column parities of half bytes; one parity over the even and one over the odd bits
    cols = lambda m: (m[0] ^ m[0] >> 4 ^ m[2] ^ m[2] >> 4) & 15
    fd = K.explain_one(_f5_rows(cols, 4, msgs, aff), msgs, aff, [], 4)
    assert fd["kind"] == "xor" and "half bytes of message bytes 0, 2" in fd["text"] and fd["value"]([0x12, 0xFF, 0x48, 0]) == 0xF
    x = lambda m: m[1] ^ m[3]
    eo = lambda m: ((x(m) ^ x(m) >> 2 ^ x(m) >> 4 ^ x(m) >> 6) & 3)
    fd = K.explain_one(_f5_rows(eo, 2, msgs, aff), msgs, aff, [], 4)
    assert fd["kind"] == "xor" and "over the even bits" in fd["text"]
    # neither is found in a product of bytes
    assert K.explain_one(_f5_rows(lambda m: (m[0] * m[1]) & 0xFFFF, 16, msgs, aff), msgs, aff, [], 4) is None


def test_f5_a_field_is_checked_on_every_recording():
    """A sum that holds for the first message and its one-bit flips but not
    for one random message is not a field."""
    rng = random.Random(6)
    base = [rng.randrange(256) for _ in range(3)]
    msgs = [base] + [[b ^ (1 << j) if i == k else b for k, b in enumerate(base)] for i in range(3) for j in range(8)]
    msgs += [[rng.randrange(256) for _ in range(3)] for _ in range(16)]
    aff = K.Affine(msgs)
    good = lambda m: (m[0] + m[1] + m[2]) & 255
    assert K.explain_one(_f5_rows(good, 8, msgs, aff), msgs, aff, [], 3)["kind"] == "sum"
    odd = msgs[-1]
    bad = lambda m: good(m) ^ (0x10 if m == odd else 0)
    assert K.explain_one(_f5_rows(bad, 8, msgs, aff), msgs, aff, [], 3) is None


def test_f5_bits_that_never_varied_are_named(tmp_path):
    """A message bit that never changed on its own in training: the
    description says that its effect, and whether a check field covers it,
    is not known."""
    rec = f5_record("crc7")
    for r in rec["recordings"]:
        for m in r["messages"]:
            m[1] &= 0x7F
    rec["recordings"] = [r for k, r in enumerate(rec["recordings"]) if k == 0 or r["messages"] != rec["recordings"][0]["messages"]]
    pads, ranges, nmsg, cyc, clk, _ = F5_CASES["crc7"]
    speaker = f5_words("crc7", clk)
    for r in rec["recordings"]:
        end = cyc * len(r["messages"]) + 2000
        edges = f5_run(speaker, r["messages"], pads, end)
        r["edges"] = [[[-1, 0]] + [[t, v] for t, v in e] for e in edges]
        r["end"] = max(e[-1][0] for e in edges if e)
    res, out = learn(tmp_path, rec)
    assert res["status"] == "learned", res["reason"]
    text = (out / "description.md").read_text()
    assert "byte 1 bit 7" in text and "cannot be told from the recordings" in text


@pytest.mark.parametrize("name", ["crc24", "crc32m", "crc32"])
def test_f5_wide_crc_byte_by_byte_and_without_polynomial_registers(tmp_path, monkeypatch, name):
    """The other way to compute a wide CRC (a byte at a time when it is
    taken from the inbox, the polynomial as immediates) speaks the same."""
    pads, ranges, nmsg, cyc, clk, _ = F5_CASES[name]
    real = K.attempts
    monkeypatch.setattr(K, "attempts", lambda snaps=(0, 2): [o for o in real(snaps) if o["alt"]])
    res, out = learn(tmp_path, f5_record(name))
    assert res["status"] == "learned", res["reason"]
    prog = (out / "program.s").read_text()
    assert "sbc r7, r7" in prog and not re.search(r"\band\s+r7, r\d", prog)
    words = K.assemble(prog, clk)
    speaker = f5_words(name, clk)
    rng = random.Random(41)
    for trial in range(4):
        msgs = [[rng.randrange(n) for n in ranges] for _ in range(nmsg if trial % 2 else 1)]
        end = cyc * len(msgs) + 2000
        assert same_wave(f5_run(speaker, msgs, pads, end), f5_run(words, msgs, pads, end)), (name, msgs)


def test_f5_loose_reading_only_after_the_others():
    """A CRC-8 followed by a parity bit is read as those two, not as one
    XOR of shifted bytes; rows that are no XOR of message bits are not
    explained at all."""
    def crc8(data):
        c = 0
        for b in data:
            c ^= b
            for _ in range(8):
                c = ((c << 1) ^ 0x07) & 0xFF if c & 0x80 else (c << 1) & 0xFF
        return c

    rng = random.Random(2)
    base = [rng.randrange(256) for _ in range(3)]
    msgs = [base] + [[b ^ (1 << j) if i == k else b for k, b in enumerate(base)] for i in range(3) for j in range(8)]
    msgs += [[rng.randrange(256) for _ in range(3)] for _ in range(16)]
    aff = K.Affine(msgs)
    par = lambda m: bin(m[0] ^ m[1] ^ m[2]).count("1") & 1
    rows = _f5_rows(crc8, 8, msgs, aff, order=range(7, -1, -1)) + _f5_rows(par, 1, msgs, aff, ev=58)
    got = K.explain(rows, msgs, aff, [], 3) or K.explain(rows, msgs, aff, [], 3, 0, True)
    assert [fd["kind"] for fd, _ in got] == ["crc", "parity"]
    gray = lambda m: (m[1] ^ m[1] >> 1) & 0x7F
    assert K.explain(_f5_rows(gray, 7, msgs, aff), msgs, aff, [], 3) is None
    got = K.explain(_f5_rows(gray, 7, msgs, aff), msgs, aff, [], 3, 0, True)
    assert len(got) == 1 and "Gray code" in got[0][0]["text"] and got[0][0]["value"]([0, 0xB4, 0]) == (0xB4 ^ 0x5A) & 0x7F
    assert K.explain(_f5_rows(lambda m: (m[0] * 3 + m[1]) & 255, 8, msgs, aff), msgs, aff, [], 3, 0, True) is None


# ---------------------------------------------------------------- family f1: asynchronous serial, and a source on its own clock

F1_CASES_DIR = os.path.join(HERE, "learn_cases")
F1_SPEAKERS = ["synth_ser7e2", "synth_ser9", "synth_serinv", "synth_serbrk", "synth_ser15", "synth_serfast8",
               "synth_serpack", "synth_serfastpar"]


def f1_case(name):
    """A made-up speaker of tools/learn_cases (its case file and its firmware)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, os.path.join(F1_CASES_DIR, name + ".py"))
    c = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(c)
    c.words = K.assemble(open(os.path.join(F1_CASES_DIR, "synth", c.FW)).read(), c.CLK_HZ)
    c.values = [sorted(v) for v in c.MESSAGE]
    return c


def f1_run(words, msgs, c, cycles):
    return K.pad_edges(K.simulate(words, [b for m in msgs for b in m], cycles), c.TX, cycles)


def f1_record(c, seed=1, shuffle=False):
    """The rig's training set (docs/LEARN.md section 5) for a case file's speaker."""
    rng = random.Random(seed)
    rnd = lambda: [rng.choice(v) for v in c.values]
    base = rnd()
    lists = [[base]]
    for i, vals in enumerate(c.values):
        for b in range(8):
            if base[i] ^ (1 << b) in vals:
                lists.append([base[:i] + [base[i] ^ (1 << b)] + base[i + 1:]])
    lists += [[rnd()] for _ in range(16)]
    nsingle = len(lists)
    lists += [[rnd() for _ in range(c.N)] for _ in range(4)]
    recs = []
    for msgs in lists:
        run_end = int(c.cycles(msgs, c.CLK_HZ))
        edges = f1_run(c.words, msgs, c, run_end)
        last = max([e[-1][0] for e in edges if e] or [0])
        recs.append(dict(messages=msgs, end=last + 4095 * ((run_end - last) // 4095), windows=[],
                         edges=[[[-1, 1 if p < 8 else 0]] + [[t, v] for t, v in e] for p, e in zip(c.TX, edges)]))
    if shuffle:
        labels = [r["messages"] for r in recs[:nsingle]]
        for k in range(nsingle):
            recs[k]["messages"] = labels[(k + 1) % nsingle]
    return dict(format=1, case=0, clock_hz=c.CLK_HZ, pullups_on_uio=True, channels=[dict(pad=p) for p in c.TX],
                message_bytes=len(c.values), recordings=recs)


@pytest.mark.parametrize("name", F1_SPEAKERS)
def test_f1_serial_speakers_are_learned(tmp_path, name):
    """Start and stop bits around 7, 8 or 9 data bits, parity, an inverted
    line that idles low, a break before the frame, fifteen characters with
    a gap that is no whole number of bits, values packed across characters,
    the fastest loop: the learned program makes the speaker's wave for
    messages neither has seen, to the cycle."""
    c = f1_case(name)
    res, out = learn(tmp_path, f1_record(c))
    assert res["status"] == "learned", res["reason"]
    words = K.assemble((out / "program.s").read_text(), c.CLK_HZ)
    assert len(words) <= 256
    rng = random.Random(77)
    for trial in range(6):
        msgs = [[rng.choice(v) for v in c.values] for _ in range(c.N if trial % 2 else 1)]
        end = int(c.cycles(msgs, c.CLK_HZ))
        want, got = f1_run(c.words, msgs, c, end), f1_run(words, msgs, c, end)
        assert any(want), "the speaker made no change"
        assert same_wave(want, got, tol=0), (name, msgs)


@pytest.mark.parametrize("name", ["synth_ser7e2", "synth_serinv", "synth_serbrk"])
def test_f1_shuffled_labels_are_not_learned(tmp_path, name):
    c = f1_case(name)
    res, out = learn(tmp_path, f1_record(c, shuffle=True))
    if res["status"] == "declined":
        assert res["reason"]
        return
    words = K.assemble((out / "program.s").read_text(), c.CLK_HZ)
    rng = random.Random(5)
    bad = 0
    for _ in range(8):
        msgs = [[rng.choice(v) for v in c.values]]
        end = int(c.cycles(msgs, c.CLK_HZ))
        bad += not same_wave(f1_run(c.words, msgs, c, end), f1_run(words, msgs, c, end))
    assert bad >= 7


def test_f1_a_long_frame_is_one_loop_over_its_characters(tmp_path):
    """Fifteen characters are one loop of fourteen and the last one, not
    fifteen copies: the pieces compress() leaves are put together."""
    c = f1_case("synth_ser15")
    res, out = learn(tmp_path, f1_record(c))
    text = (out / "program.s").read_text()
    assert len(K.assemble(text, c.CLK_HZ)) <= 60
    assert re.search(r"ldi r\d, 1[45]\b", text)      # fourteen and the last, or all fifteen (work placed late)


def _w(t, text="outr 18, r0"):
    return dict(k="w", t=t, text=text, words=1)


def _f(text="shr r0"):
    return dict(k="f", text=text, ready=0, deadline=0, slots=1, words=1)


def test_f1_merge_loops_puts_the_pieces_of_a_repeat_together():
    def rounds(k0, n):
        return [x for k in range(k0, k0 + n) for x in (_w(100 + 40 * k), _f())]

    def loop(k0, n):
        body = rounds(k0, 1)
        return dict(k="loop", n=n, body=body, period=40, t=body[0]["t"], sig=K._sig(body))

    # a round written out, a loop of three, a loop of four, a round written out: nine rounds
    note = {}
    out = K.merge_loops(rounds(0, 1) + [loop(1, 3), loop(4, 4)] + rounds(8, 1), 0, note)
    assert len(out) == 1 and out[0]["n"] == 9 and out[0]["period"] == 40 and out[0]["t"] == 100 and note["merged"]
    # a loop of two loops of three
    inner = loop(0, 3)
    outer = dict(k="loop", n=2, body=[inner], period=120, t=100, sig=K._sig([inner]))
    out = K.merge_loops([outer])
    assert len(out) == 1 and out[0]["n"] == 6 and out[0]["period"] == 40
    # not the same stretch, or not where the loop ends: left alone
    note = {}
    seq = [loop(0, 3), loop(4, 4)]                     # one round's time is missing between them
    assert [x["n"] for x in K.merge_loops(seq, 0, note)] == [3, 4] and not note
    seq = [loop(0, 3)] + [_w(100 + 40 * 3, "set 18"), _f()]
    assert len(K.merge_loops(seq)) == 3
    # within the wobble allowed, and no further
    late = loop(3, 4)
    late["t"] += 2
    late["body"][0]["t"] += 2
    assert len(K.merge_loops([loop(0, 3), late], 2)) == 1 and len(K.merge_loops([loop(0, 3), late], 0)) == 2


def foreign_serial(msgs, unit, rng, jitter, data_bits=8, parity=None, stop=1, char_gap=0.0, msg_gap=5.0, idle=1):
    """An asynchronous serial line from a source with its own clock: a bit
    lasts `unit` cycles (any real number), every edge is seen at a whole
    cycle and wobbles by up to `jitter` cycles; the source waits char_gap
    bit times after every character. Cycle 0 is the first change."""
    t, lvl, edges = rng.random(), idle, []
    for msg in msgs:
        for byte in msg:
            d = [(byte >> k) & 1 for k in range(data_bits)]
            p = [] if parity is None else [(sum(d) + (parity == "odd")) & 1]
            for bit in [0] + d + p + [1] * stop:
                bit ^= 1 - idle
                if bit != lvl:
                    edges.append([int(t) + rng.randint(-jitter, jitter), bit])
                    lvl = bit
                t += unit
            t += char_gap * unit
        t += msg_gap * unit
    t0 = edges[0][0]
    return [[x - t0, v] for x, v in edges]


def foreign_file(unit, nbytes=2, jitter=1, seed=5, pad=18, runs=2, values=256, **kw):
    rng = random.Random(seed)
    rnd = lambda: [rng.randrange(values) for _ in range(nbytes)]
    base = rnd()
    lists = [[base]] + [[base[:i] + [base[i] ^ (1 << b)] + base[i + 1:]] for i in range(nbytes) for b in range(8)
                        if base[i] ^ (1 << b) < values]
    lists += [[rnd()] for _ in range(16)]
    lists += [[rnd() for _ in range(runs)] for _ in range(4)]
    recs = []
    for msgs in lists:
        e = foreign_serial(msgs, unit, rng, jitter, **kw)
        recs.append(dict(messages=msgs, end=e[-1][0] + 4095, windows=[], edges=[[[-1, kw.get("idle", 1)]] + e]))
    return dict(format=1, case=0, origin="trigger", clock_hz=CLK, pullups_on_uio=True, channels=[dict(pad=pad)],
                message_bytes=nbytes, recordings=recs)


@pytest.mark.parametrize("unit,jitter", [(4050.22, 0), (4050.22, 2), (4050.22, 3), (1041.67, 1), (333.4, 1), (521.0, 2)])
def test_f1_the_unit_is_fitted_as_a_real_number(tmp_path, unit, jitter):
    """A source on its own clock: the description gives the unit as a real
    number of cycles, close to the source's, and the tolerance the program
    was held to, which is the wobble seen and a few cycles."""
    res, out = learn(tmp_path, foreign_file(unit, jitter=jitter))
    assert res["status"] == "learned", res["reason"]
    text = (out / "description.md").read_text()
    m = re.search(r"one unit is ([0-9.]+) cycles", text)
    assert m and abs(float(m.group(1)) - unit) < 0.2, text
    m = re.search(r"lie up to (\d+) cycles from the fitted grid\), so the program was accepted with every change within "
                  r"(\d+) cycles", text)
    assert m and int(m.group(1)) <= 2 * jitter + 2 and int(m.group(2)) <= int(m.group(1)) + 4, text
    assert "idle level" in text
    words = K.assemble((out / "program.s").read_text(), CLK)
    for msgs in ([[0xA5, 0x3C]], [[0x81, 0x7E], [0x55, 0xAA]]):
        got = run(words, msgs, [18], int(len(msgs) * 30 * unit) + 2 * K.TRIGGER_LEAD)[0]
        assert got[0][1] == 1 and got[0][0] < 64 and got[1][0] > 1000
        data, worst = uart_bytes(got[1:], unit)
        assert data == [b for m in msgs for b in m]
        assert worst <= 4.0, worst                      # a slot's rounding and a loop's: no growth along the frame


def test_f1_exact_recordings_get_no_fitted_grid(tmp_path):
    """Recordings that agree to the cycle are reproduced to the cycle; the
    fitted grid is for those that do not."""
    c = f1_case("synth_ser7e2")
    res, out = learn(tmp_path, f1_record(c))
    text = (out / "description.md").read_text()
    assert "one unit is" not in text and "do not agree to the cycle" not in text
    assert "largest difference in time being 0 cycle" in text


@pytest.mark.parametrize("char_gap,parts", [(0.37, 2), (2.5, 2), (0.0, 1), (3.0, 1)])
def test_a_gap_between_characters_on_a_foreign_clock(tmp_path, char_gap, parts):
    """The source waits after every character, the same time in every
    send. Where that is no whole number of bits the wave is in parts, each
    on the unit's grid from its own first change."""
    unit = 4050.22
    res, out = learn(tmp_path, foreign_file(unit, jitter=2, char_gap=char_gap))
    assert res["status"] == "learned", res["reason"]
    text = (out / "description.md").read_text()
    m = re.search(r"one unit is ([0-9.]+) cycles", text)
    assert m and abs(float(m.group(1)) - unit) < 0.25, text
    assert ("The wave is in %d parts" % parts in text) == (parts > 1), text
    words = K.assemble((out / "program.s").read_text(), CLK)
    msgs = [[0x81, 0x7E], [0x55, 0xAA]]
    got = run(words, msgs, [18], int(len(msgs) * 40 * unit) + 2 * K.TRIGGER_LEAD)[0]
    data, worst = uart_bytes(got[1:], unit)
    assert data == [b for m in msgs for b in m] and worst <= 4.0
    starts = [x for x, v in got[1:] if v == 0]
    second = min(starts, key=lambda x: abs(x - starts[0] - (10 + char_gap) * unit))
    assert abs(second - starts[0] - (10 + char_gap) * unit) <= 6          # the gap itself is kept


def test_f1_grid_walk_and_solve():
    rng = random.Random(1)
    U = 97.31
    T = [500 + n * U + rng.uniform(-2, 2) for n in (0, 1, 2, 5, 6, 9, 10, 13, 20, 21, 22, 30)]
    place = K._grid_walk(T, T[1] - T[0], 6.0)
    assert [n for _, n in place] == [0, 1, 2, 5, 6, 9, 10, 13, 20, 21, 22, 30] and {s for s, _ in place} == {0}
    got, org, se = K._grid_solve(T, place)
    assert abs(got - U) < 0.2 and abs(org[0] - 500) < 3 and se < 0.2
    # a second part that starts off the grid
    T2 = T + [T[-1] + 4.4 * U + n * U for n in (0, 1, 3, 4)]
    place = K._grid_walk(T2, T[1] - T[0], 6.0)
    assert [s for s, _ in place] == [0] * 12 + [1] * 4 and [n for _, n in place[12:]] == [0, 1, 3, 4]
    got, org, se = K._grid_solve(T2, place)
    assert abs(got - U) < 0.2 and len(org) == 2
    assert K._even(7.2) == 8 and K._even(6.9) == 6 and K._even(4097.0) in (4096, 4098)


def test_f1_a_sender_that_takes_time_by_the_data_is_not_learned_wrong(tmp_path):
    """synth_serbranch counts the parity with a branch: a character starts
    2 cycles later for every one in the byte before it. The learner has
    one time for every change of a message. On the rig's recordings it
    declines. On this test's own, once the families were merged, it reads
    the recordings as one wave whose changes come up to 16 cycles earlier
    or later, sends the commonest time and says so in the description.
    Either way the levels must be the speaker's and every change within a
    quarter of a bit (26 of 104 cycles), which a receiver that samples in
    the middle of a bit reads correctly."""
    c = f1_case("synth_serbranch")
    res, out = learn(tmp_path, f1_record(c))
    if res["status"] == "declined":
        assert res["reason"]
        return
    words = K.assemble((out / "program.s").read_text(), c.CLK_HZ)
    rng = random.Random(3)
    for _ in range(6):
        msgs = [[rng.choice(v) for v in c.values]]
        end = int(c.cycles(msgs, c.CLK_HZ))
        assert same_wave(f1_run(c.words, msgs, c, end), f1_run(words, msgs, c, end), tol=26)


# ---------------------------------------------------------------- family f2: pulse width and pulse distance, carriers
# against the capture memory, lengths and pulse counts that carry a number, lengths looked up by two bits

F2_NUMBER = """
; three positions, each a number: a pulse of 6 ticks, then low for 20 ticks and one for every unit of a byte
.equ OUT, uo4
        ldi   r1, 24
loop:   pop   r0
        ldi   r3, 3
        sett  r1
        bra   first
chan:   pop   r0
first:  set   OUT
        waitd 6
        clr   OUT
        addi  r0, 20
wait:   waitd 1
        djnz  r0, wait
        djnz  r3, chan
        set   OUT
        waitd 6
        clr   OUT
        waitd 250
        bra   loop
"""

F2_TWO_BYTES = """
; a low pulse of 2 ticks for every unit of a number in two bytes (low byte first), a pause, then a low pulse of
; one tick for every unit that a third byte is below 300; open drain
.equ LINE, uio2
        od    LINE
        ldi   r1, 20
loop:   pop   r0
        pop   r3
        pop   r4
        swap  r3
        or    r0, r3
        ldw   r5, 300
        sub   r5, r4
        sett  r1
        clr   LINE
w1:     waitd 2
        djnz  r0, w1
        set   LINE
        waitd 50
        clr   LINE
w2:     waitd 1
        djnz  r5, w2
        set   LINE
        waitd 250
        bra   loop
"""

F2_COUNT = """
; two digits, each sent as that many low pulses (1 to 10); the line rests high
.equ LINE, uo6
        ldi   r1, 50
        set   LINE
loop:   ldi   r3, 2
        pop   r0
        sett  r1
        bra   first
digit:  pop   r0
first:  clr   LINE
        waitd 6
        set   LINE
        waitd 4
        djnz  r0, first
        waitd 26
        djnz  r3, digit
        waitd 60
        bra   loop
"""

F2_FOUR_LENGTHS = """
; a pulse and a pause looked up by two bits, low pair first: 4, 6, 9 or 13 units
.equ TX, uo3
        ldi   r1, 60
        set   TX
loop:   pop   r0
        sett  r1
        ldi   r2, 4
sym:    mov   r4, r0
        andi  r4, 3
        shr   r0
        shr   r0
        clr   TX
        waitd 2
        set   TX
        cmpi  r4, 0
        beq   s0
        cmpi  r4, 1
        beq   s1
        cmpi  r4, 2
        beq   s2
        waitd 4
s2:     waitd 3
s1:     waitd 2
s0:     waitd 4
        dec   r2
        bne   sym
        clr   TX
        waitd 2
        set   TX
        waitd 100
        bra   loop
"""

F2_STEP_DIR = """
; two moves: a direction level, then a fixed number of step pulses one period apart, the period a byte
.equ STEP, uo4
.equ DIR, uo5
        ldi   r1, 100
loop:   ldi   r5, 2
        ldi   r2, 3
move:   pop   r0
        pop   r3
        outr  DIR, r0
        sett  r1
step:   mov   r4, r3
        addi  r4, -2
        set   STEP
        waitd 2
        clr   STEP
gap:    waitd 1
        djnz  r4, gap
        djnz  r2, step
        ldi   r2, 2
        djnz  r5, move
        bra   loop
"""

F2_CARRIER = """
; pulse distance in bursts of a carrier: a leader of 40 periods and a pause of 20, then for every bit a burst
; of 6 periods and a pause of 6 (0) or 18 (1); two bytes LSB first; a closing burst; quiet for 250 periods
.equ IR, uo5
        ldi   r1, 20
loop:   pop   r0
        pop   r3
        swap  r3
        or    r0, r3
        sett  r1
        ldi   r4, 40
        call  burst
        waitd 40
        ldi   r2, 16
bit:    ldi   r4, 6
        call  burst
        shr   r0
        bcc   zero
        waitd 24
zero:   waitd 12
        djnz  r2, bit
        ldi   r4, 6
        call  burst
        waitd 250
        waitd 250
        bra   loop
burst:  set   IR
        waitd 1
        clr   IR
        waitd 1
        djnz  r4, burst
        ret
"""

F2 = {
    #  name:        (source, pads, the values each byte may take, messages back to back, cycles for one message)
    "number":       (F2_NUMBER, [20], [range(256)] * 3, 2, 30000),
    "two_bytes":    (F2_TWO_BYTES, [2], [range(256), range(1, 4), range(256)], 2, 60000),
    "count":        (F2_COUNT, [22], [range(1, 11)] * 2, 2, 20000),
    "four_lengths": (F2_FOUR_LENGTHS, [19], [range(256)], 2, 12000),
    "step_dir":     (F2_STEP_DIR, [20, 21], [range(2), range(4, 64)] * 2, 1, 40000),
    "carrier":      (F2_CARRIER, [21], [range(256)] * 2, 2, 60000),
}


def f2_record(name, seed=1, shuffle=False):
    """The rig's training set for a speaker of F2: only values a byte may take, flips included."""
    src, pads, ranges, nmsg, cyc = F2[name]
    words = K.assemble(src, CLK)
    rng = random.Random(seed)
    rnd = lambda: [rng.choice(list(r)) for r in ranges]
    base = rnd()
    lists = [[base]]
    for i in range(len(ranges)):
        for b in range(8):
            m = list(base)
            m[i] ^= 1 << b
            if m[i] in ranges[i]:
                lists.append([m])
    lists += [[rnd()] for _ in range(16)]
    nsingle = len(lists)
    if nmsg > 1:
        lists += [[rnd() for _ in range(nmsg)] for _ in range(4)]
    recs = []
    for msgs in lists:
        run_end = cyc * len(msgs) + 200
        edges = run(words, msgs, pads, run_end)
        last = max([e[-1][0] for e in edges if e] or [0])
        recs.append(dict(messages=msgs, end=last + 4095 * ((run_end - last) // 4095), windows=[],
                         edges=[[[-1, 1 if p < 8 else 0]] + [[t, v] for t, v in e] for p, e in zip(pads, edges)]))
    if shuffle:
        labels = [r["messages"] for r in recs[:nsingle]]
        for k in range(nsingle):
            recs[k]["messages"] = labels[(k + 1) % nsingle]
    return dict(format=1, case=0, clock_hz=CLK, pullups_on_uio=True, channels=[dict(pad=p) for p in pads],
                message_bytes=len(ranges), recordings=recs)


def f2_speaks(name, out, extremes=True, tol=2):
    """The learned program beside the speaker on messages neither has seen, the least and greatest values among them."""
    src, pads, ranges, nmsg, cyc = F2[name]
    words = K.assemble((out / "program.s").read_text(), CLK)
    assert len(words) <= 256
    rng = random.Random(77)
    lists = [[[rng.choice(list(r)) for r in ranges] for _ in range(nmsg if k % 2 else 1)] for k in range(6)]
    if extremes:
        lists += [[[min(r) for r in ranges]], [[max(r) for r in ranges]]]
    for msgs in lists:
        end = cyc * len(msgs) + 200
        want = run(src, msgs, pads, end)
        assert any(want)
        assert same_wave(want, run(words, msgs, pads, end), tol), (name, msgs)


@pytest.mark.parametrize("name,said", [
    ("number", ["A length that is a number", "every unit of message byte 1"]),
    ("two_bytes", ["message bytes 0 and 1 as one number, the second the high half", "is below 255"]),
    ("count", ["A pulse count that is a number", "every unit of message byte 0"]),
    ("four_lengths", ["A length looked up", "bits 2 to 3 of message byte 0"]),
    ("step_dir", ["the other pins take levels", "every unit of message byte 1"]),
    ("carrier", ["pulses high", "message byte 1"]),
])
def test_f2_learns_and_speaks(tmp_path, name, said):
    res, out = learn(tmp_path, f2_record(name))
    assert res["status"] == "learned", res["reason"]
    text = (out / "description.md").read_text()
    for w in said:
        assert w in text, (w, text)
    f2_speaks(name, out)


@pytest.mark.parametrize("name", ["number", "count", "four_lengths"])
def test_f2_shuffled_labels_are_not_learned(tmp_path, name):
    src, pads, ranges, nmsg, cyc = F2[name]
    res, out = learn(tmp_path, f2_record(name, shuffle=True))
    if res["status"] == "declined":
        assert res["reason"]
        return
    words = K.assemble((out / "program.s").read_text(), CLK)
    rng = random.Random(5)
    bad = 0
    for _ in range(8):
        msgs = [[rng.choice(list(r)) for r in ranges]]
        bad += not same_wave(run(src, msgs, pads, cyc + 200), run(words, msgs, pads, cyc + 200))
    assert bad >= 7


def f2_small_memory(d, keep):
    """The recordings a listener with a small memory would have given: only the runs `keep` accepts."""
    d = dict(d, listener=dict(entries=64, delta_bits=12, max_windows=2))
    d["recordings"] = [r for r in d["recordings"] if keep(r)]
    return d


def test_f2_runs_of_several_messages_absent(tmp_path):
    """One message fits the capture memory, two do not: the format is learned, the description says how many
    runs are absent and that the pause between messages is a default, and the default is not longer than the
    recordings of one message stay quiet."""
    src, pads, ranges, nmsg, cyc = F2["carrier"]
    d = f2_small_memory(f2_record("carrier"), lambda r: len(r["messages"]) == 1)
    res, out = learn(tmp_path, d)
    assert res["status"] == "learned", res["reason"]
    text = (out / "description.md").read_text()
    assert "4 of 37 runs do not fit the capture memory" in text and "not known" in text
    words = K.assemble((out / "program.s").read_text(), CLK)
    msgs = [[0x12, 0xEF], [0xA5, 0x00]]
    want = run(src, msgs, pads, 2 * cyc)[0]
    got = run(words, msgs, pads, 2 * cyc)[0]
    n = len(run(src, msgs[:1], pads, cyc)[0])
    assert len(got) == len(want)                                                # both messages, whole
    assert same_wave([want[:n]], [got[:n]])                                     # the first as the speaker's
    gap = got[n][0] - got[n - 1][0]
    assert 4 * 400 <= gap <= want[n][0] - want[n - 1][0]                        # a pause a listener sees, no longer than the device's
    second = [(t - got[n][0] + want[n][0], v) for t, v in got[n:]]
    assert same_wave([want[n:]], [second])                                      # the second, from its own start


def test_f2_too_few_runs_is_a_decline_that_says_so(tmp_path):
    """Runs absent and the rest not enough: declined with the count, never a guess."""
    d = f2_record("carrier")
    singles = [r for r in d["recordings"] if len(r["messages"]) == 1]
    # two bits that are never different in the runs that are left
    same = [r for r in singles if (r["messages"][0][0] & 1) == ((r["messages"][0][0] >> 1) & 1)]
    assert len(same) >= 6
    res, out = learn(tmp_path, f2_small_memory(d, lambda r: r in same), "twins")
    assert res["status"] == "declined"
    assert "runs do not fit the capture memory" in res["reason"] and "never different" in res["reason"]
    assert not (out / "program.s").exists()
    res, out = learn(tmp_path, f2_small_memory(d, lambda r: r in singles[:2]), "two")
    assert res["status"] == "declined" and "runs do not fit the capture memory" in res["reason"]
    res, out = learn(tmp_path, f2_small_memory(d, lambda r: r in singles[3:9]), "six")
    assert res["status"] == "declined" or "runs do not fit the capture memory" in (out / "description.md").read_text()


def test_f2_a_bit_whose_own_run_is_absent_is_found_by_its_values():
    """Fewer recordings than message bits: elimination cannot tell the bits apart, a place that equals one bit can."""
    rng = random.Random(3)
    msgs = [[rng.randrange(256) for _ in range(4)] for _ in range(20)]
    aff = K.Affine(msgs)
    assert aff.free
    for k in (0, 9, 18, 31):
        v = sum(((m[k >> 3] >> (k & 7)) & 1) << r for r, m in enumerate(msgs))
        assert aff.solve(v) == 1 << (1 + k)
        assert aff.solve(v ^ ((1 << 20) - 1)) == (1 << (1 + k)) | 1


@pytest.mark.parametrize("table", [{0: 0, 1: 1, 2: 4, 3: 9}, {0: 30, 1: 0, 2: 0, 3: 700}, {0: 3, 1: 2, 2: 1, 3: 0}])
def test_f2_looked_up_wait_takes_exactly_its_slots(table):
    code, n = K.case_code(table)
    for v, extra in table.items():
        src = "\n".join(["ldi r7, %d" % v, "set 18"] + code + ["clr 18", "halt"])
        src = re.sub(r"\{(\w+)\}", lambda m: "L" + m.group(1), src)
        e = K.pad_edges(K.simulate(K.assemble(src, CLK), [], 4000, fast=False), [18], 4000)[0]
        assert e[1][0] - e[0][0] == 2 * (1 + n + extra), (v, e)


@pytest.mark.parametrize("a,f0,value", [(2, 0, 0), (2, 0, 7), (40, 0, 3), (40, 2, 2), (40, 2, 9), (1400, 0, 2)])
def test_f2_counted_wait_takes_exactly_its_slots(a, f0, value):
    """number_wait's instructions: the fixed slots and a // 2 more for every unit above f0."""
    got = {}
    nu = dict(f=dict(byte=0, nb=1, le=True, lo=0, width=8), a=a, neg=False, top=255, f0=f0, stream=0, use=object())
    K.number_wait(nu, 0, {0: [nu["use"]]}, {0: ("r4", 0)}, lambda b, i: None,
                  lambda text, rs, ready, deadline, slots=None: got.update(text=text, slots=slots), lambda b, i: None, {})
    src = "\n".join(["ldi r4, %d" % value, "set 18", got["text"], "clr 18", "halt"])
    src = re.sub(r"\{(\w+)\}", lambda m: "L" + m.group(1), src)
    e = K.pad_edges(K.simulate(K.assemble(src, CLK), [], 40000, fast=False), [18], 40000)[0]
    assert e[1][0] - e[0][0] == 2 * (1 + got["slots"]) + a * (value - f0)


def test_f2_state_across_messages_is_declined_and_named(tmp_path):
    """A bit that changes with every message: single runs cannot show it, the back-to-back runs do."""
    src = F2_CARRIER.replace("        pop   r3\n", "        mov   r3, r5\n        xori  r5, 1\n")
    F2["toggle"] = (src, [21], [range(256)], 3, 60000)
    try:
        res, out = learn(tmp_path, f2_record("toggle"))
    finally:
        del F2["toggle"]
    assert res["status"] == "declined", (out / "description.md").read_text()
    assert "depends on the messages sent before" in res["reason"]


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


# ---------------------------------------------------------------- family: two-level self-clocked codes
# (codes with memory, pieces of wave picked by one or two bits, block codes, bit stuffing).
# The speakers are the made-up ones of tools/learn_cases/synth/; none is a catalogue protocol.

CASES = os.path.join(HERE, "learn_cases")


def f3_speaker(name):
    """(source, pads, allowed values of each byte, cycles for one message) of a made-up speaker."""
    py = os.path.join(CASES, "synth_%s.py" % name)
    if not os.path.exists(py):
        pytest.skip("tools/learn_cases is not here")
    mod = {}
    exec(compile(open(py).read(), py, "exec"), mod)
    src = open(os.path.join(CASES, "synth", mod["FW"])).read()
    return src, list(mod["TX"]), [list(x) for x in mod["MESSAGE"]], mod["cycles"]([[0]], CLK)


def f3_record(name, seed=1, shuffle=False, nmsg=2):
    """The rig's training set (see record()) for a speaker of tools/learn_cases/synth/."""
    src, pads, allowed, cyc = f3_speaker(name)
    words = K.assemble(src, CLK)
    rng = random.Random(seed)
    rnd = lambda: [rng.choice(a) for a in allowed]
    base = rnd()
    lists = [[base]]
    for i in range(len(allowed)):
        for b in range(8):
            m = list(base)
            m[i] ^= 1 << b
            if m[i] in allowed[i]:
                lists.append([m])
    lists += [[rnd()] for _ in range(16)]
    nsingle = len(lists)
    lists += [[rnd() for _ in range(nmsg)] for _ in range(4)]
    recs = []
    for msgs in lists:
        run_end = cyc * len(msgs) + 200
        edges = run(words, msgs, pads, run_end)
        last = max([e[-1][0] for e in edges if e] or [0])
        end = last + 4095 * ((run_end - last) // 4095)
        recs.append(dict(messages=msgs, end=end, windows=[],
                         edges=[[[-1, 1 if p < 8 else 0]] + [[t, v] for t, v in e] for p, e in zip(pads, edges)]))
    if shuffle:
        labels = [r["messages"] for r in recs[:nsingle]]
        for k in range(nsingle):
            recs[k]["messages"] = labels[(k + 1) % nsingle]
    return dict(format=1, case=0, clock_hz=CLK, pullups_on_uio=True, channels=[dict(pad=p) for p in pads],
                message_bytes=len(allowed), recordings=recs)


def f3_wrong(name, words, trials, seed, nmsg=2):
    """How many of some fresh message lists the program sends otherwise than the speaker."""
    src, pads, allowed, cyc = f3_speaker(name)
    rng = random.Random(seed)
    bad = 0
    for trial in range(trials):
        msgs = [[rng.choice(a) for a in allowed] for _ in range(nmsg if trial % 2 else 1)]
        end = cyc * len(msgs) + 200
        want = run(src, msgs, pads, end)
        assert any(want), "the speaker made no change"
        bad += not same_wave(want, run(words, msgs, pads, end))
    return bad


@pytest.mark.parametrize("name,seed", [("delaymod", 1), ("pausecode", 1), ("violate", 1), ("shape2", 1), ("tab4", 1),
                                       ("ppm4g", 1), ("pair4", 1)])
def test_f3_learns_and_speaks_new_messages(tmp_path, name, seed):
    res, out = learn(tmp_path, f3_record(name, seed))
    assert res["status"] == "learned", res["reason"]
    words = K.assemble((out / "program.s").read_text(), CLK)
    assert len(words) <= 256
    assert f3_wrong(name, words, 12, 99) == 0


@pytest.mark.parametrize("name,words_in_description", [
    ("delaymod", ["changes when the bit before and the bit are 0, 0"]),
    ("tab4", ["2 bits of the message pick one of 4 pieces", "cycles longer"]),
    ("shape2", ["1 bit of the message picks one of 2 pieces"]),
    ("pair4", ["block code", "the 2 bits pick one of 4 pieces of wave"]),
])
def test_f3_description_says_what_was_found(tmp_path, name, words_in_description):
    res, out = learn(tmp_path, f3_record(name))
    assert res["status"] == "learned", res["reason"]
    text = (out / "description.md").read_text()
    for w in words_in_description:
        assert w in text, (w, text)


@pytest.mark.parametrize("name", ["delaymod", "pair4"])
def test_f3_a_pair_of_bits_never_seen_is_read_with_the_others_table(tmp_path, name):
    """Some training sets never show one of the four values of a pair of
    bits; an affine fit then holds there and says the wrong thing for the
    value not seen. The table of the same place of the other bits is used
    instead: over several training sets no program is wrong on fresh
    messages (a decline is allowed)."""
    learned = 0
    for seed in (7, 34, 35, 3):
        res, out = learn(tmp_path, f3_record(name, seed), sub="s%d" % seed)
        if res["status"] != "learned":
            continue
        learned += 1
        words = K.assemble((out / "program.s").read_text(), CLK)
        assert f3_wrong(name, words, 40, seed) == 0, seed
    assert learned >= 3


@pytest.mark.parametrize("name,rule", [("stuff5", "after 5 bit times high in a row the next is always low"),
                                       ("stuff6", "after 6 bit times without a change the line always changes")])
def test_f3_bit_stuffing_is_learned_and_sent(tmp_path, name, rule):
    """Bits that are not data, put in after a run of equal bits: the rule
    is found, named in the description, and the program puts the bits in
    for fresh messages (one in five of which has a stuffed bit)."""
    res, out = learn(tmp_path, f3_record(name))
    assert res["status"] == "learned", res["reason"]
    text = (out / "description.md").read_text()
    assert "bit stuffing" in text and rule in text, text
    words = K.assemble((out / "program.s").read_text(), CLK)
    assert len(words) <= 256
    assert f3_wrong(name, words, 40, 99) == 0


def test_f3_bit_stuffing_the_rule_is_named(tmp_path):
    """What the decline says when the recordings show stuffing and no
    program for it holds: the bit time, the rule and the counts."""
    rec = tmp_path / "r.json"
    rec.write_text(json.dumps(f3_record("stuff5")))
    case = K.load(str(rec))
    singles = [r for r in case["recs"] if len(r.msgs) == 1]
    why = K.stuffing_seen(case, singles, K.Affine([r.msgs[0] for r in singles]))
    assert "in the way bit stuffing does" in why and "a bit takes 160 cycles" in why
    assert "after 5 bit times high in a row the next is always low" in why
    # a wave without stuffing is not called stuffed
    rec.write_text(json.dumps(f3_record("pair4")))
    case = K.load(str(rec))
    singles = [r for r in case["recs"] if len(r.msgs) == 1]
    assert K.stuffing_seen(case, singles, K.Affine([r.msgs[0] for r in singles])) is None


def test_f3_bit_stuffing_two_rules_that_fit_are_a_decline(tmp_path):
    """Either level stuffed: whether the bit put in counts into the next
    run shows only in some messages. Over several training sets the
    program is right on fresh messages, or the learner declines and says
    that two rules fit; it is never wrong."""
    learned = declined = 0
    for seed in range(1, 7):
        res, out = learn(tmp_path, f3_record("stuffeq", seed), sub="s%d" % seed)
        if res["status"] != "learned":
            assert "bit stuffing" in res["reason"], res["reason"]
            declined += 1
            continue
        learned += 1
        words = K.assemble((out / "program.s").read_text(), CLK)
        assert f3_wrong("stuffeq", words, 40, seed) == 0, seed
    assert learned and learned + declined == 6


def test_f3_bit_stuffing_without_an_end_mark_is_declined(tmp_path):
    """A stuffed message that ends in bits at the level the line rests at:
    a bit put in after the last one cannot be told from the rest, so the
    length of the message is not known. Declined, with the rule named."""
    res, out = learn(tmp_path, f3_record("stuffend"))
    assert res["status"] == "declined"
    assert "in the way bit stuffing does" in res["reason"], res["reason"]
    assert "after 5 bit times high in a row the next is always low" in res["reason"], res["reason"]
    assert "still differ in length" in res["reason"], res["reason"]


def test_f3_stuff_scan_is_the_rule_the_program_keeps():
    st = dict(mask=31, ones=True, zeros=False, init=0)
    assert K._stuff_scan([1, 1, 1, 1, 1, 0, 1, 0], st, 7, True) == [5]
    assert K._stuff_scan([1, 1, 1, 1, 1, 1, 1, 0], st, 7, True) is None          # six ones: not this rule
    assert K._stuff_scan([0, 1, 1, 1, 1, 1, 0, 0], st, 6, True) == [6]           # a bit after the last
    assert K._stuff_scan([0, 1, 1, 1, 1, 1, 1, 0], st, 6, False) == []           # none after the last
    both = dict(mask=7, ones=True, zeros=True, init=5)                           # either level, the bit put in counts
    assert K._stuff_scan([0, 0, 0, 1, 1, 1, 0, 0], both, 6, False) == [3, 6]


def test_f3_destuff_takes_out_the_bit_after_a_run():
    assert K._destuff([1, 1, 1, 1, 1, 0, 1, 0], 5, 1, 0) == ([1, 1, 1, 1, 1, 1, 0], 1)
    assert K._destuff([1, 1, 1, 1, 1, 1], 5, 1, 0) is None                 # six in a row: not this rule
    assert K._destuff([0, 0, 0, 0, 0, 0, 1], 5, 1, 0) == ([0, 0, 0, 0, 0, 0, 1], 0)   # zeros are not counted
    # either value, the bit put in counted into the next run
    assert K._destuff([0, 0, 0, 1, 1, 1, 0, 0], 3, None, 1) == ([0, 0, 0, 1, 1, 0], 2)
    assert K._destuff([0, 0, 0, 1, 1, 1, 1, 0], 3, None, 1) is None


def test_f3_diff_of_two_recordings():
    a = [(10, 0, 1), (20, 0, 0), (30, 0, 1), (40, 0, 0)]
    b = [(10, 0, 1), (20, 0, 0), (25, 0, 1), (28, 0, 0), (37, 0, 1), (47, 0, 0)]
    assert K._diff(a, a) is None
    assert K._diff(a, b) == (2, 2, 7)          # two changes in common at each end, the end 7 cycles later
    assert K._diff(a, b, False) == (2, 0, 0)   # the end held in place: nothing in common there


@pytest.mark.parametrize("name", ["delaymod", "tab4", "pair4"])
def test_f3_shuffled_labels_are_not_learned(tmp_path, name):
    res, out = learn(tmp_path, f3_record(name, shuffle=True))
    if res["status"] == "declined":
        assert res["reason"]
        return
    words = K.assemble((out / "program.s").read_text(), CLK)
    assert f3_wrong(name, words, 8, 5, nmsg=1) >= 7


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


# ---------------------------------------------------------------- after the last check (docs/LEARN.md default 27)

def test_a_pin_still_in_one_recording_does_not_stop_the_readings():
    """The bit-stuffing finder indexed an empty list when a watched pin made
    no change at all in one recording, and the fault ended every reading.
    Made-up recordings: pin 0 a clock of 16 pulses, pin 1 the data level
    (NRZ, idle high, a bit every 40 cycles); the first message is all ones,
    so pin 1 never changes in that recording. The finder must return."""
    rng = random.Random(4)
    recs = []
    for k in range(24):
        msg = [0xFF, 0xFF] if k == 0 else [rng.randrange(256), rng.randrange(256)]
        bits = [(msg[b // 8] >> (b % 8)) & 1 for b in range(16)]
        e0, e1, lvl = [], [], 1
        for b, v in enumerate(bits):
            t = 100 + 40 * b
            e0 += [(t + 20, 0), (t + 40, 1)]
            if v != lvl:
                e1.append((t, v))
                lvl = v
        if lvl != 1:
            e1.append((100 + 40 * 16, 1))
        r = K.Rec()
        r.msgs, r.end, r.complete, r.init, r.edges = [msg], 5000, True, [1, 1], [e0, e1]
        recs.append(r)
    assert recs[0].edges[1] == []
    case = dict(clk=12000000, pads=[16, 17], nbytes=2, recs=recs, origin=None)
    del K._STUFF_LAST[:]
    got = K._stuff_find(case, recs, K.Affine([r.msgs[0] for r in recs]))
    assert isinstance(got, list)
