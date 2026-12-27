"""The judges and the file handling of the bench runs with real peers
(docs/BENCH.md 8.11 and 8.12: tools/bench_devices.py, tools/bench_usb.py,
tools/bench_results.py, tools/protomodels_usb_mac.py), each on recordings
made from models in seconds, and each also shown a recording it must
refuse. The whole commands run on the golden model in
tools/test_bench_rehearsal.py (KEYER_REHEARSAL=1).

SPDX-License-Identifier: Apache-2.0
"""

import gzip
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.join(HERE, "judges")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ad3_capture  # noqa: E402
import bench  # noqa: E402
import bench_devices as bd  # noqa: E402
import bench_results as br  # noqa: E402
import bench_usb as bu  # noqa: E402
import proto_judge as pj  # noqa: E402
import protomodels as pm  # noqa: E402
import protomodels_usb_mac as mac  # noqa: E402
import test_bench_rehearsal as rh  # noqa: E402
import test_judge_usb_hid_keyboard as J  # noqa: E402

CLK = 50_000_000
BUF = 32 * 1024


# ---------------------------------------------------------------- recordings from traces

def trace_csv(path, trace, c0, rate, chans, n=None, centred=False):
    """A WaveForms CSV of a model's pad trace [(cycle, pad)] (the
    rehearsal's AD3 stand-in writes it), DIO lines as BENCH 8.1."""
    n = n if n is not None else BUF
    return rh.write_csv(path, trace, c0, rate, chans, n, None if centred else -10e-6, 0.0)


def packet_starts(trace, dp=4, dm=5, T=CLK / 1.5e6):
    """Cycles where a packet's SYNC begins: a J to K after an EOP's SE0 or
    after at least 8 bit times of J."""
    out, prev, since, before = [], None, 0, None
    for c, p in trace:
        s = ((p >> dp) & 1, (p >> dm) & 1)
        if s == prev:
            continue
        if prev == (0, 1) and s == (1, 0) and (before == (0, 0) or c - since >= 8 * T):
            out.append(c)
        before, prev, since = prev, s, c
    return out


def usb_run(steps, inbox=()):
    rig, host = J.run_model(CLK, steps, inbox=inbox)
    rig.run(cycles=3 * BUF)                                # the bus idle after the last step
    return rig, host


def usb_buffer(tmp_path, rig, host, payload, rate=25e6, name="b.csv", which=0):
    """The buffer the workspace of 8.12 would hold when armed just before the
    IN answered by Keyer's `which`-th packet carrying `payload` (None: the
    first NAK)."""
    pk = [p for p in host.packets if (p.name == "NAK" if payload is None else
                                      p.name in ("DATA0", "DATA1") and list(p.payload) == list(payload))]
    s = pk[which].start
    starts = packet_starts(rig.trace)
    tin = max(c for c in starts if c < s - 2)
    pre = int(10e-6 * CLK)
    path = str(tmp_path / name)
    trace_csv(path, rig.trace, tin - pre, rate, [9, 10])
    return path


HOLD_REPORT = bu.report_of(bu.HOLD)


@pytest.fixture(scope="module")
def good_run():
    steps = [dict(kind="idle", bits=20), dict(kind="reset"), J.ctl(0, J.SET_ADDRESS, ("ok", b"")),
             J.ctl(J.ADDR, J.SET_CONFIGURATION, ("ok", b"")),
             dict(kind="report", addr=J.ADDR, event=tuple(bu.HOLD), push=False, toggle=0, naks_before=0)]
    return usb_run(steps, inbox=list(bu.HOLD))


# ---------------------------------------------------------------- bench_results

