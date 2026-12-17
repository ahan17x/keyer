"""Judge for catalogue protocol T2-8, `midi` (tier 2, stacked on `uart`).

Keyer is a MIDI transmitter (a MIDI OUT port): the host puts complete MIDI
messages into thread 0's inbox and the firmware sends them on uo5 as 8N1
UART frames at 31250 baud, idle high, least significant bit first, with
running status (a channel status byte equal to the last one sent is left
out). sigrok decodes the pin with `uart` (rx, 31250 baud) and `midi` on top.

What it checks (TASK.md states the same rules to the writer):
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing clean;
- decodes: the `uart` layer reads exactly the running-status byte stream
  (KT8.9, KT8.10) and the `midi` layer reads exactly the messages sent, no
  warning, break or error annotation on either layer;
- timing (not checked by the decoder): bit time 32 us within 1 % (KT8.1),
  idle high before the first frame, frames back to back while the inbox
  holds bytes, line high after the last frame;
- broken: one inverted data bit changes what sigrok reads;
- self-checks: the judge's own waveform passes, a broken copy and a copy
  without running status fail, a firmware that only halts fails.
"""

import functools
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "midi.s"
MIDI = 16 + 5              # uo5, pad 21 (bench set, F-007)
BAUD = 31250               # KT8.1
RTL_CLK_HZ = 4_000_000     # nightly RTL run: 128 cycles a bit, wire timing unchanged (F-005)
FIRST_HIGH = 64            # uo5 must be high by this cycle
LEAD_MIN, LEAD_MAX = 9.9, 11.0     # bit times from uo5 going high to the first start bit
GAP_MIN, GAP_MAX = 9.9, 11.0       # bit times from one start bit to the next
TOL = 0.01                 # KT8.1: +/- 1 %
SLACK = 2                  # cycles of rounding allowed on top of TOL
HEAD = 20                  # fixed items before the random ones


def bit(clk_hz):
    return clk_hz / BAUD


# ---------------------------------------------------------------- content

def need_fw(path=None):
    p = path or pj.fw_path(FW)
    if not os.path.exists(p):
        pytest.fail("%s does not exist: the firmware for this task is not written yet" % p)
    return p


def items():
    """The messages, fixed seed. Each item is (message bytes, rt position,
    rt byte): a real-time byte inserted at that index of the message (None:
    none). The head covers each running-status rule once; the rest is random."""
    out = [
        ([0x90, 0x3C, 0x64], None, None),
        ([0x90, 0x3E, 0x64], None, None),            # running status: 90 dropped
        ([0xF8], None, None),                        # real-time between messages
        ([0x90, 0x40, 0x64], None, None),            # still dropped after real-time
        ([0x90, 0x3C, 0x00], 2, 0xFE),               # note on, velocity 0; FE inside
        ([0xF0, 0x41, 0x10, 0x42, 0xF7], 2, 0xF8),   # SysEx, F8 inside; cancels running status
        ([0x90, 0x3E, 0x00], None, None),            # 90 sent again
        ([0xB0, 0x07, 0x64], None, None),
        ([0xB0, 0x7B, 0x00], 1, 0xFA),               # all notes off; FA after the status
        ([0xF2, 0x10, 0x20], None, None),            # system common cancels it
        ([0xB0, 0x0A, 0x40], None, None),            # B0 sent again
        ([0xF6], None, None),
        ([0xB0, 0x0B, 0x7F], None, None),
        ([0xC9, 0x05], None, None),                  # program change, channel 10
        ([0xC9, 0x00], None, None),                  # running status with one data byte
        ([0xD2, 0x33], None, None),
        ([0xE3, 0x00, 0x40], 2, 0xF8),
        ([0xF1, 0x75], None, None),
        ([0xA1, 0x3C, 0x20], None, None),
        ([0x8F, 0x3C, 0x40], None, None),
    ]
    assert len(out) == HEAD
    rng = random.Random(8)
    last = 0xB0
    for _ in range(16):
        k = rng.random()
        if k < 0.6:
            st = last if rng.random() < 0.5 else rng.choice([0x80, 0x90, 0xA0, 0xB0, 0xC0, 0xD0, 0xE0]) | rng.choice(
                [0, 1, 9, rng.randrange(16)])
            last = st
            t = st & 0xF0
            if t in (0xC0, 0xD0):
                msg = [st, rng.randrange(128)]
            elif t == 0xB0 and rng.random() < 0.25:
                mm = rng.randrange(0x78, 0x80)
                vv = {0x7A: rng.choice([0, 127]), 0x7E: rng.randrange(17)}.get(mm, 0)
                msg = [st, mm, vv]
            else:
                msg = [st, rng.randrange(128), rng.randrange(128)]
        elif k < 0.72:
            if rng.random() < 0.5:
                manu = [rng.randrange(1, 0x80)]
            else:
                manu = [0x00, rng.randrange(128), rng.randrange(128)]
            msg = [0xF0] + manu + [rng.randrange(128) for _ in range(rng.randrange(6))] + [0xF7]
        elif k < 0.86:
            s = rng.choice([0xF1, 0xF2, 0xF3, 0xF6])
            msg = [s] + [rng.randrange(128) for _ in range({0xF1: 1, 0xF2: 2, 0xF3: 1, 0xF6: 0}[s])]
        else:
            msg = [rng.choice([0xF8, 0xFA, 0xFB, 0xFC, 0xFE, 0xFF])]
        rt = (None, None)
        if len(msg) >= 3 and rng.random() < 0.2:
            rt = (rng.randrange(1, len(msg)), rng.choice([0xF8, 0xFE]))
        out.append((msg, rt[0], rt[1]))
    return out


