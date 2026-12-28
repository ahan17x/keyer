# SPDX-License-Identifier: Apache-2.0
"""Self-checks of the outside 10BASE-T judge (tools/peers_eth.py), with no
chip: scapy frame -> encoder -> sampled levels -> decoder -> pcap -> TShark,
and the planted faults each judge must catch. The tests that need scapy or
TShark skip, with the reason, when either is missing (the `check` job has
neither); the rest run anyway. Seconds."""

import binascii
import os
import struct

import pytest

import peers_eth as pe

HAVE_SCAPY = pe.need_scapy() is not None
TSHARK = pe.tshark_path()
need_scapy = pytest.mark.skipif(not HAVE_SCAPY, reason="scapy is not installed")
need_tshark = pytest.mark.skipif(TSHARK is None, reason="tshark is not installed (KEYER_TSHARK, PATH)")
CLK_NS = 16.667                 # the chip's clock in the testbench (60 MHz, KEYER_CLK_PS = 16667)
FINE_NS = 1.0                   # a near-analogue sampling grid
PAYLOADS = (46, 1456, 1500)     # 64, 1474 and 1518 bytes with the header and the FCS


def payload(n, seed=0):
    return bytes((seed + 7 * i + (i >> 8)) & 0xFF for i in range(n))


def line(frame, clk_ns=CLK_NS, phase_ns=4.0, **kw):
    """The frame on the wire, sampled per cycle, as (TX+, TX-) changes."""
    lv = pe.sample(pe.encode(frame, **kw), clk_ns, phase_ns)
    return pe.changes_from_pairs(pe.pair(lv)), len(lv)


def decode_one(frame, clk_ns=CLK_NS, invert=False, **kw):
    ch, n = line(frame, clk_ns, **kw)
    fr = pe.frames(pe.decode(ch, n, clk_ns, invert=invert))
    assert len(fr) == 1, fr
    return fr[0]


# ---------------------------------------------------------------- no scapy, no tshark

def test_fcs_vectors():
    # PE.7: CRC-32/ISO-HDLC check value; PE.8: the published frame's FCS
    assert binascii.crc32(b"123456789") == 0xCBF43926
    pub = bytes.fromhex("0010A47BEA8000123456789008004500002EB3FE000080110540C0A8002C"
                        "C0A8000404000400001A2DE8000102030405060708090A0B0C0D0E0F1011")
    assert len(pub) == 60 and pe.fcs(pub) == bytes.fromhex("B331881B")
    assert pe.fcs_ok(pe.with_fcs(pub)) and not pe.fcs_ok(pe.with_fcs(pub)[:-1] + b"\x00")


def test_manchester_convention():
    # PE.3: 1 = low then high; PE.6: least significant bit first
    assert pe.halves(pe.bits_lsb_first(b"\x01")) == [-1, +1] + [+1, -1] * 7
    w = pe.encode(b"", preamble=b"\xD5", tail_ns=300)
    # D5 = 1,0,1,0,1,0,1,1: -+ +- -+ +- -+ +- -+ -+ then the tail, positive
    assert [lv for _, lv in w] == [-1, +1, -1, +1, -1, +1, -1, +1, -1, +1, 0]
    assert w[-1][0] - w[-2][0] == pytest.approx(350.0)      # last half bit (50) and the 300 ns tail


def test_encoder_refuses_past_the_limits():
    f = bytes(64)
    with pytest.raises(pe.LimitError):
        pe.encode(f, jitter_ns=pe.JITTER_LIMIT_NS + 0.1)
    with pytest.raises(pe.LimitError):
        pe.encode(f, ppm=pe.PPM_LIMIT + 1)
    pe.encode(f, jitter_ns=pe.JITTER_LIMIT_NS, ppm=-pe.PPM_LIMIT)       # at the limits: accepted
    pe.encode(f, jitter_ns=20.0, beyond_limit=True)                     # asked for: accepted
    # 25 ns alternating makes some half bits zero wide: refused whatever is asked
    with pytest.raises(ValueError):
        pe.encode(f, jitter_ns=25.0, mode="alternate", beyond_limit=True)