@pytest.mark.parametrize("centred", [True, False])
def test_vcd_conversion_is_lossless(tmp_path, centred):
    """A Record-style CSV (times centred on 0) and a buffer-style one (times
    from the trigger) to an edge-only VCD and back: the same header,
    comments, rate, sample count and every channel's column, sample for
    sample; tools/ad3_capture.py reads the VCD as the same edges."""
    trace = [(0, 0), (37, 1 << 2), (80, (1 << 2) | (1 << 18)), (81, 1 << 18), (400, (1 << 20)), (999, 0)]
    for rate in (1e6, 250e3, 25e6):
        src = str(tmp_path / ("r%d.csv" % rate))
        trace_csv(src, trace, 0, rate, [1, 2, 3, 15], n=40 if rate < 1e7 else 2000, centred=centred)
        a = br.read_csv(src)
        vcd = str(tmp_path / ("r%d.vcd.gz" % rate))
        br.write_vcd_gz(a, vcd)
        b = br.read_vcd_table(vcd)
        assert (b.rate, b.n, b.header, b.comments) == (a.rate, a.n, a.header, a.comments)
        assert abs(b.t_first - a.t_first) < 1e-15
        for nm in a.names:
            assert b.samples(nm) == a.samples(nm), nm
        back = str(tmp_path / ("back%d.csv" % rate))
        br.write_csv(b, back)
        c = br.read_csv(back)
        assert all(c.samples(nm) == a.samples(nm) for nm in a.names) and c.n == a.n and c.rate == a.rate
        plain = str(tmp_path / ("r%d.vcd" % rate))
        with gzip.open(vcd, "rb") as fi, open(plain, "wb") as fo:
            fo.write(fi.read())
        t_end, sigs = ad3_capture.read_vcd(plain)
        for nm in a.names:
            assert ad3_capture.signal(sigs, nm.split()[-1]) == a.edges_ns(nm)
        assert t_end == a.t_end_ns()


def test_gzip_is_the_file(tmp_path):
    src = tmp_path / "x.csv"
    src.write_text("#c\n\nTime (s),DIO  9\n0,1\n")
    out = br.gzip_file(str(src), str(tmp_path / "x.csv.gz"))
    with gzip.open(out, "rt") as f:
        assert f.read() == src.read_text()
    with pytest.raises(br.ResultsError):               # one row and no '#Sample rate': the rate is unknown
        br.read_csv(out)


def test_terminal_log_tees(tmp_path, capsys):
    p = str(tmp_path / "terminal.log")
    with br.terminal_log(p):
        print("one")
        print("two")
    assert open(p).read() == "one\ntwo\n" and "one\ntwo\n" in capsys.readouterr().out


# ---------------------------------------------------------------- bench_usb's judge

@pj.need_sigrok()
def test_usb_buffer_with_in_data_ack_passes(tmp_path, good_run):
    rig, host = good_run
    ok, lines, info = bu.judge_file(usb_buffer(tmp_path, rig, host, HOLD_REPORT), HOLD_REPORT, addr=J.ADDR)
    assert ok, lines
    assert lines[0].startswith("IN ADDR %d EP 1 (CRC5: " % J.ADDR) and "Keyer's DATA0 [ 02 00 00 00 00 00 00 00 ]" \
        in lines[0] and "the Mac's ACK" in lines[0] and "address = ioreg's USB Address 42" in lines[0], lines
    assert 2.0 <= info["keyer_bits"] <= 6.5 and info["mac_bits"] <= 7.5, info


@pj.need_sigrok()
def test_usb_buffer_refusals(tmp_path, good_run):
    """A wrong report, another address than ioreg's, a rate too low, and a
    DATA packet with one bit time inverted (D+ and D- swapped) are refused."""
    rig, host = good_run
    path = usb_buffer(tmp_path, rig, host, HOLD_REPORT)
    ok, lines, _ = bu.judge_file(path, bu.report_of([0, 0x04]))
    assert not ok and any("carries 02 00 00 00 00 00 00 00, the report sent is 00 00 04" in ln for ln in lines), lines
    ok, lines, _ = bu.judge_file(path, HOLD_REPORT, addr=7)
    assert not ok and any("ioreg lists Keyer at USB Address 7" in ln for ln in lines), lines
    slow = usb_buffer(tmp_path, rig, host, HOLD_REPORT, rate=6.25e6, name="slow.csv")
    ok, lines, _ = bu.judge_file(slow, HOLD_REPORT)
    assert not ok and "6.2 MS/s" in lines[0], lines
    p = next(p for p in host.packets if p.name == "DATA0" and list(p.payload) == HOLD_REPORT)
    c0 = int(p.start + 20 * host.T)
    edges = {pin: pj.invert(rig.edges(pin), c0, int(c0 + host.T)) for pin in (J.DP, J.DM)}
    trace = sorted({c for e in edges.values() for c, _ in e})
    broken = []
    for c in trace:
        v = sum(ad3_capture.level_at(edges[pin], c) << pin for pin in (J.DP, J.DM))
        if not broken or broken[-1][1] != v:
            broken.append((c, v))
    starts = packet_starts(rig.trace)
    tin = max(c for c in starts if c < p.start - 2)
    bad = str(tmp_path / "crc.csv")
    trace_csv(bad, broken, tin - int(10e-6 * CLK), 25e6, [9, 10])
    ok, lines, _ = bu.judge_file(bad, HOLD_REPORT)
    assert not ok, lines


