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
