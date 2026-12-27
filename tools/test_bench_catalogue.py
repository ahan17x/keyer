"""tools/bench_catalogue.py without a board: a recording made from the golden
model at the board's clock, written as a WaveForms CSV, is judged by the
UART reference judge's rtl_case check through the runner's CaptureRig.

SPDX-License-Identifier: Apache-2.0
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bench_catalogue as bc  # noqa: E402
import proto_judge as pj  # noqa: E402

CLK = bc.BENCH_CLOCK
TX = 18          # fw/uart.s; outside the bench set, so the tests map it to DIO 6
DIO = {TX: 6}
RATE = 1_000_000


def write_csv(path, edges, t_end_cycles, rate=RATE, lead_ns=2_000_000):
    """A WaveForms Logic CSV with one column `DIO  6` (two spaces, as the
    app writes it), sampled at `rate`, starting `lead_ns` before the run."""
    step = 1e9 / rate
    n = int((lead_ns + t_end_cycles * 1e9 / CLK) / step) + 1
    i, lv = 0, edges[0][1]
    with open(path, "w") as f:
        f.write("#Digilent WaveForms Logic Analyzer Acquisition\nTime (s),DIO  6\n")
        for k in range(n):
            c = (k * step - lead_ns) * CLK / 1e9
            while i < len(edges) and edges[i][0] <= c:
                lv = edges[i][1]
                i += 1
            f.write("%.9f,%d\n" % (k * step / 1e9, lv))   # before the run: the reset level


def golden(case):
    rig = pj.Rig(pj.fw_path(case["fw"]), CLK, case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    rig.run(cycles=case["cycles"])
    return rig


@pytest.fixture(scope="module")
def case():
    return bc.get_case(bc.load_judge("uart"), CLK)


@pj.need_sigrok()
def test_bench_recording_passes(case, tmp_path):
    rig = golden(case)
    p = str(tmp_path / "cat_uart.csv")
    write_csv(p, rig.edges(TX), rig.cycle)
    assert bc.judge_csv(case, p, CLK, DIO)
    assert bc.main(["uart", "--csv", p]) == 2      # pin 18 is outside the bench set (F-007)


@pj.need_sigrok()
def test_bench_recording_broken_fails(case, tmp_path):
    rig = golden(case)
    e = rig.edges(TX)
    # invert data bit 2 of the first byte: the 4th bit time after the first start edge
    c0 = e[1][0]
    bit = CLK // 115200
    bad = pj.invert(e, c0 + 3 * bit + bit // 4, c0 + 4 * bit - bit // 4)
    p = str(tmp_path / "cat_uart_bad.csv")
    write_csv(p, bad, rig.cycle)
    with pytest.raises(AssertionError):
        bc.judge_csv(case, p, CLK, DIO)


def test_bench_set_is_f007():
    assert sorted(bc.BENCH_DIO) == [4, 5, 6, 7, 11, 12, 13, 21, 22, 23]
    assert sorted(bc.BENCH_DIO.values()) == list(range(6, 16))


def test_bench_refuses_a_model_case(case):
    c = dict(case, models=[lambda rig: None])
    with pytest.raises(bc.BenchError):
        bc.run_board(c, None, "x")


# A catalogue protocol with no line model, on four bench pins at once:
# tlc5620 (CLK uo5, DATA uo6, LOAD uo7, LDAC uio4).

TLC_PINS = [21, 22, 23, 4]


def write_csv_pins(path, edges_by_pin, t_end_cycles, rate=RATE, lead_ns=2_000_000):
    """As write_csv, one `DIO nn` column per pin, on its F-007 channel."""
    step = 1e9 / rate
    n = int((lead_ns + t_end_cycles * 1e9 / CLK) / step) + 1
    pos = {p: [0, edges_by_pin[p][0][1]] for p in TLC_PINS}
    with open(path, "w") as f:
        f.write("#Digilent WaveForms Logic Analyzer Acquisition\nTime (s),"
                + ",".join("DIO %2d" % bc.BENCH_DIO[p] for p in TLC_PINS) + "\n")
        for k in range(n):
            c = (k * step - lead_ns) * CLK / 1e9
            row = []
            for p in TLC_PINS:
                e, s = edges_by_pin[p], pos[p]
                while s[0] < len(e) and e[s[0]][0] <= c:
                    s[1] = e[s[0]][1]
                    s[0] += 1
                row.append(str(s[1]))
            f.write("%.9f,%s\n" % (k * step / 1e9, ",".join(row)))


@pytest.fixture(scope="module")
def tlc():
    c = bc.get_case(bc.load_judge("tlc5620"), CLK)
    return c, {p: golden(c).edges(p) for p in TLC_PINS}


@pj.need_sigrok()
def test_bench_tlc5620_passes(tlc, tmp_path):
    c, e = tlc
    p = str(tmp_path / "cat_tlc5620.csv")
    write_csv_pins(p, e, c["cycles"])
    assert bc.judge_csv(c, p, CLK, bc.BENCH_DIO)


@pj.need_sigrok()
def test_bench_tlc5620_broken_fails(tlc, tmp_path):
    c, e = tlc
    falls = [t for t, v in e[21] if v == 0 and t > 0]
    half = CLK // 250000 // 2             # T/2: the judge's T is 4 us
    bad = dict(e)
    bad[22] = pj.invert(e[22], falls[5] - half, falls[5] + half)   # one DATA bit, across its CLK fall
    p = str(tmp_path / "cat_tlc5620_bad.csv")
    write_csv_pins(p, bad, c["cycles"])
    with pytest.raises(AssertionError):
        bc.judge_csv(c, p, CLK, bc.BENCH_DIO)


# ---- QA F18, F19: every line against the golden model ----

def _tlc_sigs(tlc, tmp_path, edit=None, name="m"):
    import ad3_capture
    c, e = tlc
    e = dict(e)
    if edit:
        edit(e)
    p = str(tmp_path / ("cat_tlc5620_%s.csv" % name))
    write_csv_pins(p, e, c["cycles"])
    t_end, sigs = ad3_capture.read_capture(p)
    return c, t_end, sigs


def test_model_lines_as_recorded_pass(tlc, tmp_path):
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path)
    n = bc.as_model(c, sigs, t_end, bc.BENCH_DIO, RATE)
    assert n == sum(len([x for x in e[1:] if x[0] >= bc.MODEL_SKIP]) for e in tlc[1].values()) or n > 20


@pytest.mark.parametrize("pin", TLC_PINS)
@pytest.mark.parametrize("level", [0, 1])
def test_model_a_stuck_line_fails(tlc, tmp_path, pin, level):
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path, lambda e: e.__setitem__(pin, [(0, level)]), "stuck")
    with pytest.raises(AssertionError) as x:
        bc.as_model(c, sigs, t_end, bc.BENCH_DIO, RATE)
    assert "against the model" in str(x.value)


def test_model_swapped_lines_fail(tlc, tmp_path):
    def swap(e):
        e[23], e[4] = e[4], e[23]                 # LOAD and LDAC
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path, swap, "swap")
    with pytest.raises(AssertionError):
        bc.as_model(c, sigs, t_end, bc.BENCH_DIO, RATE)


@pytest.mark.parametrize("k", [0.5, 2.0, 0.9, 1.1, 0.98, 1.02])
def test_model_another_speed_fails(tlc, tmp_path, k):
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path)
    sigs = {n: [(int(t * k), v) for t, v in e] for n, e in sigs.items()}
    with pytest.raises(AssertionError):
        bc.as_model(c, sigs, int(t_end * k), bc.BENCH_DIO, RATE)


def test_model_one_sample_off_passes(tlc, tmp_path):
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path)
    step = int(1e9 / RATE)
    sigs = {n: [e[0]] + [(t + (step if i % 2 else 0), v) for i, (t, v) in enumerate(e[1:])] for n, e in sigs.items()}
    assert bc.as_model(c, sigs, t_end, bc.BENCH_DIO, RATE) > 20


def test_model_one_bit_inverted_fails(tlc, tmp_path):
    def flip(e):
        falls = [t for t, v in e[21] if v == 0 and t > 0]
        half = CLK // 250000 // 2
        e[22] = pj.invert(e[22], falls[5] - half, falls[5] + half)
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path, flip, "bit")
    with pytest.raises(AssertionError):
        bc.as_model(c, sigs, t_end, bc.BENCH_DIO, RATE)


# ---- 2026-12-26: no edge left out (the hardware session's 548 damaged recordings) ----

def _edit_sig(sigs, pin, f):
    """The recording's line of `pin` (through the bench's DIO map), edited by f(edges)."""
    import ad3_capture
    e = ad3_capture.signal(sigs, str(bc.BENCH_DIO[pin]))
    key = next(k for k in sigs if sigs[k] is e)
    out = dict(sigs)
    out[key] = f(list(e))
    return out


def test_model_every_edge_of_the_model_is_compared(tlc, tmp_path):
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path)
    bc.as_model.report = rep = {}
    try:
        n = bc.as_model(c, sigs, t_end, bc.BENCH_DIO, RATE)
    finally:
        bc.as_model.report = None
    assert n == rep["compared"] and rep["of"] - n <= 2, rep        # all but an edge at an end of the recording
    assert rep["outside"] <= 4, rep                                  # the start-up edges and no more


@pytest.mark.parametrize("pin", TLC_PINS)
@pytest.mark.parametrize("where", [0.25, 0.5, 0.9])
def test_model_one_edge_moved_fails(tlc, tmp_path, pin, where):
    """One edge half a gap late, wherever it is (the gap rule: before it, an
    edge far from the start had 0.5 % of that distance to move in)."""
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path)
    step = 1e9 / RATE

    def late(e):
        ks = [k for k in range(2, len(e) - 1) if e[k + 1][0] - e[k][0] >= 8 * step]
        if not ks:
            pytest.skip("no gap of 8 samples on this line")
        k = ks[min(int(len(ks) * where), len(ks) - 1)]
        return e[:k] + [(e[k][0] + (e[k + 1][0] - e[k][0]) // 2, e[k][1])] + e[k + 1:]
    with pytest.raises(AssertionError):
        bc.as_model(c, _edit_sig(sigs, pin, late), t_end, bc.BENCH_DIO, RATE)


@pytest.mark.parametrize("pin", TLC_PINS)
@pytest.mark.parametrize("where", [0.0, 0.25, 0.9])
def test_model_one_pulse_gone_fails(tlc, tmp_path, pin, where):
    """One pulse (two edges) missing: the first of the line, one in the
    middle, one near the end."""
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path)

    def drop(e):
        if len(e) < 5:
            pytest.skip("fewer than two pulses on this line")
        k = min(max(1, int(len(e) * where)), len(e) - 3)
        return e[:k] + e[k + 2:]
    with pytest.raises(AssertionError):
        bc.as_model(c, _edit_sig(sigs, pin, drop), t_end, bc.BENCH_DIO, RATE)


def _cut(sigs, t):
    """The recording stopped at `t`: no edge after it."""
    return {k: [x for x in e if x[0] <= t] if isinstance(e, list) else e for k, e in sigs.items()}


@pytest.mark.parametrize("gone", [2, 4, 8])
def test_model_a_line_that_stops_before_the_recording_ends_fails(tlc, tmp_path, gone):
    """A recording that ends in the middle of the clock's run: as recorded
    it passes; with the clock's last pulses before the end gone it fails,
    however near the recording's end they were. (Until 2026-12-26 an edge
    of the model within 0.5 % of the recording's length of its end could be
    absent: 5,000 edges at the end of an 11 s recording. Found by the
    hardware session's second set of damaged recordings.)"""
    import ad3_capture
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path)
    clk = ad3_capture.signal(sigs, str(bc.BENCH_DIO[21]))
    for k in (len(clk) // 2, len(clk) // 2 + 1, len(clk) - 6):
        stop = clk[k][0] + 3 * 1e9 / RATE          # three samples after an edge of the clock
        cut = _cut(sigs, stop)
        assert bc.as_model(c, cut, stop, bc.BENCH_DIO, RATE) > 0
        with pytest.raises(AssertionError):
            bc.as_model(c, _edit_sig(cut, 21, lambda e: e[:-gone]), stop, bc.BENCH_DIO, RATE)


def test_model_the_first_pulse_of_a_line_gone_fails(tlc, tmp_path):
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path)
    for pin in TLC_PINS:
        with pytest.raises(AssertionError):
            bc.as_model(c, _edit_sig(sigs, pin, lambda e: e[:1] + e[3:]), t_end, bc.BENCH_DIO, RATE)


