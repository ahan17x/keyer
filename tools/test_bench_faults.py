"""tools/bench_faults.py without a board (docs/BENCH.md 8.5).

1. The board's host sequence (bench_faults.setup) on a three-tile golden
   model through the same keyerhost transport interface the serial bridge
   gives, with the jumper modelled: tile 2's capture must pass rule 7 and
   equal the model plan's capture, entry for entry.
2. A recording written from the model's pads as a WaveForms CSV, the clean
   copy on DIO 3 and the flipped one on DIO 5, judged by
   bench_faults.judge_recording: the outcome must be the plan's.

`sipi` is the fast row (a 0.2 us flip, so its CSV is sampled at 50 MS/s,
not the AD3's 1 MS/s); `lin`, the bench evening's row, runs with
KEYER_FAULTS=1 (about two minutes).

SPDX-License-Identifier: Apache-2.0
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bench_faults as bf  # noqa: E402
import faults  # noqa: E402
import keyerhost as kh  # noqa: E402
import proto_judge as pj  # noqa: E402
from keyersim_n import KeyerN, ModelTransport  # noqa: E402

CLK = 50_000_000
ROWS = [("sipi", 50_000_000)]
if os.environ.get("KEYER_FAULTS"):
    ROWS.append(("lin", 1_000_000))


def board_on_model(pid, p):
    """bench_faults.setup on KeyerN(3), the jumper copying the line's pad to
    its ui pin each cycle; tile 0 runs for the case's cycles. Returns the
    capture entries."""
    case = faults.case_of(pid, clk_hz=CLK)
    k = KeyerN(3)
    k.ext_uio = 0xFF
    wire = {int(a): b for a, b in p["wire"].items()}

    def jumper(m):
        pad = m.pad()
        for src, w in wire.items():
            m.ext_ui = (m.ext_ui & ~(1 << (w - 8))) | (((pad >> src) & 1) << (w - 8))
    t = ModelTransport(k, on_cycle=jumper)
    hs = kh.run_sync(bf.setup(t, case, p))
    kh.run_sync(hs[0].run(1))
    kh.run_sync(t.idle(int(case["cycles"])))
    return kh.run_sync(bf.read_capture(hs))


def write_csv(path, edges, t_end, rate, lead_ns=200_000):
    """A WaveForms Logic CSV with columns `DIO  3` and `DIO  5`."""
    step = 1e9 / rate
    n = int((lead_ns + t_end * 1e9 / CLK) / step) + 1
    chans = sorted(edges)
    pos = {c: [0, edges[c][0][1]] for c in chans}
    with open(path, "w") as f:
        f.write("#Digilent WaveForms Logic Analyzer Acquisition\nTime (s),"
                + ",".join("DIO %2d" % c for c in chans) + "\n")
        for i in range(n):
            cyc = (i * step - lead_ns) * CLK / 1e9
            row = []
            for c in chans:
                e, s = edges[c], pos[c]
                while s[0] < len(e) and e[s[0]][0] <= cyc:
                    s[1] = e[s[0]][1]
                    s[0] += 1
                row.append(str(s[1]))
            f.write("%.9f,%s\n" % (i * step / 1e9, ",".join(row)))


def pin_edges(trace, pin):
    out = []
    for c, pad in trace:
        v = (pad >> pin) & 1
        if not out or out[-1][1] != v:
            out.append((c, v))
    return out


@pytest.fixture(scope="module", params=ROWS, ids=[r[0] for r in ROWS])
def row(request):
    pid, rate = request.param
    r = faults.run_one(pid, clk_hz=CLK)
    p = bf.plan(pid, CLK)
    return pid, rate, p, r.rig


@pj.need_sigrok()                   # the outcome is sigrok's (the check workflow has none: FB-022)
def test_plan_matches_the_matrix_harness(row):
    pid, _, p, rig = row
    assert p["outcome"] == "caught", p["detail"]
    assert p["flip"][1] == p["ui"] and p["capture"]
    assert p["src"] == 15 and p["wire"] == {"21": 15}       # the jumper: uo5's pad to ui7 (J6-9)


def test_board_sequence_on_the_model(row):
    pid, _, p, _ = row
    ent = board_on_model(pid, p)
    ok, line = bf.capture_verdict(ent, p)
    assert ok, line
    assert "equal to the model's" in line, line


def test_a_capture_read_late_is_still_equal(row):
    """The board reads tile 2's capture seconds after the run, so idle
    entries at the last level follow the model's (FB-026); a changed
    entry or a different level after the run is still NOT equal."""
    pid, _, p, _ = row
    ent = [tuple(e) for e in board_on_model(pid, p)]
    m = p["capture"]
    last = m[-1][1]
    late = ent + [(4095, last)] * 14
    ok, line = bf.capture_verdict(late, p)
    assert ok and "equal to the model's" in line and "NOT" not in line, line
    bad = list(late)
    bad[-1] = (4095, last ^ 0b0101)      # both copies of the line change: still one differing span
    ok, line = bf.capture_verdict(bad, p)
    assert not ok and "NOT equal" in line           # QA F12: not the model's capture is a fail
    bad = list(late)
    i = len(m) // 2
    bad[i] = (bad[i][0] + 1, bad[i][1])
    ok, line = bf.capture_verdict(bad, p)
    assert not ok and "NOT equal" in line


def test_live_mode_on_the_model(row, capsys):
    """--live (docs/VIDEO.md shot 3): the board run twice on one chip, no
    recording; each time tile 2's capture shows the one flip."""
    import argparse
    pid, _, p, _ = row
    case = dict(faults.case_of(pid, clk_hz=CLK), id=pid)
    k = KeyerN(3)
    k.ext_uio = 0xFF
    wire = {int(a): b for a, b in p["wire"].items()}

    def jumper(m):
        pad = m.pad()
        for src, w in wire.items():
            m.ext_ui = (m.ext_ui & ~(1 << (w - 8))) | (((pad >> src) & 1) << (w - 8))
    t = ModelTransport(k, on_cycle=jumper)
    a = argparse.Namespace(live=2, every=0.0, serial=None)
    assert bf.live(case, p, a, t=t, wait=lambda: kh.run_sync(t.idle(int(case["cycles"]))))
    out = capsys.readouterr().out
    assert out.count("equal to the model's, entry for entry") == 2, out