def test_sampling_sees_a_change_in_the_next_cycle():
    w = [(0.0, 1), (20.0, -1), (50.0, 0)]
    # instants 0, 16.667, 33.333, 50: the change at 20 is first seen at 33.333
    assert pe.sample(w, 16.667, 0.0, 5) == [1, 1, -1, 0, 0]


def test_decoder_link_pulse_and_idle():
    ch = [(0, 0, 0), (100, 1, 0), (106, 0, 0), (2000, None, None)]
    ev = pe.decode(ch, 3000, CLK_NS)
    assert len(ev) == 1 and ev[0]["kind"] == "pulse" and ev[0]["level"] == 1
    assert ev[0]["width_ns"] == pytest.approx(6 * CLK_NS)


def test_pcap_header(tmp_path):
    p = str(tmp_path / "hdr.pcap")
    pe.write_pcap(p, [(bytes(64), 1000.0)])
    with open(p, "rb") as f:
        hdr = f.read(24)
    magic, vmaj, vmin, _, _, snap, lt = struct.unpack("<IHHiIII", hdr)
    assert (magic, vmaj, vmin, snap) == (0xA1B2C3D4, 2, 4, 65535)
    assert lt & 0xFFFF == 1 and lt >> 28 == 2 and lt >> 26 & 1 == 1        # PE.15, PE.16


# ---------------------------------------------------------------- scapy and tshark

def _pcap(tmp_path, name, frames):
    p = str(tmp_path / name)
    pe.write_pcap(p, [(f, 1000.0 * k) for k, f in enumerate(frames)])
    return p


@need_scapy
@pytest.mark.parametrize("n", PAYLOADS)
def test_round_trip_nominal(n, tmp_path):
    frame = pe.with_fcs(pe.scapy_frame(payload(n)))
    assert len(frame) == n + 18
    ev = decode_one(frame)
    assert ev["bytes"] == frame and not ev["errors"]
    assert ev["preamble_bits"] == 64 and ev["dribble"] == 0
    assert ev["tail_level"] == 1 and ev["tail_ns"] == pytest.approx(pe.TAIL_NS, abs=CLK_NS)
    ppm, dev, _ = pe.timing(ev)
    assert abs(dev) < CLK_NS            # crossings on the clock grid: off by under a cycle
    if TSHARK:
        r = pe.tshark(_pcap(tmp_path, "rt_%d.pcap" % n, [ev["bytes"]]))
        assert [(d["len"], d["parsed"], d["fcs_status"]) for d in r] == [(n + 18, True, "good")], r
        assert r[0]["type"] == "0x88b5" and r[0]["src"] == "02:4b:45:59:45:52"


@need_scapy
@pytest.mark.parametrize("mode", ["alternate", "sign", "uniform"])
@pytest.mark.parametrize("ppm", [pe.PPM_LIMIT, -pe.PPM_LIMIT])
def test_round_trip_at_the_limits(mode, ppm):
    """At the jitter and clock limits the decoder recovers every frame when
    the line is sampled finely (1 ns)."""
    for n in PAYLOADS:
        frame = pe.with_fcs(pe.scapy_frame(payload(n, seed=n)))
        ev = decode_one(frame, FINE_NS, ppm=ppm, jitter_ns=pe.JITTER_LIMIT_NS, mode=mode, seed=n)
        assert ev["bytes"] == frame and not ev["errors"], (n, ev["errors"][:3])
        assert pe.timing(ev)[0] == pytest.approx(ppm, abs=20.0)


@need_scapy
@need_tshark
def test_tshark_reports_bad_fcs_as_bad(tmp_path):
    good = pe.with_fcs(pe.scapy_frame(payload(46)))
    bad = good[:-4] + bytes([good[-4] ^ 1]) + good[-3:]
    r = pe.tshark(_pcap(tmp_path, "fcs.pcap", [good, bad, good]))
    assert [d["fcs_status"] for d in r] == ["good", "bad", "good"], r
    assert [d["good"] for d in r] == [True, False, True]
    assert "Bad checksum" in r[1]["expert"]
    txt = pe.tshark_text(str(tmp_path / "fcs.pcap"))
    assert "[FCS Status: Bad]" in txt and "[FCS Status: Good]" in txt


# ---------------------------------------------------------------- planted faults

