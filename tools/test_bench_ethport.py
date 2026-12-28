"""tools/bench_ethport.py on the golden model (no board, no port): the frame
of fw/eth_10bt_tx.s at 60 MHz on both lines, the link pulse, and the file
tcpdump writes, through the run's checks; and broken copies of each that
the checks must refuse. The same for BENCH 8.17: the model's link pulses
through the spacing check and the sweep between two pulses.

SPDX-License-Identifier: Apache-2.0
"""

import gzip
import json
import math
import os
import struct
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bench_eth60 as be  # noqa: E402
import bench_ethport as bp  # noqa: E402
import bench_marathon as bm  # noqa: E402
import peers_eth as pe  # noqa: E402
import proto_judge as pj  # noqa: E402

CYCLES = 9000            # 150 us at 60 MHz: the frame is 58 us
PINS = {0: bp.DIO_TXP, 1: bp.DIO_TXN}


def csv_of(tmp_path, edges, cycles=CYCLES, name="e.csv", t0=0, lead_ns=5000.0):
    """`edges` {pad: [(cycle, level)]} as the AD3's CSV, pads 0 and 1 on the
    run's two DIO."""
    path = str(tmp_path / name)
    old = bm.DIO
    bm.DIO = PINS
    try:
        bm.write_csv(path, edges, cycles, 100e6, t0_cycles=t0, lead_ns=lead_ns, clk=be.CLOCK, phase_ns=3.0)
    finally:
        bm.DIO = old
    return path


@pytest.fixture(scope="module")
def frame():
    rig = pj.Rig(be.FW, be.CLOCK, {"CLK_HZ": be.CLOCK}, host_gap=0, max_words=256)
    rig.send(bp.block(1))
    rig.run(CYCLES)
    return {0: rig.edges(0), 1: rig.edges(1)}


def test_the_blocks_are_one_command_and_fifteen_bytes():
    for i in range(1, bp.FRAMES + 1):
        b = bp.block(i)
        assert len(b) == 16 and b[0] == 0x0F and bytes(b[1:]) == b"KEYER TO PORT %d" % i
    assert len({tuple(bp.block(i)) for i in range(1, bp.FRAMES + 1)}) == bp.FRAMES


def test_the_models_frame_on_both_lines_passes(tmp_path, frame):
    said = []
    v = bp.judge_frame(csv_of(tmp_path, frame), str(tmp_path), bp.block(1), say=said.append)
    assert v["ok"], v["bad"]
    got = bytes(int(x, 16) for x in v["frame"].split())
    assert list(got[8:]) == be.expected(bp.block(1)) and pe.fcs_ok(got[8:])
    assert any('payload 0F "KEYER TO PORT 1"' in ln for ln in said)
    assert any("TX- against TX+" in ln and "equal for 0 ns" in ln for ln in said)


def test_a_frame_with_tx_minus_stuck_low_is_refused(tmp_path, frame):
    """TX- not reaching its row: TX+ alone still decodes, the pair does not."""
    v = bp.judge_frame(csv_of(tmp_path, {0: frame[0], 1: [(0, 0)]}), str(tmp_path), bp.block(1), say=lambda s: None)
    assert not v["ok"] and any("not the complement" in b for b in v["bad"])


def test_a_frame_with_both_leads_on_one_line_is_refused(tmp_path, frame):
    v = bp.judge_frame(csv_of(tmp_path, {0: frame[0], 1: frame[0]}), str(tmp_path), bp.block(1), say=lambda s: None)
    assert not v["ok"] and any("not the complement" in b for b in v["bad"])


def test_a_frame_of_another_block_is_refused(tmp_path, frame):
    v = bp.judge_frame(csv_of(tmp_path, frame), str(tmp_path), bp.block(2), say=lambda s: None)
    assert not v["ok"]


def test_one_line_only_is_judged_when_the_second_lead_is_absent(tmp_path, frame):
    v = bp.judge_frame(csv_of(tmp_path, frame), str(tmp_path), bp.block(1), txn=None, say=lambda s: None)
    assert v["ok"] and not any("TX- against" in ln for ln in v["lines"])