@pj.need_sigrok()
def test_recording_is_judged_as_the_model(row, tmp_path):
    pid, rate, p, rig = row
    raw = getattr(rig, "raw", rig.trace)
    edges = {bf.CLEAN_DIO: pin_edges(raw, faults.CLEAN[0]), bf.FLIP_DIO: pin_edges(raw, faults.FLIP[0])}
    path = str(tmp_path / ("fault_%s.csv" % pid))
    write_csv(path, edges, int(faults.case_of(pid, clk_hz=CLK)["cycles"]), rate)
    outcome, detail, verdict, spans, first = bf.judge_recording(pid, path, p, CLK)
    assert outcome == p["outcome"], detail
    assert verdict.startswith("fail"), verdict
    assert len(spans) == 1
    s, e = spans[0]
    tol = 2 * CLK / rate + 2
    assert abs((e - s) - p["ui"]) <= tol and abs((s - first) - (p["flip"][0] - p["first_edge"])) <= tol


@pj.need_sigrok()
def test_clean_copy_on_both_channels_is_masked(row, tmp_path):
    """A recording where DIO 5 equals DIO 3 (the flip lost on the way):
    the outcome is masked and no span is found, so the run cannot pass."""
    pid, rate, p, rig = row
    raw = getattr(rig, "raw", rig.trace)
    e = pin_edges(raw, faults.CLEAN[0])
    path = str(tmp_path / ("fault_%s_same.csv" % pid))
    write_csv(path, {bf.CLEAN_DIO: e, bf.FLIP_DIO: e}, int(faults.case_of(pid, clk_hz=CLK)["cycles"]), rate)
    outcome, _, verdict, spans, _ = bf.judge_recording(pid, path, p, CLK)
    assert outcome == "masked" and verdict == "pass" and spans == []


def test_refuses_rows_the_bench_cannot_run():
    with pytest.raises(bf.BenchError):
        bf.plan("ds1307", CLK)            # n/a in docs/faults.md (rule 2)
    with pytest.raises(bf.BenchError):
        bf.plan("usb_request", CLK)       # a pair, and a model of the host


