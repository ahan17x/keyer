"""tools/bench_replay.py: the OLED start-up recorded by one tile and replayed
by another with no firmware running, on the golden model (BENCH 8.4).

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bench  # noqa: E402
import bench_replay as br  # noqa: E402
import proto_judge as pj  # noqa: E402

_RUN = []


def _run():
    if not _RUN:
        _RUN.append(br.run_model("KEYER", 32, limit=3, log=lambda *a: None))
    return _RUN[0]


def test_transactions_keep_commands_whole_and_cover_the_frame():
    for h in (32, 64):
        ps = br.transactions("HELLO KEYER", h)
        cmds = [p[1:] for p in ps if p[0] == bench.CTRL_CMD]
        data = [b for p in ps if p[0] == bench.CTRL_DATA for b in p[1:]]
        assert all(len(p) <= br.CHUNK + 1 for p in ps)
        flat = [b for c in cmds for b in c]
        assert flat == bench.oled_init_cmds(h) + [0x21, 0, 127, 0x22, 0, h // 8 - 1]
        for c in cmds:                       # every write starts on a command
            assert br.commands(c) and sum(map(len, br.commands(c))) == len(c)
        assert data == bench.oled_frame("HELLO KEYER", h)


def test_idle_time_is_cut_and_nothing_else():
    e = {0: [(0, 1), (5_000_000, 0), (5_010_000, 1), (9_000_000_000, 0), (9_000_004_000, 1)],
         1: [(0, 1), (5_005_000, 0), (9_000_002_000, 1)]}
    t_end, out = br.squeeze_idle(70_000_000_000, e)
    assert [v for _, v in out[0]] == [v for _, v in e[0]] and [v for _, v in out[1]] == [v for _, v in e[1]]
    assert out[0][1:3] == [(1_000_000, 0), (1_010_000, 1)] and out[1][1] == (1_005_000, 0)   # short gaps kept
    assert out[0][3][0] == 2_010_000 and out[1][2][0] == 2_012_000 and out[0][4][0] == 2_014_000
    assert t_end == 3_014_000


def test_every_write_reaches_tile_0_in_one_push():
    """The bench run of 2026-12-26: a 17-byte message went to the 16-byte
    inbox in two pushes, 22 ms apart on the host's link; the bus waited
    with SCL low and the capture filled with idle entries before the STOP."""
    import keyerhost as kh
    for h in (32, 64):
        for text in ("REPLAYED BY KEYER", "KEYER", "HELLO KEYER"):
            assert all(len(bench.i2c_write(bench.OLED_ADDR, p)) <= kh.FIFO_DEPTH for p in br.transactions(text, h))


def test_record_then_replay_gives_the_same_transfers():
    rec, rep, recs = _run()
    assert len(rec) == 3 and rec == rep
    assert all(t[1] == bench.OLED_ADDR and t[3] == 0 and t[5] == "stop" for t in rep)
    assert all(len(e) < br.CAP_LEN for e in recs)


def test_a_recording_without_its_stop_is_refused():
    rec, rep, recs = _run()
    p = br.transactions("KEYER", 32)[0]
    assert br.check_entries(recs[0], bench.OLED_ADDR, p) is None
    assert "STOP" in br.check_entries(recs[0][:-1], bench.OLED_ADDR, p)
    assert br.check_entries(recs[0], bench.OLED_ADDR, p[:-1] + [p[-1] ^ 1]) is not None


def _i2c_vcd(path, payload, addr=0x3C, half_ns=5000):
    """An ideal I2C write on DIO 3 (SCL) and DIO 4 (SDA), as an AD3 VCD."""
    import ad3_capture
    t, scl, sda = 10_000, [(0, 1)], [(0, 1)]
    sda.append((t, 0))                                    # START
    t += half_ns
    for byte in [addr << 1] + list(payload):
        for k in range(9):
            bit = (byte >> (7 - k)) & 1 if k < 8 else 0   # the device ACKs
            scl.append((t, 0))
            sda.append((t + half_ns // 2, bit))
            scl.append((t + half_ns, 1))
            t += 2 * half_ns
    scl.append((t, 0))
    sda.append((t + half_ns // 2, 0))
    scl.append((t + half_ns, 1))
    sda.append((t + 2 * half_ns, 1))                      # STOP
    ad3_capture.write_vcd(path, t + 4 * half_ns, {3: scl, 4: sda})


@pj.need_sigrok()
def test_compare_reads_both_recordings_with_sigrok(tmp_path):
    a, b, c = (str(tmp_path / n) for n in ("a.vcd", "b.vcd", "c.vcd"))
    _i2c_vcd(a, [0x00, 0xAE, 0xAF])
    _i2c_vcd(b, [0x00, 0xAE, 0xAF])
    _i2c_vcd(c, [0x00, 0xAE, 0xAE])
    ta, tb, same = br.compare(a, b)
    assert same and len(ta) == 1
    assert ta[0] == ("Address write: 3C", "Write", "ACK", "Data write: 00", "ACK", "Data write: AE", "ACK",
                     "Data write: AF", "ACK")
    assert not br.compare(a, c)[2]


@pj.need_sigrok()
def test_compare_needs_transfers_and_the_text_written(tmp_path):
    """QA F24: two flat recordings are the same and are not a pass; nor are
    two equal recordings of something else than the record step wrote."""
    import json
    import ad3_capture
    flat, a, b, plan, other = (str(tmp_path / n) for n in ("flat.vcd", "a.vcd", "b.vcd", "oled.json", "other.json"))
    ad3_capture.write_vcd(flat, 1_000_000, {3: [(0, 1)], 4: [(0, 1)]})
    _i2c_vcd(a, [0x00, 0xAE, 0xAF])
    _i2c_vcd(b, [0x00, 0xAE, 0xAF])
    json.dump(dict(text="X", height=32, addr=bench.OLED_ADDR, payloads=[[0x00, 0xAE, 0xAF]], entries=[]), open(plan, "w"))
    json.dump(dict(text="Y", height=32, addr=bench.OLED_ADDR, payloads=[[0x00, 0xAE, 0xA4]], entries=[]), open(other, "w"))
    assert br.main(["compare", flat, flat, "--in", plan]) == 1
    assert br.main(["compare", a, flat, "--in", plan]) == 1
    assert br.main(["compare", a, b, "--in", plan]) == 0
    assert br.main(["compare", a, b, "--in", other]) == 1
    assert br.main(["compare", a, b, "--in", str(tmp_path / "none.json")]) == 1
    ta, tb, same = br.compare(flat, flat)
    assert same and ta == [] and not br.compare_verdict(ta, tb, same, [])[0]


def test_expected_transfers_are_the_model_runs():
    """The expected text is what the decoder on the golden model's record run gives."""
    rec, rep, recs = _run()
    pay = br.transactions("KEYER", 32)[:3]
    want = br.expected_transfers(pay, bench.OLED_ADDR)
    assert len(want) == len(rec) == 3
    assert [sum(1 for x in t if x.startswith("Data write")) for t in want] == [len(p) for p in pay]