# ---------------------------------------------------------------- the link pulse

def pulse_csv(tmp_path, txp, txn, name="p.csv"):
    return csv_of(tmp_path, {0: txp, 1: txn}, cycles=2000, name=name, lead_ns=2000.0)


def test_the_models_link_pulse_passes(tmp_path):
    """The model's first pulse, 16 ms after the start: 4 clocks on TX+."""
    rig = pj.Rig(be.FW, be.CLOCK, {"CLK_HZ": be.CLOCK}, host_gap=0, max_words=256)
    rig.run(961000)
    p = rig.edges(0)
    rises = [c for c, v in p[1:] if v == 1]           # p[0] is the pad before the program drives it
    assert len(rises) == 1 and abs(rises[0] - 0.016 * be.CLOCK) < 200
    path = csv_of(tmp_path, {0: p, 1: rig.edges(1)}, cycles=rises[0] + 500, name="p.csv", t0=rises[0], lead_ns=2000.0)
    ok, lines, bad = bp.judge_pulse(path)
    assert ok, bad
    assert "TX- low throughout" in lines[1]
    assert "high for 60 ns" in lines[0] or "high for 70 ns" in lines[0]


@pytest.mark.parametrize("txp, txn, why", [
    ([(0, 0), (200, 1), (202, 0)], [(0, 0)], "wide"),                         # 33 ns: half the width
    ([(0, 0), (200, 1), (212, 0)], [(0, 0)], "wide"),                         # 200 ns
    ([(0, 0), (200, 1), (204, 0), (400, 1), (404, 0)], [(0, 0)], "not one pulse"),
    ([(0, 0), (200, 1), (204, 0)], [(0, 1)], "TX- is not low"),               # the leads on the wrong lines
    ([(0, 0), (200, 1), (204, 0)], [(0, 0), (200, 1), (204, 0)], "TX- is not low"),
    ([(0, 1), (200, 0)], [(0, 0)], "high at the start"),
])
def test_broken_pulses_are_refused(tmp_path, txp, txn, why):
    ok, _, bad = bp.judge_pulse(pulse_csv(tmp_path, txp, txn))
    assert not ok and any(why in b for b in bad), bad


# ---------------------------------------------------------------- tcpdump's file

def pcap(tmp_path, frames, name="t.pcap", linktype=1):
    path = str(tmp_path / name)
    with open(path, "wb") as f:
        f.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 262144, linktype))
        for k, fr in enumerate(frames):
            f.write(struct.pack("<IIII", 1000 + k, 0, len(fr), len(fr)) + bytes(fr))
    return path


def staged(i, fcs=False):
    w = bytes(be.expected(bp.block(i)))
    return w if fcs else w[:-4]


def test_the_five_frames_without_their_fcs_are_right(tmp_path):
    n, lines, bad = bp.judge_pcap(pcap(tmp_path, [staged(i) for i in range(1, 6)]))
    assert n == 5 and not bad and len(lines) == 5
    assert all("the port delivers no FCS" in ln for ln in lines)


def test_frames_with_the_fcs_are_right_too(tmp_path):
    n, lines, bad = bp.judge_pcap(pcap(tmp_path, [staged(2, fcs=True)], linktype=0x24000001))
    assert n == 1 and not bad and "FCS included and right" in lines[0]


def test_a_frame_with_one_wrong_byte_is_not_keyers(tmp_path):
    fr = bytearray(staged(1))
    fr[20] ^= 0x01
    n, _, bad = bp.judge_pcap(pcap(tmp_path, [fr, staged(3)]))
    assert n == 1 and len(bad) == 1 and "none of the 5 staged" in bad[0]


def test_a_frame_with_a_wrong_fcs_is_not_keyers(tmp_path):
    fr = bytearray(staged(1, fcs=True))
    fr[-1] ^= 0x80
    n, _, bad = bp.judge_pcap(pcap(tmp_path, [fr]))
    assert n == 0 and bad


def test_the_same_frame_twice_is_said(tmp_path):
    n, _, bad = bp.judge_pcap(pcap(tmp_path, [staged(4), staged(4)]))
    assert n == 1 and any("twice" in b for b in bad)