def host_bytes(its):
    out = []
    for msg, pos, rt in its:
        m = list(msg)
        if pos is not None:
            m.insert(pos, rt)
        out += m
    return out


def running_status(host):
    """(wire bytes, wire index of each host byte or None). KT8.9, KT8.10: a
    channel status (80-EF) equal to the running status is not sent; F0-F7 clear
    the running status; real-time F8-FF leave it alone."""
    rs, wire, idx = None, [], []
    for b in host:
        if 0x80 <= b <= 0xEF and b == rs:
            idx.append(None)
            continue
        if 0x80 <= b <= 0xEF:
            rs = b
        elif 0xF0 <= b <= 0xF7:
            rs = None
        idx.append(len(wire))
        wire.append(b)
    return wire, idx


@functools.lru_cache(maxsize=1)
def tables():
    """The decoder's own name tables (midi/lists.py at the pinned commit)."""
    ns = {}
    with open(os.path.join(pj.DECODERS, "midi", "lists.py")) as f:
        exec(compile(f.read(), "lists.py", "exec"), ns)
    return ns


def text_of(msg):
    """The verbose text sigrok's `midi` (pinned commit) gives one message."""
    L = tables()
    sb = L["status_bytes"]
    s = msg[0]
    if s >= 0xF8:
        return "System Realtime: %s" % sb[s][0]
    if s == 0xF0:
        body = msg[1:-1]
        manu = (body[0],) if body[0] else tuple(body[:3])
        rest = body[len(manu):]
        name = L["sysex_manufacturer_ids"].get(manu)
        if name is None:
            name = "undefined (%s)" % " ".join("0x%02x" % b for b in manu)
        pay = "".join("0x%02x " % b for b in rest) or "<empty>"
        return "%s: for '%s' with payload %s" % (sb[0xF0][0], name, pay)
    if s == 0xF1:
        nn, dd = (msg[1] & 0x70) >> 4, msg[1] & 0x0F
        t = "System Common: %s of %s, value 0x%01x" % (sb[s][0], L["quarter_frame_type"][nn][0], dd)
        return t + (" for %s" % L["smpte_type"][(dd & 6) >> 1] if nn == 7 else "")
    if s == 0xF2:
        return "System Common: %s 0x%02x 0x%02x (%d)" % (sb[s][0], msg[1], msg[2], (msg[2] << 7) + msg[1])
    if s == 0xF3:
        return "System Common: %s number %d" % (sb[s][0], msg[1])
    if s == 0xF6:
        return "System Common: %s" % sb[s][0]
    t, ch = s & 0xF0, (s & 0x0F) + 1

    def note(n):
        return L["chromatic_notes"][n] if ch != 10 else "assuming " + L["percussion_notes"].get(n, "undefined")
    head = "Channel %d: " % ch
    if t in (0x80, 0x90):
        name = sb[0x80][0] if msg[2] == 0 else sb[t][0]
        return head + "%s (note = %d '%s', velocity = %d)" % (name, msg[1], note(msg[1]), msg[2])
    if t == 0xA0:
        return head + "%s of %d for note = %d '%s'" % (sb[t][0], msg[2], msg[1], note(msg[1]))
    if t == 0xB0:
        cf = L["control_functions"]
        c, v = msg[1], msg[2]
        if c >= 0x78:
            vs = ""
            if c == 0x7A:
                vs = {0: "off", 127: "on"}[v]
            elif c == 0x7E:
                vs = "(%d channels)" % v if v else "(channels 'basic' through 16)"
            return head + "%s '%s' %s" % (sb[t][0], cf[c][0], vs)
        if c == 0x44:
            return head + "%s '%s' = %s" % (sb[t][0], cf[c][0], "normal" if v <= 0x3F else "legato")
        if c == 0x54:
            return head + "%s '%s' (source note = %d / %s)" % (sb[t][0], cf[c][0], v, note(v))
        name = cf[c][0] if c in cf else "undefined 0x%02x" % c
        return head + "%s '%s' (param = 0x%02x)" % (sb[t][0], name, v)
    if t == 0xC0:
        pp = msg[1] + 1
        if ch != 10:
            return head + "%s to instrument %d (assuming %s)" % (sb[t][0], pp, L["gm_instruments"].get(pp, "undefined"))
        return head + "%s to drum kit %d (assuming %s)" % (sb[t][0], pp, L["drum_kit"].get(pp, "undefined"))
    if t == 0xD0:
        return head + "%s %d" % (sb[t][0], msg[1])
    if t == 0xE0:
        return head + "%s 0x%02x 0x%02x (%d)" % (sb[t][0], msg[1], msg[2], (msg[2] << 7) + msg[1])
    raise ValueError(msg)


