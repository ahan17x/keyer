"""Judge of the catalogue's protocol 2, FlexRay (TASK.md beside this file).

Keyer is a FlexRay communication controller's transmitter on channel A at
2.5 Mbit/s: it drives TxD (uo5, pin 21) and TxEN (uo6, pin 22) of a bus
driver such as the TJA1080A. The host hands it frames (the five header
bytes, header CRC included, then the payload); the firmware adds TSS, FSS,
byte start sequences, the 24-bit frame CRC and FES.

The judge forms the bus driver's RxD from the two pins (RxD follows TxD
while TxEN is LOW and is HIGH while the transmitter is off; facts.md K2.13,
K2.14) and decodes it with sigrok's `flexray` (channel_type A, bitrate
2500000) and with the independent receiver in protomodels_flexray.py.
"""

import os
import random
import sys

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, ".."))
sys.path.insert(0, _HERE)
import proto_judge as pj  # noqa: E402
import protomodels_flexray as fr  # noqa: E402

FW = "flexray.s"
TXD = 21                   # uo5
TXEN = 22                  # uo6
STARTUP = 100              # cycles after reset in which both pins are ignored
SIGROK = ["flexray:channel=rxd:channel_type=A:bitrate=%d" % fr.BIT_RATE]


def bit_cycles(clk_hz):
    return clk_hz / fr.BIT_RATE


def frames():
    """Six frames, fixed seed: payloads of 0 to 8 two-byte words."""
    rng = random.Random(2)
    out = []
    for words in (3, 0, 8, 1, rng.randrange(1, 7), rng.randrange(1, 7)):
        sync = rng.randrange(2)
        startup = sync and rng.randrange(2)
        out.append(fr.make_frame(rng.randrange(1, 2048), rng.randrange(64),
                                 bytes(rng.randrange(256) for _ in range(2 * words)),
                                 sync=sync, startup=startup))
    return out


def host_bytes(f):
    return fr.header_bytes(f) + f.payload


def frame_bits(f):
    """FSS, the extended byte sequences of header, payload and CRC, FES."""
    data = host_bytes(f)
    data += fr.frame_crc(data).to_bytes(3, "big")
    bits = [1]
    for b in data:
        bits += [1, 0] + fr.bits_of(bytes([b]))
    return bits + [0, 1]


def frame_cycles(f, clk_hz):
    """An upper bound on one frame's time on the wire with the idle after it."""
    return int((5 + len(frame_bits(f)) + fr.CID + 12) * bit_cycles(clk_hz))


# ---------------------------------------------------------------- waveforms

def model_edges(fs, clk_hz, tss=4, idle_bits=16):
    """The judge's own transmitter: (txd, txen, t_end) edge lists in cycles."""
    b = bit_cycles(clk_hz)
    txd, txen = [(0, 0), (2, 1)], [(0, 0), (4, 1)]
    t0 = STARTUP + 20 * b
    for f in fs:
        bits = [0] * tss + frame_bits(f)
        txen.append((int(round(t0)), 0))
        for i, v in enumerate(bits):
            if txd[-1][1] != v:
                txd.append((int(round(t0 + i * b)), v))
        txen.append((int(round(t0 + len(bits) * b)), 1))
        t0 += (len(bits) + idle_bits) * b
    return txd, txen, int(t0 + 4 * b)


def rxd_edges(txd, txen):
    """The bus driver's RxD: TxD while TxEN is LOW, HIGH otherwise; HIGH in
    the first STARTUP cycles."""
    ts = sorted({0, STARTUP} | {c for c, _ in txd} | {c for c, _ in txen})
    d, e = fr.Line(txd), fr.Line(txen)
    out = []
    for t in ts:
        v = 1 if t < STARTUP else (d.level(t) if e.level(t) == 0 else 1)
        if not out or out[-1][1] != v:
            out.append((t, v))
    return out


# ---------------------------------------------------------------- decoding