def test_an_empty_capture_has_no_frame(tmp_path):
    n, lines, bad = bp.judge_pcap(pcap(tmp_path, []))
    assert n == 0 and not lines and not bad


def test_a_capture_of_another_link_type_is_refused(tmp_path):
    with pytest.raises(bp.PortError):
        bp.read_pcap(pcap(tmp_path, [staged(1)], linktype=105))


# ---------------------------------------------------------------- the command and the script

def test_the_tcpdump_command_filters_on_keyers_source_address():
    src = ":".join("%02x" % b for b in be.expected(bp.block(1))[6:12])
    assert bp.TCPDUMP.endswith("ether src " + src)
    assert "-i %s " % bp.PORT_IF in bp.TCPDUMP and "-c %d " % bp.FRAMES in bp.TCPDUMP
    assert os.path.expanduser("~/keyer/eth_port.pcap") == bp.PCAP_IN and "-w ~/keyer/eth_port.pcap" in bp.TCPDUMP


@pytest.mark.parametrize("trig", [bp.DIO_TXP, bp.DIO_TXN])
def test_the_script_triggers_on_the_line_asked_for_only(tmp_path, trig):
    js = bp.script(str(tmp_path), "x", trig)
    other = bp.DIO_TXN if trig == bp.DIO_TXP else bp.DIO_TXP
    assert 'Logic.Channels.DIO%d.Trigger.text = "Rise"' % trig in js
    assert 'Logic.Channels.DIO%d.Trigger.text = "Ignore"' % other in js
    assert 'Logic.Channels.DIO%d.Trigger.text = "Rise"' % other not in js


# ---------------------------------------------------------------- the pulses' spacing (BENCH 8.17)

@pytest.fixture(scope="module")
def idle():
    """The model with nothing staged, three link pulses: the changes of TX+
    and TX- in ns after the first pulse's rise, and the rises in cycles."""
    rig = pj.Rig(be.FW, be.CLOCK, {"CLK_HZ": be.CLOCK}, host_gap=0, max_words=256)
    rig.run(3 * 960100 + 2000)
    p, n = rig.edges(0), rig.edges(1)
    rises = [c for c, v in p[1:] if v == 1]

    def ns(e):
        return [((c - rises[0]) * bp.CLK_NS, v) for c, v in e[1:]]       # e[0] is the pad before the program drives it
    return ns(p), ns(n), rises


def win(p, n, middle_s, scale=1.0, when=None):
    """The AD3's buffer with its middle `middle_s` after the trigger, 10 ns
    samples; `scale` stretches the model's time (the two clocks differ)."""
    t0 = round(middle_s * 1e9 - bp.BUFFER_S * 1e9 / 2, 1)
    t1 = t0 + bp.BUFFER_S * 1e9

    def cut(e):
        e = [(t * scale, v) for t, v in e]
        lv = 0
        for t, v in e:
            if t <= t0:
                lv = v
        return [(t0, lv)] + [(t0 + math.ceil((t - t0) / 10.0) * 10.0, v) for t, v in e if t0 < t < t1]
    return dict(t0=t0, t1=t1, p=cut(p), n=cut(n), when=when or "at %r" % middle_s)


def sweep(p, n, **kw):
    return [win(p, n, i * bp.SWEEP_STEP_S, **kw) for i in range(bp.SWEEP_N)]


def test_the_models_interval_is_the_tools(idle):
    _, _, rises = idle
    assert [b - a for a, b in zip(rises, rises[1:])] == [bp.PERIOD_CYCLES] * 2
    assert abs(bp.PERIOD_NS - 16000200.0) < 1e-3


def test_the_models_pulses_pass_the_spacing_check(idle):
    p, n, _ = idle
    ok, lines, bad, per = bp.judge_spacing({k: win(p, n, k * 0.016) for k in (1, 2)})
    assert ok, bad
    assert abs(per - bp.PERIOD_NS) <= 10.0
    assert "1 x 960,012 clocks at 60 MHz are 16.000200 ms" in lines[0]
    assert "2 intervals after the trigger's" in lines[1]
    assert lines[-1].startswith("link pulse to link pulse: 16.000") and "over 2 intervals" in lines[-1]