@pj.need_sigrok()
def test_usb_buffer_with_only_a_nak_fails(tmp_path):
    steps = [dict(kind="idle", bits=20), dict(kind="reset"), J.ctl(0, J.SET_ADDRESS, ("ok", b"")),
             J.ctl(J.ADDR, J.SET_CONFIGURATION, ("ok", b"")),
             dict(kind="report", addr=J.ADDR, event=tuple(bu.HOLD), push=True, toggle=0, naks_before=2)]
    rig, host = usb_run(steps)
    ok, lines, _ = bu.judge_file(usb_buffer(tmp_path, rig, host, None), HOLD_REPORT)
    assert not ok and lines[0].startswith("Keyer answered the IN with NAK: no report was waiting"), lines


@pj.need_sigrok()
def test_usb_buffer_with_no_ack_fails(tmp_path):
    """The host does not ACK Keyer's first DATA (the judge's lost ACK); the
    buffer from that IN holds IN, DATA, then the next IN: no ACK."""
    steps = [dict(kind="idle", bits=20), dict(kind="reset"), J.ctl(0, J.SET_ADDRESS, ("ok", b"")),
             J.ctl(J.ADDR, J.SET_CONFIGURATION, ("ok", b"")),
             dict(kind="report", addr=J.ADDR, event=tuple(bu.HOLD), push=False, toggle=0, naks_before=0,
                  drop_ack=True)]
    rig, host = usb_run(steps, inbox=list(bu.HOLD))
    ok, lines, _ = bu.judge_file(usb_buffer(tmp_path, rig, host, HOLD_REPORT, which=0), HOLD_REPORT)
    assert not ok and lines[-1].startswith("no ACK from the Mac after Keyer's DATA0 (next: IN ADDR 42 EP 1)"), lines
    ok, lines, _ = bu.judge_file(usb_buffer(tmp_path, rig, host, HOLD_REPORT, which=1, name="again.csv"),
                                 HOLD_REPORT)
    assert ok, lines                                    # the repeat, ACKed


@pj.need_sigrok()
def test_usb_buffer_the_hosts_ack_may_come_up_to_16_bit_times_late(tmp_path, good_run):
    """FACTORY_LOG FB-064. The host's 7.5 bit times are "measured at the
    host's port pins" (USB 2.0 7.1.18.1); through a hub and a cable Keyer's
    pins see more, and a device waits 16 (7.1.19.1, FACTS U11). The first run
    on the board measured 7.92 to 8.02 and was failed by a 7.5 limit. An ACK
    8 bit times after Keyer's DATA passes; one at 17 is refused."""
    rig, host = good_run
    ok, lines, info = bu.judge_file(usb_buffer(tmp_path, rig, host, HOLD_REPORT), HOLD_REPORT, addr=J.ADDR)
    assert ok, lines
    data = next(p for p in host.packets if p.name == "DATA0" and list(p.payload) == HOLD_REPORT)
    starts = packet_starts(rig.trace)
    ack = min(c for c in starts if c > data.start + 8 * host.T)          # the packet after Keyer's DATA
    tin = max(c for c in starts if c < data.start - 2)
    for bits, want in ((8.0, True), (15.0, True), (17.0, False)):
        late = int(round((bits - info["mac_bits"]) * host.T))
        moved = [(c + late if c >= ack - 1 else c, v) for c, v in rig.trace]
        path = str(tmp_path / ("late%d.csv" % bits))
        trace_csv(path, moved, tin - int(10e-6 * CLK), 25e6, [9, 10])
        ok, lines, got = bu.judge_file(path, HOLD_REPORT, addr=J.ADDR)
        assert ok == want, (bits, lines)
        assert abs(got["mac_bits"] - bits) < 0.3, (bits, got)
        if not want:
            assert any("16" in ln for ln in lines), lines


def test_usb_ioreg_block_is_keyers_only():
    m = mac.MacHost(CLK)
    assert bu.keyer_block(m.ioreg()) is None                     # not configured yet: only the other device
    m.configured = True
    text = m.ioreg()
    b = bu.keyer_block(text)
    assert b and '"idVendor" = 4617' in b and "OtherDevice" not in b and '"idProduct" = 4660' not in b
    assert bu.usb_address(b) == J.ADDR
    assert len(bu.blocks(text)) == 3


def test_usb_key_events():
    ev = bu.events("Keyer 1.\n")
    assert ev[0] == [bu.LSHIFT, 0x0E] and ev[1] == [0, 0]                  # K: Left Shift + k (0x0E)
    assert [e[1] for e in ev[::2]] == [0x0E, 0x08, 0x1C, 0x08, 0x15, 0x2C, 0x1E, 0x37, 0x28]
    with pytest.raises(bu.UsbError):
        bu.events("!")