# ---------------------------------------------------------------- the LED version (BENCH 8.5, F-016 3)

@pytest.fixture(scope="module")
def ws_plan():
    return bf.ws_plan(CLK)


def _bits(pixels):
    return [(v >> (7 - i)) & 1 for px in pixels for v in px for i in range(8)]


def test_ws2812_exactly_one_led_changes(ws_plan):
    """The stick (protomodels_ws2812 on uio1, the datasheet's windows)
    reads the clean frame as sent and the flipped one with one LED changed,
    by one bit: LED 2's red top bit, dim blue to red; no timing error."""
    p = ws_plan
    clean, flipped = [[tuple(x) for x in f] for f in p["stick_frames"]]
    assert clean == [bf.WS_GRB] * bf.WS_LEDS
    assert [i for i, (a, b) in enumerate(zip(clean, flipped)) if a != b] == [bf.WS_LED]
    assert flipped[bf.WS_LED] == (0, 0x80, 8)
    assert [i for i, (a, b) in enumerate(zip(_bits(clean), _bits(flipped))) if a != b] == [p["bit"]] == [56]
    assert not p["stick_errors"] and p["status"] == [0, 0]
    sym = p["symbols"]
    assert p["flip"] == [56 * sym["WS_BIT"] + sym["WS_T0H"], sym["WS_T1H"] - sym["WS_T0H"]] == [3492, 20]
    ok, lines, stick = bf.ws_verdict(p["capture_flip"], p, True)
    assert ok and stick == flipped, lines
    assert "high 40 cycles (0.80 us), then low 22 (0.44 us)" in lines[1], lines


def _ws_chip(p):
    t, stick, k = bf.ws_model_rig(CLK)
    hs = kh.run_sync(bf.ws_setup(t, p))
    stick.listening = True
    return t, stick, hs


def test_ws2812_negative_control(ws_plan):
    """No flip: tile 1 left halted, the copies are equal and every LED is
    as sent; that capture judged as a flipped frame is refused."""
    p = ws_plan
    t, stick, hs = _ws_chip(p)
    st, ent = kh.run_sync(bf.ws_send(hs, p, False))
    kh.run_sync(t.idle(stick.reset + 10))
    ok, lines, got = bf.ws_verdict(ent, p, False)
    assert ok and st == 0 and lines[0] == "the copies are equal", lines
    assert [[tuple(x) for x in f] for f in stick.pixels] == [[bf.WS_GRB] * bf.WS_LEDS] == [got]
    assert not stick.errors
    assert not bf.ws_verdict(ent, p, True)[0]


@pytest.mark.parametrize("off", [-2, 2])
def test_ws2812_a_flip_one_slot_off_is_refused(ws_plan, off):
    """Tile 1 acts in its thread's slots, every second cycle: its flip one
    slot early or late leaves a two-cycle pulse or gap beside the clean
    copy's fall, the stick reads timing errors and 97 bits, and the verdict
    refuses the frame. The planned flip lands on that fall exactly, as the
    board must (its capture equal to the model's)."""
    p = ws_plan
    t, stick, hs = _ws_chip(p)
    d, w = p["flip_arg"]
    st, ent = kh.run_sync(bf.ws_send(hs, p, True, (d + off, w)))
    kh.run_sync(t.idle(stick.reset + 10))
    ok, lines, _ = bf.ws_verdict(ent, p, True)
    assert not ok, lines
    assert ("partial pixel", 97) in [(e[0], e[2]) for e in stick.errors], stick.errors