def expected(its):
    """(wire bytes, [midi annotation texts in order of their first wire byte])."""
    host = host_bytes(its)
    wire, idx = running_status(host)
    ev, i = [], 0
    for msg, pos, rt in its:
        n = len(msg) + (pos is not None)
        w = idx[i:i + n]
        if pos is not None:
            ev.append((w[pos], text_of([rt])))
            w = w[:pos] + w[pos + 1:]
        ev.append((min(x for x in w if x is not None), text_of(msg)))
        i += n
    return wire, [t for _, t in sorted(ev)]


# ---------------------------------------------------------------- sigrok

def decoded(vcd):
    """(wire bytes `uart` read, `midi` texts by start, problem annotations)."""
    anns = pj.decode(vcd, ["uart:rx=midi:baudrate=%d" % BAUD, "midi"])
    wire = [int(a.text, 16) for a in anns if a.pd.startswith("uart") and a.row == "RX data" and len(a.text) == 2]
    texts = [a.text for a in anns if a.pd.startswith("midi")]
    bad = [a for a in anns if (a.pd.startswith("uart") and ("arning" in a.row or "reak" in a.row))
           or (a.pd.startswith("midi") and any(w in a.text for w in
                                                 ("UNHANDLED", "truncated", "Unknown", "non-standard")))]
    return wire, texts, bad


def content_errors(vcd, its):
    wire, want = expected(its)
    got_wire, got, bad = decoded(vcd)
    errs = []
    if bad:
        errs.append("warning/error annotations: %s" % [(a.pd, a.row, a.text) for a in bad[:5]])
    if got_wire != wire:
        errs.append("uart layer: expected %s, sigrok read %s" % (bytes(wire).hex(" "), bytes(got_wire).hex(" ")))
    if got != want:
        diff = next((i for i, (a, b) in enumerate(zip(got, want)) if a != b), min(len(got), len(want)))
        errs.append("midi layer: %d texts for %d expected; first difference at %d: got %r, want %r" % (
            len(got), len(want), diff, got[diff] if diff < len(got) else None,
            want[diff] if diff < len(want) else None))
    return errs


# ---------------------------------------------------------------- timing

