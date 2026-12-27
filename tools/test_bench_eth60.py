"""tools/bench_eth60.py on the golden model: the frame of fw/eth_10bt_tx.s
at 60 MHz, sampled as the AD3 samples it (100 MS/s, TX+ only), through the
bench check; and broken recordings the check must refuse (no board).

SPDX-License-Identifier: Apache-2.0
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bench_eth60 as be  # noqa: E402
import bench_marathon as bm  # noqa: E402
import peers_eth as pe  # noqa: E402
import proto_judge as pj  # noqa: E402

CYCLES = 9000            # 150 us at 60 MHz: the frame is 58 us, the first link pulse comes at 16 ms


def model_edges(clk_hz=be.CLOCK):
    rig = pj.Rig(be.FW, clk_hz, {"CLK_HZ": clk_hz}, host_gap=0, max_words=256)
    rig.send(be.BLOCK)
    rig.run(CYCLES)
    return rig, rig.edges(0)


def csv_of(tmp_path, edges, clk_hz=be.CLOCK, name="e.csv", phase_ns=3.0):
    path = str(tmp_path / name)
    old = bm.DIO
    bm.DIO = {0: be.DIO_TXP}
    try:
        bm.write_csv(path, {0: edges}, CYCLES, 100e6, lead_ns=5000.0, clk=clk_hz, phase_ns=phase_ns)
    finally:
        bm.DIO = old
    return path


@pytest.mark.parametrize("phase", [0.0, 3.0, 7.0])
def test_the_models_frame_passes(tmp_path, phase):
    rig, edges = model_edges()
    said = []
    v = be.judge(csv_of(tmp_path, edges, phase_ns=phase), str(tmp_path), say=said.append)
    assert v["ok"], v["bad"]
    assert abs(v["bit_ns"] - 100.0) < 0.02 and abs(v["clock_mhz"] - 60.0) < 0.01
    assert 250 <= v["soi_ns"] <= 450
    assert rig.out[0] == [be.BLOCK[0]]
    frame = bytes(int(x, 16) for x in v["frame"].split())
    assert frame[:8] == bytes([0x55] * 7 + [0xD5]) and list(frame[8:]) == be.expected()
    assert len(frame) == 8 + 64 and pe.fcs_ok(frame[8:])
    assert os.path.exists(str(tmp_path / "eth60.pcap"))


def test_a_frame_at_the_crystals_50_mhz_is_refused(tmp_path):
    """The same cycles at 50 MHz (the PLL not multiplying): a bit is 120 ns.
    The decoder, which knows a bit is 100 ns, does not read a frame."""
    rig, edges = model_edges()
    said = []
    try:
        v = be.judge(csv_of(tmp_path, edges, clk_hz=50_000_000), str(tmp_path), say=said.append)
        assert not v["ok"]
    except be.EthError:
        pass


def encode(data, soi=30, lead=600):
    """TX+ for the bytes (preamble included), 10 ns a step: each bit (not b,
    b) for 5 steps a half, then the start of idle. [(step, level)]."""
    lv = [0] * lead
    for byte in data:
        for j in range(8):
            bit = byte >> j & 1
            lv += [1 - bit] * 5 + [bit] * 5
    lv += [1] * soi + [0] * 400
    return [(0, 0)] + [(k, v) for k, (u, v) in enumerate(zip(lv, lv[1:]), 1) if u != v], len(lv)


def judge_bytes(tmp_path, data, **kw):
    edges, n = encode(data, **kw)
    path = str(tmp_path / "x.csv")
    old = bm.DIO
    bm.DIO = {0: be.DIO_TXP}
    try:
        bm.write_csv(path, {0: edges}, n, 100e6, clk=100_000_000, phase_ns=0.0)
    finally:
        bm.DIO = old
    return be.judge(path, str(tmp_path), say=lambda s: None)


def test_one_flipped_bit_is_refused(tmp_path):
    """The frame written out again by a plain Manchester encoder passes; with
    one payload bit the other way the bytes differ and the FCS no longer
    fits; with the FCS made right again for the changed payload it is still
    not the frame staged."""
    good = [0x55] * 7 + [0xD5] + be.expected()
    assert judge_bytes(tmp_path, good)["ok"]
    bad = list(good)
    bad[8 + 14 + 5] ^= 0x08
    v = judge_bytes(tmp_path, bad)
    assert not v["ok"] and any("FCS" in x for x in v["bad"]) and any("byte 27" in x for x in v["bad"])
    refit = bad[:8] + list(pe.with_fcs(bytes(bad[8:-4])))
    v = judge_bytes(tmp_path, refit)
    assert not v["ok"] and any("byte 27" in x for x in v["bad"]) and not any("FCS is not" in x for x in v["bad"])


def test_a_short_start_of_idle_is_refused(tmp_path):
    good = [0x55] * 7 + [0xD5] + be.expected()
    v = judge_bytes(tmp_path, good, soi=20)
    assert not v["ok"] and any("start of idle" in x for x in v["bad"])


def test_decode_refuses_a_line_with_no_frame():
    with pytest.raises(be.EthError):
        be.decode([(0, 1), (100, 0)])
    with pytest.raises(be.EthError):
        be.decode([(0, 1)])
    with pytest.raises(be.EthError):
        be.decode([(0, 0)])
    with pytest.raises(be.EthError):                    # ends inside a frame
        be.decode([(0, 0), (50, 1), (150, 0)])


def test_script_moves_the_trigger_to_tx_plus():
    js = be.script("/x", "n")
    assert 'Logic.Channels.DIO5.Trigger.text = "Rise"' in js and 'Logic.Channels.DIO6.Trigger.text = "Ignore"' in js
    assert js.index("armed") < js.index("Logic.wait(") and "Logic.Export" in js