def test_mac_stand_in_types_what_keyer_sends():
    """The Mac stand-in against the judge's own device model (no keyersim):
    enumeration, the tool's key events typed, Caps Lock answered with
    SET_REPORT (LED byte 02, then 00), every ACKed DATA toggling."""
    text = bu.events("ab") + [[0, bu.CAPS], [0, 0]] + bu.events("cd") + [[0, bu.CAPS], [0, 0]] + bu.events("e")
    dev = J.DevModel(CLK)
    rig = J.ModelRig(CLK, dev)
    host = mac.MacHost(CLK, poll_cycles=4000)
    rig.add(J.host_model(host))
    host.attach()
    rig.run(until=lambda r: host.configured, limit=2_000_000)
    assert host.configured and host.aborted is None
    for e in text:
        dev.inbox.extend(e)
    rig.run(until=lambda r: len(host.reports) >= len(text) and not host.led_pending and len(host.set_reports) == 2,
            limit=3_000_000)
    assert host.typed() == "abCDe", (host.typed(), host.reports[:4])
    assert [s for s in host.set_reports] == [(0x02, "ok"), (0x00, "ok")] and dev.outbox == [0x02, 0x00]
    assert not [e for e in host.errors if e[0] in ("toggle", "handshake", "control")], host.errors[:5]


# ---------------------------------------------------------------- bench_devices' judges

def _i2c_rig(addr, stream, slave=bench.OLED_ADDR):
    rig = pj.Rig(pj.fw_path("i2c_master.s"), CLK)
    s = pm.I2cSlaveModel(scl=2, sda=3, address=slave, min_high=1, min_low=1)
    rig.add(lambda r: s.on_cycle(r.m))
    rig.send(stream)
    n = sum(1 for _ in bd.i2c_writes(stream))
    rig.run(until=lambda r: len(r.out[0]) >= n, limit=2_000_000)
    rig.run(cycles=5000)
    return rig


@pj.need_sigrok()
def test_i2c_judge_reads_every_byte_and_its_ack(tmp_path):
    stream = bench.i2c_write(bench.OLED_ADDR, [0x00, 0xAE, 0xAF]) + bench.i2c_write(bench.OLED_ADDR, [0x40, 1, 2])
    p = dict(writes=bd.i2c_writes(stream))
    rig = _i2c_rig(bench.OLED_ADDR, stream)
    assert rig.out[0] == [0, 0]
    path = str(tmp_path / "rec.csv")
    trace_csv(path, rig.trace, 0, 1e6, [1, 2, 3, 4], n=int(rig.cycle / 50), centred=True)
    ok, lines, _ = bd.judge_i2c(br.read_csv(path), p)
    assert ok and "2 transfers, 6 data bytes to 3C, as sent; every address and byte ACKed (8 ACKs" in lines[0], lines


@pj.need_sigrok()
def test_i2c_judge_refuses_a_missing_ack(tmp_path):
    """No device at 0x3C (the module at 0x3D): every address NACKed."""
    stream = bench.i2c_write(bench.OLED_ADDR, [0x00, 0xAF])
    rig = _i2c_rig(bench.OLED_ADDR, stream, slave=0x3D)
    assert rig.out[0] and rig.out[0][0] != 0
    path = str(tmp_path / "nack.csv")
    trace_csv(path, rig.trace, 0, 1e6, [3, 4], n=int(rig.cycle / 50), centred=True)
    ok, lines, _ = bd.judge_i2c(br.read_csv(path), dict(writes=bd.i2c_writes(stream)))
    assert not ok and "NACK" in " ".join(lines), lines


def _square(f, periods, start_cycle=5000):
    half = CLK / (2 * f)
    tr = [(0, 0)]
    for k in range(2 * periods):
        tr.append((int(round(start_cycle + k * half)), (1 << 20) if k % 2 == 0 else 0))
    return tr


@pj.need_sigrok()
def test_buzzer_judge_frequency(tmp_path):
    p = bd.plan(CLK, hz=440.0, tone_s=0.05)
    tr = _square(p["f"], p["periods"])
    path = str(tmp_path / "buz.csv")
    trace_csv(path, tr, 0, 1e6, [1], n=int(tr[-1][0] / 50) + 2000, centred=True)
    ok, lines, _, f = bd.judge_buzzer(br.read_csv(path), p)
    assert ok and abs(f - 440.0) < 0.5, lines
    tr = _square(466.16, 23)                                      # a semitone up: refused
    path = str(tmp_path / "wrong.csv")
    trace_csv(path, tr, 0, 1e6, [1], n=int(tr[-1][0] / 50) + 2000, centred=True)
    ok, lines, _, _ = bd.judge_buzzer(br.read_csv(path), p)
    assert not ok and "NOT as sent" in lines[0], lines