def timing_errors(edges, clk_hz, nbytes, t_end):
    """The rules of TASK.md's timing section on uo5's edge list."""
    T = bit(clk_hz)
    errs = []
    rise = next((c for c, v in edges if v == 1), None)
    if rise is None or rise > FIRST_HIGH:
        return ["uo5 is not high by cycle %d (first high at %s)" % (FIRST_HIGH, rise)]
    e = [x for x in edges if x[0] > rise]
    starts, i = [], 0
    while i < len(e):
        c0, v = e[i]
        if v != 0:
            i += 1
            continue
        starts.append(c0)
        j = i + 1
        while j < len(e) and e[j][0] < c0 + 9.5 * T:
            off = e[j][0] - c0
            k = round(off / T)
            if not 1 <= k <= 9 or abs(off - k * T) > TOL * k * T + SLACK:
                errs.append("edge %d cycles into the frame at cycle %d (bit time %.1f cycles)" % (off, c0, T))
            j += 1
        lv = e[j - 1][1] if j > i + 1 else 0
        if lv != 1:
            errs.append("no stop bit in the frame at cycle %d" % c0)
        i = j
        while i < len(e) and e[i][1] == 1:
            i += 1
    if len(starts) != nbytes:
        errs.append("%d frames on uo5 for %d bytes" % (len(starts), nbytes))
    if starts:
        lead = (starts[0] - rise) / T
        if not LEAD_MIN <= lead <= LEAD_MAX:
            errs.append("first start bit %.2f bit times after uo5 went high (%.1f to %.1f)" % (lead, LEAD_MIN, LEAD_MAX))
        for a, b in zip(starts, starts[1:]):
            g = (b - a) / T
            if not GAP_MIN <= g <= GAP_MAX:
                errs.append("start bits %.2f bit times apart at cycle %d (%.1f to %.1f)" % (g, b, GAP_MIN, GAP_MAX))
        if edges[-1][1] != 1 or t_end - starts[-1] < 10 * T:
            errs.append("uo5 is not high after the last frame")
    return errs[:8]


# ---------------------------------------------------------------- the judge's own waveform

def model_edges(wire, clk_hz, gap_bits=0, first=2):
    """uo5 as a correct firmware drives it: high at cycle `first`, 10 bit times
    idle, then 8N1 frames, LSB first, `gap_bits` idle bits between frames."""
    T = bit(clk_hz)
    out = [(0, 0), (first, 1)]
    t = first + 10 * T
    for b in wire:
        for k, v in enumerate([0] + [(b >> i) & 1 for i in range(8)] + [1] + [1] * gap_bits):
            c = int(round(t + k * T))
            if out[-1][1] != v:
                out.append((c, v))
        t += (10 + gap_bits) * T
    return out, int(t + 12 * T)


# ---------------------------------------------------------------- running the firmware

def budget(nhost, nwire, clk_hz):
    return int((LEAD_MAX + GAP_MAX * nwire + 12) * bit(clk_hz)) + nhost * pj.HOST_GAP


@functools.lru_cache(maxsize=4)
def _run(path, clk_hz):
    its = items()
    host = host_bytes(its)
    wire, _ = running_status(host)
    rig = pj.Rig(path, clk_hz)
    rig.send(host)
    rig.run(cycles=budget(len(host), len(wire), clk_hz))
    return rig


def run_fw(clk_hz, path=None):
    return _run(need_fw(path), clk_hz), items()


# ---------------------------------------------------------------- tests

def check_timing_plain(path):
    """keyerasm --check-timing with no -D (the source's own CLK_HZ), as CI runs it."""
    import subprocess
    cmd = [sys.executable, os.path.join(pj.HERE, "keyerasm.py"), path, "--check-timing"]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


@pytest.mark.parametrize("clk_hz", pj.CLOCKS + (None,))
def test_midi_fits(clk_hz):
    p = need_fw()
    if clk_hz is None:
        ok, report = check_timing_plain(p)
    else:
        _, _, words = pj.assemble(p, clk_hz)
        assert words <= 256
        ok, report = pj.check_timing(p, clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if any(w in ln for w in ("LATE", "UNBOUNDED", "LIMIT"))]
    assert not bad, bad


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_midi_decodes(clk_hz, tmp_path):
    rig, its = run_fw(clk_hz)
    errs = content_errors(rig.vcd(tmp_path / "midi.vcd", {"midi": MIDI}), its)
    assert not errs, "\n".join(errs)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_midi_timing(clk_hz):
    rig, its = run_fw(clk_hz)
    wire, _ = running_status(host_bytes(its))
    errs = timing_errors(rig.edges(MIDI), clk_hz, len(wire), rig.cycle)
    assert not errs, "\n".join(errs)


@pj.need_sigrok()
def test_midi_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, its = run_fw(clk)
    e = rig.edges(MIDI)
    rise = next(c for c, v in e if v == 1)
    start = next(c for c, v in e if v == 0 and c > rise)
    T = bit(clk)
    broken = pj.invert(e, int(start + 3 * T), int(start + 4 * T))      # data bit 2 of the first byte
    errs = content_errors(rig.vcd(tmp_path / "b.vcd", {"midi": MIDI}, edges={"midi": broken}), its)
    assert errs


