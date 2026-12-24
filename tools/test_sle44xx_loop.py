"""The sle44xx card with the reader inside the chip (tools/bench_sle44xx.py,
F-013 3), on the Keyer-N golden model of the chip (three tiles, tile 0 of
512 words and tiles 1 and 2 of 256: SEMANTICS 19's hybrid), set up by the
host code through ModelTransport as the bench sets up the board:

- fw/sle44xx_reader.s fits a 256-word tile and has no timing fault at 50
  and 60 MHz;
- tile 0 plays the card (fw/sle44xx.s), tile 1 the reader, RST and CLK on
  uo6 and uo7 looped back to ui3 and ui4, I/O on uio4 shared: the judge's
  own rtl_case check passes on the pads (decode_wire and sigrok's
  sle44xx), the card answers within the judge's 2.5 us, the reader's
  outbox is the ATR, the 4 bytes the card was given and status 0, and the
  card's is the command;
- a WaveForms CSV of the same pads on the AD3 lines of the bench set
  (F-007) passes the bench command's judging, and a copy with one ATR bit
  inverted fails it.

Run: python3 -m pytest tools/test_sle44xx_loop.py -q

SPDX-License-Identifier: Apache-2.0
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bench_catalogue as bc  # noqa: E402
import bench_sle44xx as bs  # noqa: E402
import keyerhost as kh  # noqa: E402
import proto_judge as pj  # noqa: E402
from keyersim_n import KeyerN, ModelTransport  # noqa: E402

CLK = bc.BENCH_CLOCK
run = kh.run_sync


def run_model(case, n=3, mem512=1):
    """The case on a KeyerN, from the host's first write until the reader
    halts. Returns (chip, PadRig of the pads, the card's drive of I/O
    [(cycle, pulling low)], the outboxes)."""
    m = KeyerN(n, mem512=mem512)
    t = ModelTransport(m)
    run(bs.load(t, case))
    rig = bs.PadRig(case["clk_hz"])
    card = m.tiles[bs.CARD]
    drive = []

    def on_cycle(mm):
        rig.record(mm.cycle, mm.pad())
        low = bool((card.uio_oe >> bs.IO_PAD) & 1 and not (card.uio_out >> bs.IO_PAD) & 1)
        if not drive or drive[-1][1] != low:
            drive.append((rig.cycle, low))

    t.on_cycle = on_cycle
    run(bs.start(t, case))
    reader = m.tiles[bs.READER].threads[0]
    for _ in range(case["cycles"]):
        if reader.halted:
            break
        t._steps(1)
    assert reader.halted, "the reader did not finish within the case's %d cycles" % case["cycles"]
    t._steps(10)
    t.on_cycle = None
    return m, rig, drive, run(bs.outboxes(t, case))


@pytest.fixture(scope="module")
def case():
    return bs.loop_case(CLK)


@pytest.fixture(scope="module")
def model(case):
    return run_model(case)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_reader_fits_and_has_no_timing_fault(clk_hz):
    path = pj.fw_path(bs.READER_FW)
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256, words
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    for bad in ("LATE", "UNBOUNDED", "LIMIT", "WAITS"):
        assert bad not in report, report


def test_pins_are_on_the_bench_set_and_leave_uo5_ui7_alone(case):
    pins = set(case["pins"].values())
    assert pins == {22, 23, 4}
    assert all(p in bc.BENCH_DIO for p in pins)
    assert [bc.BENCH_DIO[case["pins"][n]] for n in ("rst", "clk", "io")] == [7, 8, 9]
    assert 21 not in pins and 15 not in pins                # the uo5 to ui7 jumper (BENCH 8.1)
    assert case["own"][4] == 0b011 and case["own"][12] == case["own"][13] == 0b010
    assert case["loop"] == [0x86, 0x87]
    assert case["models"] == []                             # nothing outside the chip


@pj.need_sigrok()
def test_model_passes_the_judges_check(case, model):
    m, rig, drive, out = model
    case["check"](rig)
    assert not bs.outbox_problems(out, case), bs.outbox_problems(out, case)
    j = bs.judge()
    faults = j.timing_faults(drive, rig.edges(bs.RST_PAD), rig.edges(bs.CLK_PAD), CLK)
    assert len(drive) > 10 and not faults, faults[:5]
    # nothing but the three lines moved on the uo pads and uio
    moved = {p for p in list(range(8)) + list(range(18, 24)) if len(rig.edges(p)) > 1}
    assert moved == {4, 22, 23}, moved


def test_model_check_fails_without_the_remap(case, model):
    """The judge's check reads pins 11 and 12, which on the pads stay low:
    the case's remap is what makes it see the reader."""
    _, rig, _, _ = model
    j = bs.judge()
    with pytest.raises(AssertionError):
        j.rtl_case(CLK)["check"](rig)


# ---------------------------------------------------------------- the bench's judging, on a CSV

PINS = [bs.RST_PAD, bs.CLK_PAD, bs.IO_PAD]


def write_csv(path, edges_by_pin, t_end_cycles, rate=1_000_000, lead_ns=2_000_000):
    """A WaveForms Logic CSV (as tools/test_bench_catalogue.py writes it):
    one `DIO nn` column per pin on its F-007 line, sampled at `rate`,
    starting `lead_ns` before the run."""
    step = 1e9 / rate
    n = int((lead_ns + t_end_cycles * 1e9 / CLK) / step) + 1
    pos = {p: [0, edges_by_pin[p][0][1]] for p in PINS}
    with open(path, "w") as f:
        f.write("#Digilent WaveForms Logic Analyzer Acquisition\nTime (s),"
                + ",".join("DIO %2d" % bc.BENCH_DIO[p] for p in PINS) + "\n")
        for k in range(n):
            c = (k * step - lead_ns) * CLK / 1e9
            row = []
            for p in PINS:
                e, s = edges_by_pin[p], pos[p]
                while s[0] < len(e) and e[s[0]][0] <= c:
                    s[1] = e[s[0]][1]
                    s[0] += 1
                row.append(str(s[1]))
            f.write("%.9f,%s\n" % (k * step / 1e9, ",".join(row)))


@pj.need_sigrok()
def test_bench_recording_passes(case, model, tmp_path):
    _, rig, _, _ = model
    p = str(tmp_path / "cat_sle44xx_loop.csv")
    write_csv(p, {q: rig.edges(q) for q in PINS}, rig.cycle)
    assert bc.judge_csv(case, p, CLK)
    assert bs.main(["--csv", p]) == 0


@pj.need_sigrok()
def test_bench_recording_broken_fails(case, model, tmp_path):
    _, rig, _, _ = model
    e = {q: rig.edges(q) for q in PINS}
    rst = [c for c, v in e[bs.RST_PAD] if v == 0 and c > 0][0]      # the RST fall: ATR bit 0 is out
    falls = [c for c, v in e[bs.CLK_PAD] if v == 0 and c > rst]
    d = rig.cycles(3000)
    e[bs.IO_PAD] = pj.invert(e[bs.IO_PAD], falls[1] + d, falls[2] + d)   # ATR bit 2
    p = str(tmp_path / "cat_sle44xx_loop_bad.csv")
    write_csv(p, e, rig.cycle)
    with pytest.raises(AssertionError):
        bc.judge_csv(case, p, CLK)
    assert bs.main(["--csv", p]) == 1