def sigrok_frames(vcd):
    """([{field: value}], problems) as sigrok's flexray decoder reads them."""
    anns = pj.decode(vcd, SIGROK)
    out, problems = [], []
    for a in anns:
        t = a.text
        if ("bad" in t or "Collision" in t or "Dynamic trailing" in t
                or "arning" in a.row):
            problems.append(a)
        if t.startswith("Reserved bit: "):
            out.append({"data": [], "reserved": int(t.split(": ")[1])})
        elif not out:
            continue
        elif t.startswith("Payload preamble indicator: "):
            out[-1]["ppi"] = int(t.split(": ")[1])
        elif t.startswith("Null frame indicator: "):
            out[-1]["nf"] = 1 if t.endswith("data frame") else 0
        elif t.startswith("Sync frame indicator: "):
            out[-1]["sync"] = int(t.split(": ")[1])
        elif t.startswith("Startup frame indicator: "):
            out[-1]["startup"] = int(t.split(": ")[1])
        elif t.startswith("Frame ID: "):
            out[-1]["fid"] = int(t.split(": ")[1])
        elif t.startswith("Payload length: "):
            out[-1]["length"] = int(t.split(": ")[1])
        elif t.startswith("Header CRC: "):
            out[-1]["hcrc_ok"] = t.endswith("(OK)")
        elif t.startswith("Cycle: "):
            out[-1]["cycle"] = int(t.split(": ")[1])
        elif t.startswith("Data byte "):
            out[-1]["data"].append(int(t.split(": ")[1], 16))
        elif t.startswith("Frame CRC: "):
            out[-1]["crc_ok"] = t.endswith("(OK)")
        elif t.startswith("Frame end sequence"):
            out[-1]["fes"] = True
    return out, problems


def expected(f):
    return {"data": list(f.payload), "reserved": 0, "ppi": f.ppi, "nf": f.nf,
            "sync": f.sync, "startup": f.startup, "fid": f.fid, "length": f.length,
            "hcrc_ok": True, "cycle": f.cycle, "crc_ok": True, "fes": True}


def check_sigrok(vcd, fs):
    got, problems = sigrok_frames(vcd)
    assert not problems, "sigrok: %s" % [p.text for p in problems[:5]]
    want = [expected(f) for f in fs]
    assert got == want, "sigrok read\n%s\nsent\n%s" % (got, want)


def check_model(rxd, fs, clk_hz):
    got = fr.receive(rxd, bit_cycles(clk_hz))
    errs = [(i, r.errors) for i, r in enumerate(got) if r.errors]
    assert not errs, "receiver model: %s" % errs[:5]
    assert [r.frame for r in got] == list(fs), \
        "receiver model read %s, sent %s" % ([r.frame for r in got], list(fs))
    return got


def check_timing(txd, txen, fs, clk_hz):
    """The limits sigrok does not check (TASK.md, Timing)."""
    b = bit_cycles(clk_hz)
    rxd = rxd_edges(txd, txen)
    got = check_model(rxd, fs, clk_hz)
    en = [(c, v) for c, v in txen if c >= STARTUP]
    falls = [c for c, v in en if v == 0]
    rises = [c for c, v in en if v == 1]
    assert len(falls) == len(fs), "TxEN went LOW %d times for %d frames" % (len(falls), len(fs))
    rx_e = [c for c, _ in rxd]
    for i, r in enumerate(got):
        tss = r.fss_start - r.tss_start
        assert fr.TSS_MIN * b - 2 <= tss <= fr.TSS_MAX * b + 2, \
            "frame %d: TSS of %d cycles (3 to 5 bits of %g)" % (i, tss, b)
        for c in rx_e:
            if r.fss_start <= c <= r.fes_end + 1:
                off = c - r.fss_start
                assert abs(off - round(off / b) * b) <= 1, \
                    "frame %d: edge %d cycles after the FSS start, off the %g-cycle grid" % (i, off, b)
        fall = falls[i]
        assert r.tss_start - b / 2 <= fall <= r.tss_start, \
            "frame %d: TxEN fell at %d, TSS starts at %d" % (i, fall, r.tss_start)
        rise = [c for c in rises if c > fall]
        assert rise, "frame %d: TxEN never rose" % i
        assert r.fes_end - 1 <= rise[0] <= r.fes_end + b / 2, \
            "frame %d: TxEN rose at %d, the FES ends at %d" % (i, rise[0], r.fes_end)
        if i + 1 < len(got):
            assert got[i + 1].tss_start - r.fes_end >= fr.CID * b - 1, \
                "frame %d: %d idle cycles after it, %d bits needed" % (i, got[i + 1].tss_start - r.fes_end, fr.CID)
    return got