@pj.need_sigrok()
def test_midi_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    its = items()
    wire, want = expected(its)
    edges, t_end = model_edges(wire, clk)
    assert content_errors(pj.write_vcd(tmp_path / "m.vcd", clk, {"midi": edges}, t_end), its) == []
    assert timing_errors(edges, clk, len(wire), t_end) == []
    assert len(want) == len(its) + sum(1 for _, p, _ in its if p is not None)
    # a broken copy: one data bit inverted
    T = bit(clk)
    start = edges[2][0]
    broken = pj.invert(edges, int(start + 3 * T), int(start + 4 * T))
    assert content_errors(pj.write_vcd(tmp_path / "mb.vcd", clk, {"midi": broken}, t_end), its)
    # no running status: the midi layer reads the same messages (a real-time
    # byte right after a status byte now starts after its message), the uart
    # layer reads more bytes, and the judge refuses it
    full = host_bytes(its)
    fe, ft = model_edges(full, clk)
    v = pj.write_vcd(tmp_path / "mf.vcd", clk, {"midi": fe}, ft)
    got_wire, got, bad = decoded(v)
    assert not bad and got_wire == full and sorted(got) == sorted(want)
    errs = content_errors(v, its)
    assert errs and errs[0].startswith("uart layer"), errs
    # timing: 2 % slow fails, 1 bit of gap passes, 2 bits fail, late idle fails
    assert timing_errors(*model_edges(wire, clk * 1.02)[:1], clk, len(wire), t_end)
    g1, t1 = model_edges(wire, clk, gap_bits=1)
    assert timing_errors(g1, clk, len(wire), t1) == []
    g2, t2 = model_edges(wire, clk, gap_bits=2)
    assert timing_errors(g2, clk, len(wire), t2)
    assert timing_errors(model_edges(wire, clk, first=200)[0], clk, len(wire), t_end)


@pj.need_sigrok()
def test_midi_selfcheck_model_limits(tmp_path):
    """sigrok at the limits TASK.md gives: 1 % fast and 1 % slow bit time and
    one idle bit between frames all decode clean."""
    its = items()[:HEAD]
    wire, _ = expected(its)
    for clk, gap in ((pj.CLOCKS[0] * 0.99, 0), (pj.CLOCKS[0] * 1.01, 0), (pj.CLOCKS[0], 1)):
        e, t = model_edges(wire, clk, gap_bits=gap)
        v = pj.write_vcd(tmp_path / "l.vcd", pj.CLOCKS[0], {"midi": e}, t)
        assert content_errors(v, its) == [], (clk, gap)
    # at the RTL clock, uo5 low from reset until cycle 64 (16 us) is not read as data
    e, t = model_edges(wire, RTL_CLK_HZ, first=FIRST_HIGH)
    assert timing_errors(e, RTL_CLK_HZ, len(wire), t) == []
    assert content_errors(pj.write_vcd(tmp_path / "r.vcd", RTL_CLK_HZ, {"midi": e}, t), its) == []


@pj.need_sigrok()
def test_midi_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, its = run_fw(pj.CLOCKS[0], str(null))
    assert content_errors(rig.vcd(tmp_path / "n.vcd", {"midi": MIDI}), its)
    wire, _ = running_status(host_bytes(its))
    assert timing_errors(rig.edges(MIDI), pj.CLOCKS[0], len(wire), rig.cycle)


# ---------------------------------------------------------------- RTL and bench

RTL_ITEMS = [([0x90, 0x3C, 0x64], None, None), ([0x90, 0x43, 0x64], None, None), ([0xF8], None, None)]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (at RTL_CLK_HZ) and the bench run (at the board's
    50 MHz): two note-ons sharing a status byte (the second goes out under
    running status) and a timing clock. 7 host bytes, 6 on the wire."""
    clk = clk_hz
    host = host_bytes(RTL_ITEMS)
    wire, _ = running_status(host)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            errs = content_errors(rig.vcd(os.path.join(d, "rtl.vcd"), {"midi": MIDI}), RTL_ITEMS)
        assert not errs, "\n".join(errs)

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(host), models=[],
                cycles=budget(0, len(wire), clk), pins={"midi": MIDI}, check=check)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", (RTL_CLK_HZ, 50_000_000))
def test_midi_rtl_case(clk_hz):
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it,
    at the RTL clock and at the bench board's clock."""
    case = rtl_case(clk_hz)
    rig = pj.Rig(need_fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
    wire, _ = running_status(case["inbox"])
    errs = timing_errors(rig.edges(MIDI), clk_hz, len(wire), rig.cycle)
    assert not errs, "\n".join(errs)
