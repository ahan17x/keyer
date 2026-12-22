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
    assert "NOT equal" in bf.capture_verdict(bad, p)[1]
    bad = list(late)
    i = len(m) // 2
    bad[i] = (bad[i][0] + 1, bad[i][1])
    assert "NOT equal" in bf.capture_verdict(bad, p)[1]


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