# ---------------------------------------------------------------- running

def run_fw(clk_hz, fs, path=None, host_gap=pj.HOST_GAP):
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz, host_gap=host_gap)
    for f in fs:
        rig.send(host_bytes(f))
    limit = STARTUP + sum(frame_cycles(f, clk_hz) for f in fs) + 2000
    rig.run(until=lambda r: len(r.out[0]) >= len(fs), limit=limit)
    rig.run(cycles=int((fr.CID + 4) * bit_cycles(clk_hz)))
    return rig


def rig_rxd(rig):
    return rxd_edges(rig.edges(TXD), rig.edges(TXEN))


def rxd_vcd(rig, path):
    return rig.vcd(path, {"rxd": TXD}, edges={"rxd": rig_rxd(rig)})


@pytest.fixture(scope="module")
def fw_runs():
    runs = {}

    def get(clk_hz):
        if clk_hz not in runs:
            runs[clk_hz] = run_fw(clk_hz, frames())
        return runs[clk_hz]
    return get


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_flexray_fits(clk_hz):
    path = pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist yet" % path
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_flexray_decodes(clk_hz, tmp_path, fw_runs):
    assert os.path.exists(pj.fw_path(FW)), "%s does not exist yet" % pj.fw_path(FW)
    rig = fw_runs(clk_hz)
    fs = frames()
    check_sigrok(rxd_vcd(rig, tmp_path / "rxd.vcd"), fs)
    check_model(rig_rxd(rig), fs, clk_hz)
    assert rig.out[0] == [f.length for f in fs], \
        "outbox %s, expected the payload lengths %s" % (rig.out[0], [f.length for f in fs])


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_flexray_timing(clk_hz, fw_runs):
    assert os.path.exists(pj.fw_path(FW)), "%s does not exist yet" % pj.fw_path(FW)
    rig = fw_runs(clk_hz)
    fs = frames()
    got = check_timing(rig.edges(TXD), rig.edges(TXEN), fs, clk_hz)
    rises = [c for c, v in rig.edges(TXEN) if v == 1 and c >= STARTUP]
    assert len(rig.out[0]) == len(fs), "outbox %s for %d frames" % (rig.out[0], len(fs))
    for i, (at, r) in enumerate(zip(rig.out_at[0], got)):
        rise = min(c for c in rises if c > r.tss_start)
        assert at >= rise, "frame %d: outbox byte at %d, before TxEN rose at %d" % (i, at, rise)


def broken_rxd(rxd, clk_hz):
    """Invert payload bit 3 of the first frame (frames()[0] has a payload)."""
    b = bit_cycles(clk_hz)
    r = fr.receive(rxd, b)[0]
    # FSS, then 5 header bytes of 10 bits, then the payload's BSS: bit 3
    # of the first payload byte starts 1 + 50 + 2 + 3 bits after the FSS.
    c0 = int(round(r.fss_start + 56 * b))
    return pj.invert(rxd, c0, c0 + int(round(b)))