def test_ws2812_live_on_the_model(ws_plan, monkeypatch, tmp_path, capsys):
    """--ws2812 --serial ... --live 4 (docs/VIDEO.md's first shot) on a
    model port wired as BENCH 8.5's LED version: clean and flipped frames
    in turn, each equal to the plan's capture, and the stick shows them."""
    sticks = []

    def port(clk):
        t, stick, _ = bf.ws_model_rig(clk)
        stick.listening = True
        sticks.append(stick)
        t.close = lambda: None
        return t
    monkeypatch.setattr(bf, "ws_plan", lambda clk, led: ws_plan)
    monkeypatch.setattr(bf, "OUT", str(tmp_path))
    kh.register_model_port("ws_test", port)
    try:
        rc = bf.main(["--ws2812", "--serial", "model:ws_test", "--build", "test", "--live", "4", "--every", "0"])
    finally:
        kh.register_model_port("ws_test", None)
    out = capsys.readouterr().out
    assert rc == 0, out
    assert out.count("equal to the model's, entry for entry") == 4, out
    assert out.count("LED 2 changes from #000008 dim blue to #800008 red") == 2 + 1, out   # the model's line too
    clean, flipped = [bf.WS_GRB] * 4, [bf.WS_GRB] * 2 + [(0, 0x80, 8), bf.WS_GRB]
    # frame 0: the pull-up's high before the crossbar drives uio1 (one bit, then the latch)
    assert [[tuple(x) for x in f] for f in sticks[0].pixels] == [[], clean, flipped, clean, flipped]
    assert [e[0] for e in sticks[0].errors] == ["high time", "partial pixel"]


# ---------------------------------------------------------------- the MIDI version (BENCH 8.5, F-018 2)

# A made-up melody (D-060: no MIDI file from outside the repo): two notes, the
# second under running status, so the changed key is the message's first
# byte on the wire.
MIDI_MSGS = [(0.0, [0x90, 72, 90]), (0.002, [0x90, 76, 90]), (0.004, [0x80, 72, 0]), (0.006, [0x80, 76, 0])]
MIDI_LEAD_S = 0.004
MIDI_NOTE = 1                       # 76, sent as 4C 5A (running status)


@pytest.fixture(scope="module")
def midi_file(tmp_path_factory):
    import song
    path = str(tmp_path_factory.mktemp("midi") / "made_up.mid")
    song.write_mid(path, MIDI_MSGS, 480, 500000)
    return path


@pytest.fixture(scope="module")
def midi_run(midi_file):
    """The whole made-up melody on the model, Note-On 1's key bit 0 flipped."""
    return bf.midi_model(midi_file, CLK, note=MIDI_NOTE, lead_s=MIDI_LEAD_S, full=True)


def _bare(p):
    return {k: v for k, v in p.items() if k not in ("capture", "cap_span")}


def test_midi_choose_the_key_bit():
    """The key's byte is found under running status or not; bit 7 (it
    would make a status byte) and a Note-On past fault_at.s's reach are
    refused."""
    import song
    song.set_clock(CLK)
    try:
        plan = song.compile_song([(t, 0, b) for t, b in MIDI_MSGS], [], lead_s=MIDI_LEAD_S)
        a, b = bf.midi_choose(plan, 0), bf.midi_choose(plan, 1, 3)
        assert (a["wire"], a["wire_index"], a["key"], a["new_key"]) == ([0x90, 72, 90], 1, 72, 73)
        assert (b["wire"], b["wire_index"], b["key"], b["new_key"]) == ([76, 90], 0, 76, 68)
        assert a["cell"] == a["start"] + 11 * 1600 and b["cell"] == b["start"] + 4 * 1600
        with pytest.raises(bf.BenchError, match="status byte"):
            bf.midi_choose(plan, 0, 7)
        with pytest.raises(bf.BenchError, match="has 2"):
            bf.midi_choose(plan, 2)
        late = song.compile_song([(0.0, 0, [0x90, 72, 90]), (0.4, 1, [0x90, 74, 90])], [], lead_s=MIDI_LEAD_S)
        with pytest.raises(bf.BenchError, match="reaches"):
            bf.midi_choose(late, 1)
    finally:
        song.set_clock(song.DEFAULT_CLOCK_HZ)