def test_clocks_50_ppm_apart_pass_and_200_ppm_apart_do_not(idle):
    p, n, _ = idle
    ok, lines, bad, per = bp.judge_spacing({1: win(p, n, 0.016, scale=1 + 50e-6)})
    assert ok and "ppm)" in lines[0] and "+50." in lines[0], (lines, bad)
    for scale in (1 + 200e-6, 1 - 200e-6):
        ok, lines, bad, _ = bp.judge_spacing({1: win(p, n, 0.016, scale=scale)})
        assert not ok and "from the model's count" in bad[0]


def test_spacing_buffers_that_are_wrong_are_refused(idle):
    p, n, _ = idle
    good = win(p, n, 0.016)
    assert bp.judge_spacing({1: good})[0]
    cases = [
        (win(p, n, 0.008), "not one pulse"),                                              # no pulse where one is due
        (dict(good, p=good["p"] + [(good["p"][-1][0] + 5000.0, 1), (good["p"][-1][0] + 5070.0, 0)]), "not one pulse"),
        (dict(good, n=[(good["t0"], 1)]), "TX- is not low"),
        (dict(good, n=good["n"] + [(good["t0"] + 100.0, 1), (good["t0"] + 170.0, 0)]), "TX- is not low"),
        (dict(good, p=good["p"][:2] + [(good["p"][1][0] + 200.0, 0)]), "wide"),
        (dict(good, p=[(good["t0"], 1)]), "not one pulse"),
    ]
    for w, why in cases:
        ok, lines, bad, _ = bp.judge_spacing({1: w})
        assert not ok and any(why in b for b in bad), (why, bad)
    # an interval that is no transmitter's: 30 ms from pulse to pulse
    far = dict(t0=29.9e6, t1=30.2e6, p=[(29.9e6, 0), (30.0e6, 1), (30.0e6 + 70, 0)], n=[(29.9e6, 0)], when="x")
    ok, lines, bad, _ = bp.judge_spacing({1: far})
    assert not ok and any("outside 8 to 24 ms" in b for b in bad)


def test_the_models_idle_line_passes_the_sweep(idle):
    p, n, _ = idle
    ok, lines, bad = bp.judge_quiet(sweep(p, n))
    assert ok, bad
    assert "54 buffers" in lines[0] and "the next one 16.0002" in lines[0] and "without a hole" in lines[0]


def test_a_sweep_with_something_else_on_the_lines_is_refused(idle):
    p, n, _ = idle
    extra = sorted(p + [(5e6, 1), (5e6 + 66.7, 0)])                       # a second pulse 5 ms after the first
    ok, _, bad = bp.judge_quiet(sweep(extra, n))
    assert not ok and "not the trigger's own and the next one only" in bad[0] and "5.0000" in bad[0]
    ok, _, bad = bp.judge_quiet(sweep(p, sorted(n + [(7e6, 1), (7e6 + 100.0, 0)])))       # TX- moves once
    assert not ok and all("TX- is not low" in b for b in bad) and len(bad) == 1
    ok, _, bad = bp.judge_quiet(sweep(sorted(p + [(3e6, 1), (3e6 + 300.0, 0)]), n))       # 300 ns high: no link pulse
    assert not ok and any("not a link pulse" in b for b in bad)
    ok, _, bad = bp.judge_quiet(sweep(sorted(p + [(9e6, 1)]), n))                         # TX+ goes high and stays
    assert not ok and any("ends high" in b or "high at the start" in b for b in bad)


