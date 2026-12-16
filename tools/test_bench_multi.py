"""tools/bench_multi.py on the Keyer-N golden model (tools/keyersim_n.py)
through ModelTransport, the transport the other Keyer-N tool tests use
(test_fw_can.test_pair_on_the_keyer_n_model). Each batch costs the model
LATENCY cycles first, as a round trip of the bridge costs the board time,
so the song is fed loop by loop as on the bench.

The song is made up and short (three notes in 7 ms after a 4 ms lead-in,
a chord and a program change), at 50 MHz (the Tang Primer build; fw/song.s
needs 48 MHz or more), and every period is scaled down with it: a round
trip of 0.2 ms, a CAN frame every 2 ms, a stick frame every 1.5 ms. The
OLED stream is two short writes, not a whole frame.

Checked: the verdicts; the pads against OWN (SEMANTICS 16.3) in every
cycle; the MIDI bytes on uo3, the I2C bytes on uio2/uio3 and the stick's
frames on uo2 by the protocol models; that the other tiles' ops add no
round trip to the song loop; the refusal on a wrong tile count;
song.first_seconds and song.check_capture with no MIDI recorded.

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bench  # noqa: E402
import bench_multi as bm  # noqa: E402
import keyerhost as kh  # noqa: E402
import keyersim_n  # noqa: E402
import protomodels as pm  # noqa: E402
import protomodels_ws2812 as ws  # noqa: E402
import song  # noqa: E402

CLK = 50_000_000
CLK_NS = 1e9 / CLK
LATENCY = 10_000                 # cycles a batch costs before its ops run: 0.2 ms
MIDI_PIN, BUZ_PIN, WS_PIN = 19, 20, 18
MSGS = [(0.000, 0, [0xC0, 5]), (0.000, 0, [0x90, 72, 100]), (0.000, 0, [0x90, 60, 100]),
        (0.001, 1, [0x80, 72, 0]), (0.003, 3, [0x90, 76, 90]), (0.004, 4, [0x80, 76, 0]),
        (0.006, 6, [0x90, 79, 80]), (0.007, 7, [0x80, 79, 0]), (0.007, 7, [0x80, 60, 0])]
OLED = (bench.i2c_write(bench.OLED_ADDR, [bench.CTRL_CMD, 0xAF])
        + bench.i2c_write(bench.OLED_ADDR, [bench.CTRL_DATA, 0x7E, 0x81, 0x7E]), 2)


def small_plan():
    """The made-up song planned at 50 MHz for 0.4 ms loops (LATENCY plus
    the batch's own SPI time). The module's clock goes back after."""
    try:
        song.set_clock(CLK)
        buz = song.top_line(song.notes_of(MSGS), min_s=0.0008, group_s=0.0005)
        plan = song.plan_safe(MSGS, buz, lead_s=0.004, tx_max=0.0004)
    finally:
        song.set_clock(song.DEFAULT_CLOCK_HZ)
    assert plan["clock_hz"] == CLK and len(plan["tones"]) == 3 and not plan["late"]
    return plan


class Latency:
    """A round trip of the bridge on the model: each batch lets the chip
    run `cycles` first."""

    def __init__(self, inner, cycles=LATENCY):
        self.inner, self.cycles, self.clock_hz = inner, cycles, CLK

    async def xfer(self, cmd, data):
        return await self.inner.xfer(cmd, data)

    async def xfer_batch(self, ops):
        await self.inner.idle(self.cycles)
        return [await self.inner.xfer(c, d) for c, d in ops]

    async def idle(self, cycles):
        await self.inner.idle(cycles)

    async def reset(self):
        await self.inner.reset()


def transport(m, on_cycle):
    return bm.CountingTransport(Latency(keyersim_n.ModelTransport(m, on_cycle=on_cycle)))


@pytest.fixture(scope="module")
def plan():
    return small_plan()


@pytest.fixture(scope="module")
def n3(plan):
    """One N = 3 run, its pads watched in every cycle."""
    m = keyersim_n.KeyerN(n=3)
    slave = pm.I2cSlaveModel(scl=2, sda=3, address=bench.OLED_ADDR)
    uart = pm.UartDecoder(MIDI_PIN, CLK // 31250)
    w = {"bad_uo": [], "bad_can": [], "can_tiles_uo": 0, "buz": [(0, 0)], "can_low": 0}

    def oc(mm):
        slave.on_cycle(mm)
        uart.on_cycle(mm)
        t0, t1, t2 = mm.tiles
        uo = mm.pad_uo
        if (uo ^ t2.uo_out) & 0x1C:                             # uo2..uo4: tile 2's, only
            w["bad_uo"].append(mm.cycle)
        low = (t0.uio_oe & ~t0.uio_out & 1) | (t1.uio_oe & ~t1.uio_out & 1)
        lvl = mm.uio_level() & 1
        if lvl != (0 if low else (mm.ext_uio & 1)):              # uio0: the wired-AND of tiles 0 and 1
            w["bad_can"].append(mm.cycle)
        w["can_low"] += low
        w["can_tiles_uo"] |= (t0.uo_out | t1.uo_out) & 0x1C
        b = (uo >> 4) & 1
        if b != w["buz"][-1][1]:
            w["buz"].append((mm.cycle, b))
    t = transport(m, oc)
    res = kh.run_sync(bm.run_n3(t, plan, oled=OLED, clock=lambda: m.cycle / CLK, log=lambda *a: None,
                                can_period=0.002, poll=0.00025))
    return res, t, m, slave, uart, w


@pytest.fixture(scope="module")
def n2(plan):
    m = keyersim_n.KeyerN(n=2)
    slave = pm.I2cSlaveModel(scl=2, sda=3, address=bench.OLED_ADDR)
    dec = pm.I2cDecoder(scl=2, sda=3)
    chain = ws.Ws2812Chain(pin=WS_PIN, **ws.cycles_from_ns(CLK_NS))
    w = {"bad_uo2": [], "tile0_ws": 0}

    def oc(mm):
        slave.on_cycle(mm)
        dec.on_cycle(mm)
        chain.on_cycle(mm)
        t0, t1 = mm.tiles
        if (mm.pad_uo ^ t1.uo_out) & 0x04:                       # uo2: tile 1's
            w["bad_uo2"].append(mm.cycle)
        w["tile0_ws"] |= t0.uo_out & 0x04                        # song.s draws its frames on its own uo2
    t = transport(m, oc)
    res = kh.run_sync(bm.run_n2(t, plan, oled=OLED, clock=lambda: m.cycle / CLK, log=lambda *a: None,
                                stick_period=0.0015, poll=0.00025))
    m.run(5000, oc)                                              # the last frame latches
    return res, t, m, dec, chain, w


@pytest.mark.timeout(120)
def test_n3_ok_and_the_pads_follow_own(n3, plan):
    res, t, m, slave, uart, w = n3
    out = bm.report("n3", res)
    assert out[-1] == "n3 OK", "\n".join(out)
    assert res["flags"] == {0: [0], 1: [0]}
    assert res["oled_status"] == [0, 0] and not slave.errors
    can = res["can"]
    assert len(can.pushed[0]) >= 3 and len(can.pushed[1]) >= 3     # the two before the start and more
    for k in (0, 1):
        recs, rest = bm.can_host.parse_records(can.rx[k])
        assert [(r["id"], r["data"]) for r in recs] == can.order and not rest
        assert all(r["ok"] for r in recs)
    assert can.order[:2] == [(0x244, b"\x01"), (0x245, b"\x01")]
    assert can.tx[1][:2] == [2, 1]                                  # the first 0x245 lost to 0x244, then went
    # pads: uo2..uo4 are tile 2's in every cycle, though tiles 0 and 1 drive theirs (can.s's status pins)
    assert not w["bad_uo"] and w["can_tiles_uo"] == 0x1C
    assert not w["bad_can"] and w["can_low"] > 1000                 # the wired-AND, and the frames pulled it low
    assert m.own[0] == 0b011 and [m.own[p] for p in (18, 19, 20)] == [0b100] * 3
    assert uart.bytes == [b for x in plan["midi"] for b in x["wire"]] and not uart.errors
    # song.py check with no MIDI recorded (the N = 3 bench): the buzzer pad's edges against the plan
    sigs = {"DIO  1": [(c * CLK_NS, v) for c, v in w["buz"]]}
    end = m.cycle * CLK_NS
    rep = song.check_capture(sigs, end, plan, midi_ch="none", buz_ch="1", sample_ns=CLK_NS)
    n = sum(x["half_periods"] for x in plan["tones"])
    assert rep["ok"] and not rep["midi"] and rep["buzzer_edges"] == rep["buzzer_planned"] == n, rep
    assert rep["buzzer_max_error_ns"] < 1
    short = {"DIO  1": sigs["DIO  1"][:-2]}
    assert not song.check_capture(short, end, plan, midi_ch=None, buz_ch="1", sample_ns=CLK_NS)["ok"]
    e = list(sigs["DIO  1"])
    e[3] = (e[3][0] + 1000, e[3][1])                                # one edge 1 us late
    assert not song.check_capture({"DIO  1": e}, end, plan, midi_ch=None, buz_ch="1", sample_ns=CLK_NS)["ok"]


@pytest.mark.timeout(120)
def test_n2_ok_oled_and_stick_from_tile_1(n2):
    res, t, m, dec, chain, w = n2
    out = bm.report("n2", res)
    assert out[-1] == "n2 OK", "\n".join(out)
    aux = res["aux"]
    assert aux.status == [0, 0] and aux.phase == "stick"
    got = [[b for b, ack in x[4]] for x in dec.transfers]
    assert got == [[bench.CTRL_CMD, 0xAF], [bench.CTRL_DATA, 0x7E, 0x81, 0x7E]] and not dec.errors
    assert all(x[1] == bench.OLED_ADDR and x[2] == 0 and x[5] == "stop" for x in dec.transfers)
    # the stick shows tile 1's frames and nothing of song.s's, though tile 0 drew its own on its uo2
    assert len(aux.frames) >= 3 and aux.ws_status == [0] * len(aux.frames)
    assert chain.pixels == [[grb] * bm.STICK_LEDS for _, grb in aux.frames] and not chain.errors
    assert not w["bad_uo2"] and w["tile0_ws"]
    assert res["flags"] == {0: [0], 1: [0]}


@pytest.mark.timeout(120)
def test_extra_ops_share_the_song_loops_round_trips(n3, n2, plan):
    """Each song loop is one round trip, extras or not, and the song loop
    makes no more of them than song.play alone on the same model."""
    m = keyersim_n.KeyerN(n=1)
    t = transport(m, None)
    flags = kh.run_sync(song.play(kh.KeyerHost(t), plan, log=lambda *a: None, clock=lambda: m.cycle / CLK))
    assert flags == {0: [0], 1: [0]}
    alone = t.batches                       # play's loops are its only batches
    for res in (n3[0], n2[0]):
        assert res["loop_round_trips"] == res["loops"]
        assert res["extra_batches"] > res["loops"] // 2
        assert res["loops"] <= alone, (res["loops"], alone)


@pytest.mark.timeout(60)
@pytest.mark.parametrize("run,tiles", [(bm.run_n3, 2), (bm.run_n3, 4), (bm.run_n2, 3)])
def test_refused_when_mcid_names_another_tile_count(plan, run, tiles):
    m = keyersim_n.KeyerN(n=tiles)
    t = transport(m, None)
    said = []
    res = kh.run_sync(run(t, plan, oled=OLED, clock=lambda: m.cycle / CLK, log=said.append))
    assert res["refused"] and not res["ok"]
    assert t.round_trips == 1 and "MCID says %d tiles" % tiles in said[0]   # nothing after the MCID read


def test_first_seconds_closes_the_notes_still_sounding(tmp_path):
    D = 0x90 | song.DRUM_CH
    msgs = [(0.0, 0, [0xC0, 3]), (0.0, 0, [0x90, 60, 90]), (0.0, 0, [D, 36, 100]), (0.5, 480, [0x80, 60, 0]),
            (1.0, 960, [0x90, 64, 80]), (1.0, 960, [0x91, 67, 80]), (2.5, 2400, [0x80, 64, 0]),
            (3.0, 2880, [0x81, 67, 0])]
    cut = song.first_seconds(msgs, 2.0)
    assert [b for _, _, b in cut] == [[0xC0, 3], [0x90, 60, 90], [D, 36, 100], [0x80, 60, 0],
                                      [0x90, 64, 80], [0x91, 67, 80], [0x80, 64, 0], [0x81, 67, 0]]
    assert [t for t, _, _ in cut[-2:]] == [2.0, 2.0]
    assert song.first_seconds(msgs, 10.0) == msgs
    f = tmp_path / "s.mid"
    song.write_mid(str(f), [(x[0], x[2]) for x in msgs], 480, 500000)
    whole, part = song.plan_file(str(f)), song.plan_file(str(f), seconds=2.0)
    assert len(part["midi"]) == len(whole["midi"]) and part["end"] < whole["end"]
    assert [n[2] for n in part["buzzer"]] == [60, 67]
    assert abs(part["buzzer"][-1][1] - 1.0) < 0.01                  # 67 held to the cut at 2.0 s