def test_model_a_line_a_clock_period_late_fails(tlc, tmp_path):
    """DATA as a whole one clock period (4 us) late against the clock: every
    gap on the line itself is right; the gaps across the lines are not."""
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path)
    with pytest.raises(AssertionError):
        bc.as_model(c, _edit_sig(sigs, 22, lambda e: [e[0]] + [(t + 4000, v) for t, v in e[1:]]), t_end,
                    bc.BENCH_DIO, RATE)


def test_model_a_driven_line_gets_no_rise_allowance(tlc, tmp_path):
    """The clock's rises 4 samples late: a line the chip drives both ways has
    no allowance for a slow rise (a released one has, model_edges.released)."""
    c, t_end, sigs = _tlc_sigs(tlc, tmp_path)
    step = int(1e9 / RATE)
    with pytest.raises(AssertionError):
        bc.as_model(c, _edit_sig(sigs, 21, lambda e: [e[0]] + [(t + (4 * step if v else 0), v) for t, v in e[1:]]),
                    t_end, bc.BENCH_DIO, RATE)


def test_line_diff_leaves_no_edge_out_where_edges_are_closer_than_the_tolerance():
    """A clock with an edge every 2 samples, far from the edge the two were
    set at (so the tolerance is many samples): the window used to be drawn
    in past 64 edges at each end, and a line of fewer was not compared at
    all. Now every edge inside is compared and a missing pulse is found."""
    step = 1000.0
    m = [(i * 2 * step, i % 2) for i in range(1, 101)]
    a = [(0.0, 0)] + list(m)
    lo, hi = 0.5 * step, 205 * step
    n, need, why, pairs = bc._line_diff(m, a, 0.0, lo, hi, step, 0.0, None, -5e6)
    assert why is None and n == 100 and len(pairs) == 100
    gone = a[:40] + a[42:]
    n, need, why, _ = bc._line_diff(m, gone, 0.0, lo, hi, step, 0.0, None, -5e6)
    assert why and ("gap" in why or "of the model's" in why), why
    n, need, why, _ = bc._line_diff(m[:60], [(0.0, 0)] + m[:20], 0.0, lo, hi, step, 0.0, None, -5e6)
    assert why, "40 edges of 60 are missing"
    assert bc._line_diff(m, a, 0.0, 10.0, 5.0, step, 0.0)[2]          # nothing inside: not a pass


def test_line_diff_an_edge_at_the_windows_end_may_be_outside_the_recording():
    step = 1000.0
    m = [(10e3, 1), (20e3, 0), (30e3, 1), (40.5e3, 0)]
    a = [(0.0, 0), (10e3, 1), (20e3, 0), (30e3, 1)]               # the last falls just after the recording ends
    assert bc._line_diff(m, a, 0.0, 5e3, 40e3, step, 0.0)[2] is None
    assert bc._line_diff(m, a[:3], 0.0, 5e3, 40e3, step, 0.0)[2]    # but not one well inside it