def test_a_sweep_with_a_hole_or_a_missing_end_is_refused(idle):
    p, n, _ = idle
    ws = sweep(p, n)
    ok, _, bad = bp.judge_quiet(ws[:20] + ws[21:])
    assert not ok and "no buffer covers" in bad[0]
    ok, _, bad = bp.judge_quiet(ws[1:])
    assert not ok and "the trigger's own pulse is not in it" in bad[0]
    ok, _, bad = bp.judge_quiet(ws[:-1])                                  # stops before the next pulse
    assert not ok and any("not the trigger's own and the next one only" in b for b in bad)
    ok, _, bad = bp.judge_quiet(ws[:30] + [dict(ws[30], when=ws[29]["when"])] + ws[31:])
    assert not ok and bad == ["two buffers carry one time stamp: a buffer was saved twice"]
    assert bp.judge_quiet([]) == (False, [], ["no buffer"])


def write_buffer(path, first_s, pulse_at=20000, width=7, n=32768):
    with open(path, "w") as f:
        f.write("#Digilent WaveForms Logic Analyzer Acquisition\n#Date Time: 2026-12-27 19:00:00.000.000.000\n"
                "#Sample rate: 1e+08Hz\n#Samples: %d\n\nTime (s),DIO 10,DIO  9\n" % n)
        for k in range(n):
            f.write("%.8f,%d,0\n" % (first_s + k * 1e-8, 1 if pulse_at <= k < pulse_at + width else 0))


def test_a_buffers_times_are_those_of_its_file(tmp_path):
    """The file's own time column places the buffer after the trigger."""
    path = str(tmp_path / "b.csv")
    write_buffer(path, 0.016 - 163.83e-6)
    w = bp.window(path, position_s=0.016)
    assert w["t0"] == 15836170.0 and w["t1"] == 16163850.0
    assert w["p"] == [(15836170.0, 0), (16036170.0, 1), (16036240.0, 0)] and w["n"] == [(15836170.0, 0)]
    assert w["when"] == "2026-12-27 19:00:00.000.000.000"
    assert bp.pulses(w["p"]) == [(16036170.0, 70.0)]
    with pytest.raises(bp.PortError, match="not the one asked for"):
        bp.window(path, position_s=0.0163)                # the buffer of another position
    assert bp.window(path, txn=None)["n"] is None


def test_the_saved_files_of_a_spacing_run_are_judged_again(tmp_path, idle):
    p, n, _ = idle
    for k in bp.SPACING_AT:
        pos = round(k * 0.016, 6)
        rise = k * bp.PERIOD_NS
        first = pos - 163.83e-6
        write_buffer(str(tmp_path / ("ethport_spacing_%d.csv" % k)), first, pulse_at=math.ceil((rise - first * 1e9) / 10.0))
        with open(str(tmp_path / ("ethport_spacing_%d.csv" % k)), "rb") as src, \
                gzip.open(str(tmp_path / ("ethport_spacing_%d.csv.gz" % k)), "wb") as dst:
            dst.write(src.read())
    with open(str(tmp_path / "verdict.json"), "w") as f:
        json.dump(dict(sweep=sweep(p, n)), f)
    said = []
    assert bp.judge_spacing_dir(str(tmp_path), say=said.append) == 0, said
    assert said[-1] == "ethspacing OK" and any("between two pulses: 54 buffers" in s for s in said)
    with open(str(tmp_path / "verdict.json"), "w") as f:
        json.dump(dict(sweep=sweep(p, n)[:40]), f)
    said = []
    assert bp.judge_spacing_dir(str(tmp_path), say=said.append) == 1 and said[-1] == "ethspacing NOT OK"


def test_the_spacing_script_moves_one_buffer_through_its_positions():
    js = bp.script_many("/d", "q", bp.DIO_TXP, [0.0, 0.0003, 1.6])
    assert 'Logic.Channels.DIO%d.Trigger.text = "Rise"' % bp.DIO_TXP in js
    assert 'Logic.Channels.DIO%d.Trigger.text = "Ignore"' % bp.DIO_TXN in js
    assert "var pos = [0.0, 0.0003, 1.6];" in js and "Logic.Time.Position.value = pos[i]; Logic.config();" in js
    assert 'Logic.Export("/d/q_" + i + ".csv"' in js and "100e6" in js
    assert bp.SWEEP_STEP_S < bp.BUFFER_S and (bp.SWEEP_N - 1) * bp.SWEEP_STEP_S + bp.BUFFER_S / 2 > bp.PERIOD_NS / 1e9
