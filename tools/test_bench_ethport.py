"""tools/bench_ethport.py on the golden model (no board, no port): the frame
of fw/eth_10bt_tx.s at 60 MHz on both lines, the link pulse, and the file
tcpdump writes, through the run's checks; and broken copies of each that
the checks must refuse.

SPDX-License-Identifier: Apache-2.0
"""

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