def test_midi_exactly_one_note_changes(midi_run):
    """The flip covers exactly the key's bit 0 cell on uio0, tile 2's
    capture shows one span of one bit time, the pass-through is 2 cycles at
    every edge, the song raised no flag; sigrok reads the four planned
    messages on the clean copy and the same on the flipped copy but Note-On
    1, whose key is 77, not 76."""
    p, r = midi_run
    assert p["exact"] and p["model_spans"] == [p["flip"]] and p["flip"][1] == 1600
    assert (p["msg"], p["wire"], p["key"], p["new_key"]) == (1, [76, 90], 76, 77)
    assert p["cap_span"][1] - p["cap_span"][0] == 1600
    ok, line = bf.midi_capture_verdict(p["capture"], p, True)
    assert ok and "equal to the model's" in line, line
    assert p["pass_delay_cycles"] == [2] and p["pass_edges"] > 40
    assert {str(k): v for k, v in p["flags"].items()} == {"0": [0], "1": [0]}
    if "sigrok" not in p:
        pytest.skip("sigrok missing: the texts are not read")
    clean, flipped = p["sigrok"]["clean"], p["sigrok"]["flip"]
    assert len(clean) == len(flipped) == 4 and not p["sigrok_warnings"]
    assert [i for i, (a, b) in enumerate(zip(clean, flipped)) if a != b] == [1]
    assert "note = 76" in clean[1] and "note = 77" in flipped[1] and "velocity = 90" in flipped[1]
    good, lines = bf.midi_model_lines(p)
    assert good, lines


def _midi_csv(path, r, rate, c0, c1, t_first=None):
    """A WaveForms CSV of the rig's pads from cycle c0 to c1 at `rate`:
    DIO 1, 3, 5 and 6 as BENCH 8.1 wires them."""
    step = CLK / rate
    chans = sorted(bf.MIDI_DIO)
    rec = r.rec
    i = 0
    with open(path, "w") as f:
        f.write("#Digilent WaveForms Logic Analyzer Acquisition\n#Sample rate: %gHz\n\nTime (s),%s\n"
                % (rate, ",".join("DIO %2d" % ch for ch in chans)))
        k = 0
        while c0 + k * step < c1:
            c = c0 + k * step
            while i + 1 < len(rec) and rec[i + 1][0] <= c:
                i += 1
            pad = rec[i][1]
            t = (t_first or 0) + k / rate
            f.write("%.10g,%s\n" % (t, ",".join(str((pad >> bf.MIDI_DIO[ch]) & 1) for ch in chans)))
            k += 1


@pj.need_sigrok()
def test_midi_recording_is_judged_as_the_model(midi_run, tmp_path):
    """The model's pads written as the AD3's Record-mode CSV (250 kHz):
    one span of 32 us where the model put it; sigrok and song.py's decoder
    read the melody as the plan on DIO 3 and with the one key changed on
    DIO 5."""
    p, r = midi_run
    path = str(tmp_path / "flip_song.csv")
    _midi_csv(path, r, 250_000, r.c_run - 5000, r.c)
    ok, lines, res = bf.midi_judge_recording(path, p, p["_plan"])
    assert ok, lines
    assert res["flipped_mismatch"]["index"] == 1 and res["flipped_mismatch"]["got"] == [0x90, 77, 90]
    assert len(res["spans_us"]) == 1 and abs(res["spans_us"][0][1] - 32.0) <= 8.1
    # the same recording with DIO 5 a copy of DIO 3 (the flip lost): refused
    with open(path) as f:
        rows = f.read().rstrip("\n").split("\n")
    head = rows[3].split(",")
    c3, c5 = head.index("DIO  3"), head.index("DIO  5")
    out = rows[:4]
    for row in rows[4:]:
        v = row.split(",")
        v[c5] = v[c3]
        out.append(",".join(v))
    path2 = str(tmp_path / "flip_song_same.csv")
    with open(path2, "w") as f:
        f.write("\n".join(out) + "\n")
    ok2, lines2, _ = bf.midi_judge_recording(path2, p, p["_plan"])
    assert not ok2 and any("not one" in x for x in lines2), lines2


def test_midi_negative_control(midi_file, midi_run):
    """No flip (tile 1 left stopped): the copies are equal on the pads and
    in tile 2's capture; that capture judged as a flipped one is refused."""
    p, _ = midi_run
    q, _ = bf.midi_model(midi_file, CLK, note=MIDI_NOTE, lead_s=MIDI_LEAD_S, flip=False)
    assert q["model_spans"] == [] and q["cap_span"] is None
    ok, line = bf.midi_capture_verdict(q["capture"], _bare(p), False)
    assert ok and line == "the copies are equal", line
    assert not bf.midi_capture_verdict(q["capture"], p, True)[0]
    if "sigrok" in q:
        assert q["sigrok"]["clean"] == q["sigrok"]["flip"]
        assert not bf.midi_text_verdict({"clean": (q["sigrok"]["clean"], []), "flip": (q["sigrok"]["flip"], [])},
                                        p["_plan"], p)[0]