@pj.need_sigrok()
def test_flexray_broken(tmp_path, fw_runs):
    assert os.path.exists(pj.fw_path(FW)), "%s does not exist yet" % pj.fw_path(FW)
    clk = pj.CLOCKS[0]
    rig = fw_runs(clk)
    fs = frames()
    broken = broken_rxd(rig_rxd(rig), clk)
    vcd = rig.vcd(tmp_path / "b.vcd", {"rxd": TXD}, edges={"rxd": broken})
    with pytest.raises(AssertionError):
        check_sigrok(vcd, fs)
    with pytest.raises(AssertionError):
        check_model(broken, fs, clk)


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_flexray_selfcheck_model(clk_hz, tmp_path):
    fs = frames()
    txd, txen, t_end = model_edges(fs, clk_hz)
    rxd = rxd_edges(txd, txen)
    check_sigrok(pj.write_vcd(tmp_path / "m.vcd", clk_hz, {"rxd": rxd}, t_end), fs)
    check_timing(txd, txen, fs, clk_hz)
    broken = broken_rxd(rxd, clk_hz)
    with pytest.raises(AssertionError):
        check_sigrok(pj.write_vcd(tmp_path / "mb.vcd", clk_hz, {"rxd": broken}, t_end), fs)
    with pytest.raises(AssertionError):
        check_model(broken, fs, clk_hz)
    # The timing check itself bites: a TSS of 6 bits, and TxEN released a
    # bit early.
    txd6, txen6, _ = model_edges(fs, clk_hz, tss=6)
    with pytest.raises(AssertionError):
        check_timing(txd6, txen6, fs, clk_hz)
    b = bit_cycles(clk_hz)
    early = [(c - int(b) if v == 1 and c > STARTUP else c, v) for c, v in txen]
    with pytest.raises(AssertionError):
        check_timing(txd, early, fs, clk_hz)


def test_flexray_selfcheck_crc():
    """The receiver model's CRCs against values worked by hand from the
    specification's algorithm (section 4.5.1): an all-zero header and
    payload leave the frame CRC as the initial register run through 40
    zeros; the header CRC of ID 1, length 0 is a fixed value sigrok also
    accepts (test_flexray_selfcheck_model)."""
    assert fr.crc([], 11, fr.HCRC_INIT, fr.HCRC_POLY) == 0x01A
    reg = 0xFEDCBA
    for _ in range(40):
        reg = ((reg << 1) & 0xFFFFFF) ^ (fr.CRC_POLY if reg & 0x800000 else 0)
    assert fr.frame_crc(bytes(5)) == reg
    f = fr.make_frame(1, 0, b"")
    assert fr.parse_header(fr.header_bytes(f)) == [0, 0, 1, 0, 0, 1, 0, f.hcrc, 0]


@pj.need_sigrok()
def test_flexray_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    clk = pj.CLOCKS[0]
    fs = frames()
    rig = run_fw(clk, fs, str(null))
    with pytest.raises(AssertionError):
        check_sigrok(rxd_vcd(rig, tmp_path / "n.vcd"), fs)
    with pytest.raises(AssertionError):
        check_model(rig_rxd(rig), fs, clk)


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): one frame of five
    two-byte words, 15 bytes in the inbox."""
    clk = clk_hz
    f = fr.make_frame(0x2A5, 17, bytes([0x4B, 0x65, 0x79, 0x65, 0x72, 0x00, 0xFF, 0x5A, 0xA5, 0x81]),
                      sync=1, startup=0)

    def check(rig):
        rxd = rxd_edges(rig.edges(TXD), rig.edges(TXEN))
        got = fr.receive(rxd, rig.clk_hz / fr.BIT_RATE)
        assert [r.frame for r in got] == [f] and not got[0].errors, \
            "receiver model read %s" % [(r.frame, r.errors) for r in got]
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            t_end = rxd[-1][0] + int(20 * rig.clk_hz / fr.BIT_RATE)
            check_sigrok(pj.write_vcd(os.path.join(d, "rtl.vcd"), rig.clk_hz, {"rxd": rxd}, t_end), [f])

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(host_bytes(f)), models=[],
                cycles=STARTUP + frame_cycles(f, clk) + int(40 * bit_cycles(clk)),
                pins={"txd": TXD, "txen": TXEN}, check=check)


@pj.need_sigrok()
def test_flexray_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    assert os.path.exists(pj.fw_path(case["fw"])), "%s does not exist yet" % pj.fw_path(case["fw"])
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for m in case["models"]:
        rig.add(m)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