def _ws_trace(grb, start=1000, t0h=20, t1h=40, bit=62, flip=None):
    tr, c, k = [(0, 0)], start, 0
    for byte in [b for px in grb for b in px]:
        for i in range(7, -1, -1):
            one = (byte >> i) & 1
            if flip == k:
                one ^= 1
            tr.append((c, 1 << 18))
            tr.append((c + (t1h if one else t0h), 0))
            c += bit
            k += 1
    return tr


@pj.need_sigrok()
def test_stick_judge_colours(tmp_path):
    p = bd.plan(CLK)
    path = str(tmp_path / "stick.csv")
    trace_csv(path, _ws_trace(bd.FRAME_GRB), 1000 - 500, 25e6, [1, 2, 3])
    ok, lines, _ = bd.judge_stick(br.read_csv(path), p)
    assert ok and "#080000 #000800 #000008 #040404; sent #080000 #000800 #000008 #040404: as sent" in lines[0], lines
    assert "inside" in lines[1], lines
    wrong = str(tmp_path / "wrong.csv")                       # LED 2's blue top bit sent as a 1: another colour
    trace_csv(wrong, _ws_trace(bd.FRAME_GRB, flip=2 * 24 + 16), 500, 25e6, [2])
    ok, lines, _ = bd.judge_stick(br.read_csv(wrong), p)
    assert not ok and "#000088" in lines[0], lines


def _merge(*lines):
    """A pad trace from per-pin edge lists {bit: [(cycle, level)]}."""
    ev = sorted((c, b, v) for b, e in lines for c, v in e)
    tr, p = [(0, 0)], 0
    for c, b, v in ev:
        p = (p & ~(1 << b)) | (v << b)
        if tr[-1][0] == c:
            tr[-1] = (c, p)
        else:
            tr.append((c, p))
    return tr


def test_together_needs_overlap(tmp_path):
    scl = (2, [(10000 + 500 * k, (k + 1) % 2) for k in range(200)])              # 10000 to 109500
    stick = (18, [(20000, 1), (20020, 0), (20062, 1), (20082, 0)])
    buz = (20, [(30000, 1), (60000, 0), (90000, 1), (130000, 0)])
    path = str(tmp_path / "t.csv")
    trace_csv(path, _merge(scl, stick, buz), 0, 1e6, [1, 2, 3], n=3000, centred=True)
    ok, lines = bd.judge_together(br.read_csv(path))
    assert ok and "the frame and the tone each overlap the I2C traffic" in lines[0], lines
    late = (20, [(c + 100000, v) for c, v in buz[1]])                            # the tone after the I2C
    path = str(tmp_path / "late.csv")
    trace_csv(path, _merge(scl, stick, late), 0, 1e6, [1, 2, 3], n=5000, centred=True)
    ok, lines = bd.judge_together(br.read_csv(path))
    assert not ok and "tone overlapping I2C: False" in lines[0], lines


def test_i2c_writes_and_plan():
    p = bd.plan(CLK)
    assert len(p["writes"]) == p["oled_writes"] == 10 and all(a == 0x3C for a, _ in p["writes"])
    assert p["frame"] == [12, 0, 0, 8, 0, 8, 0, 0, 0, 0, 8, 4, 4, 4] and len(p["frame"]) <= 16
    assert abs(p["f"] - 440.0) < 0.01 and p["periods"] == 660


def test_run_dir_keeps_earlier_attempts(tmp_path, capsys):
    d = br.run_dir("devices", str(tmp_path))
    assert os.listdir(d) == []
    open(os.path.join(d, "verdict.json"), "w").write("{}")
    d2 = br.run_dir("devices", str(tmp_path))
    assert d2 == d and os.listdir(d) == []
    assert os.listdir(str(tmp_path / "bench_results" / "devices.attempt1")) == ["verdict.json"]
    open(os.path.join(d, "terminal.log"), "w").write("")
    br.run_dir("devices", str(tmp_path))
    assert sorted(os.listdir(str(tmp_path / "bench_results"))) == ["devices", "devices.attempt1", "devices.attempt2"]
    assert "kept as bench_results/devices.attempt2" in capsys.readouterr().out