@pytest.mark.parametrize("off", [-2, 2])
def test_midi_a_flip_one_slot_off_is_refused(midi_file, midi_run, off):
    """Tile 1 acts in its thread's slots, every second cycle: its flip one
    slot early or late leaves a two-cycle glitch beside the cell, which the
    UART decoders do not see (they sample mid-bit: the same changed note),
    but tile 2's capture differs from the model's and the run is refused.
    The planned flip lands on the cell exactly, as the board's must."""
    p, _ = midi_run
    q, _ = bf.midi_model(midi_file, CLK, note=MIDI_NOTE, lead_s=MIDI_LEAD_S, flip_shift=off)
    assert not q["exact"]
    ok, line = bf.midi_capture_verdict(q["capture"], p, True)
    assert not ok and "NOT equal" in line, line
    if "sigrok" in q:
        assert q["sigrok"]["flip"][1] == p["sigrok"]["flip"][1]


def test_midi_delay_read_from_buffers(midi_run, tmp_path):
    """The delay as --delay reads it: a 100 MS/s buffer of the model's pads
    from 5 us before the first start bit (BENCH 8.6's workspace): every
    edge of DIO 6 reaches DIO 3 and DIO 5 40 ns later, as predicted. The
    same buffer with uio2 one cycle later reads 60 ns and is refused."""
    p, r = midi_run
    first = next(c for c, v in r.edges(bf.MIDI_PIN, r.c_run)[1:] if not v)
    c0 = first - 5e-6 * CLK
    path = str(tmp_path / "flip_delay_1.csv")
    _midi_csv(path, r, 100_000_000, c0, c0 + 32 * 1024 * CLK / 100e6, t_first=-5e-6)
    pairs, sample = bf.midi_delays(path)
    assert sample == pytest.approx(10.0)
    assert len(pairs[3]) >= 4 and {d for _, d in pairs[3]} == {d for _, d in pairs[5]} == {40}
    ok, lines, summ = bf.delay_verdict(pairs, sample, CLK)
    assert ok and summ["3"]["mean_ns"] == 40, lines
    # uio2 one cycle later: every change of pad 2 moved by one cycle
    rec, prev2 = [], None
    for c, pad in r.rec:
        if prev2 is not None and (pad >> 2) & 1 != prev2:
            rec.append((c, (pad & ~4) | (prev2 << 2)))
            rec.append((c + 1, pad))
        else:
            rec.append((c, pad))
        prev2 = (pad >> 2) & 1
    rec.sort(key=lambda e: e[0])
    r2 = argparse_ns(rec=rec)
    path2 = str(tmp_path / "flip_delay_late.csv")
    _midi_csv(path2, r2, 100_000_000, c0, c0 + 32 * 1024 * CLK / 100e6, t_first=-5e-6)
    pairs2, _ = bf.midi_delays(path2)
    ok2, lines2, _ = bf.delay_verdict(pairs2, sample, CLK)
    assert not ok2 and {d for _, d in pairs2[3]} == {60}, lines2
    # QA F15: each recording by itself. Every edge of uo5 answered on both lines, at least 3
    n = pairs["uo5"]
    assert n >= 4 and len(pairs[3]) == len(pairs[5]) == n
    assert bf.delay_runs_verdict([pairs, pairs])[0]
    assert bf.midi_delay_judge([path, path], CLK, log=lambda t: None)[0]
    assert not bf.delay_runs_verdict([])[0]
    for lost in (3, 5):                 # one line of one recording answers one edge less
        short = dict(pairs)
        short[lost] = pairs[lost][:-1]
        ok3, lines3 = bf.delay_runs_verdict([pairs, short])
        assert not ok3 and "recording 2" in lines3[0] and "NOT every edge" in lines3[0], lines3
    flat = {"uo5": 0, 3: [], 5: []}     # a buffer with no MIDI in it
    assert not bf.delay_runs_verdict([pairs, flat])[0]
    two = {"uo5": 2, 3: pairs[3][:2], 5: pairs[5][:2]}
    assert not bf.delay_runs_verdict([two])[0]


def argparse_ns(**kw):
    import argparse
    return argparse.Namespace(**kw)