def _on_the_wire(frame, fault):
    """Decode a line carrying `frame` with one fault planted; returns the
    decoded bytes (b"" when no frame came out)."""
    ch, n = line(frame)
    if fault == "bit":
        # one data bit inverted on the line: swap its two half bits (bit 200 after the SFD)
        w = pe.encode(frame)
        t_bit = (64 + 200) * pe.BIT_NS
        w = [(t, lv) for t, lv in w]
        lv = pe.sample(w, CLK_NS, 4.0)
        for k in range(len(lv)):
            t = 4.0 + k * CLK_NS
            if t_bit <= t < t_bit + pe.BIT_NS:
                lv[k] = -lv[k]
        ch, n = pe.changes_from_pairs(pe.pair(lv)), len(lv)
    elif fault == "truncate":
        lv = pe.sample(pe.encode(frame), CLK_NS, 4.0)
        cut = int((64 + 8 * (len(frame) - 10)) * pe.BIT_NS / CLK_NS)
        lv = lv[:cut] + [0] * 50                # the line goes idle 10 bytes early
        ch, n = pe.changes_from_pairs(pe.pair(lv)), len(lv)
    fr = pe.frames(pe.decode(ch, n, CLK_NS, invert=(fault == "invert")))
    return fr[0]["bytes"] if fr else b""


@need_scapy
@pytest.mark.parametrize("fault", ["bit", "fcs", "truncate", "invert"])
def test_planted_fault_is_caught(fault, tmp_path):
    frame = pe.with_fcs(pe.scapy_frame(payload(100)))
    sent = frame
    if fault == "fcs":
        sent = frame[:-1] + bytes([frame[-1] ^ 0x80])
    got = _on_the_wire(sent, fault)
    assert got != frame, "the comparison must fail"
    assert not pe.fcs_ok(got)
    if TSHARK:
        r = pe.tshark(_pcap(tmp_path, "fault_%s.pcap" % fault, [got if got else b"\x00"]))
        assert len(r) == 1 and not r[0]["good"], r
    # and the same path without the fault passes
    assert _on_the_wire(frame, None) == frame


@need_scapy
def test_jitter_beyond_the_limit_is_refused_and_what_happens():
    """Refused without beyond_limit; with it, the fine-sampled decoder's
    outcome at each step is printed (pytest -s), and it must fail somewhere
    below 25 ns alternating, where half bits vanish."""
    frame = pe.with_fcs(pe.scapy_frame(payload(46)))
    with pytest.raises(pe.LimitError):
        pe.encode(frame, jitter_ns=14.0)
    out = []
    for j in (14.0, 16.0, 18.0, 20.0, 22.0, 24.0, 24.9):
        ch, n = line(frame, FINE_NS, jitter_ns=j, mode="alternate", beyond_limit=True)
        fr = pe.frames(pe.decode(ch, n, FINE_NS))
        out.append((j, bool(fr) and fr[0]["bytes"] == frame))
    print("alternating jitter beyond the limit, fine sampling: %s" % out)
    assert out[0][1] and not all(ok for _, ok in out)


@need_scapy
def test_reference_60mhz_sampling_at_the_limit():
    """Reported, not asserted: how often this decoder recovers a 64-byte
    frame at the jitter limit when the line is sampled at the chip's
    60 MHz (16.667 ns), as a synchronous input sees it: the sampling adds up
    to one clock period to each change, on top of the 13.5 ns. Printed with
    pytest -s; the fine-sampled runs above recover every frame."""
    frame = pe.with_fcs(pe.scapy_frame(payload(46)))
    out = {}
    for mode in ("uniform", "sign", "alternate"):
        ok = 0
        for k in range(16):
            ch, n = line(frame, CLK_NS, phase_ns=k * CLK_NS / 16, jitter_ns=pe.JITTER_LIMIT_NS,
                         mode=mode, seed=k)
            fr = pe.frames(pe.decode(ch, n, CLK_NS))
            ok += bool(fr) and fr[0]["bytes"] == frame and not fr[0]["errors"]
        out[mode] = "%d/16" % ok
    print("this decoder at +-13.5 ns, sampled at 60 MHz: %s" % out)
