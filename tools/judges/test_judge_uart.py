"""Reference judge (docs/FACTORY.md): the transmitter of fw/uart.s, judged
the way every catalogue protocol is. It was written for an existing
firmware so the judge writers have a working pattern. It is not part of the
catalogue count.

What a judge checks:
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults;
- decodes: sigrok's decoder at the pinned commit reads what was sent, with
  no warning or error annotation;
- timing: what the decoder does not check, measured on the edges;
- broken: an edited copy of the recording does not decode to the same;
- self-checks without firmware: the judge's own waveform passes and a broken
  copy fails; a firmware that only halts fails.
"""

import os
import random
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "uart.s"
TX = 18                    # uo2 (the firmware's TX)
BAUD = 115200


def messages():
    rng = random.Random(1)
    return [bytes(rng.randrange(256) for _ in range(rng.randrange(1, 9))) for _ in range(4)]


def div(clk_hz):
    return round(clk_hz / BAUD)


def model_edges(data, clk_hz, idle_bits=3):
    """The judge's own waveform: 8N1, idle high, least significant bit first."""
    bits = [1] * idle_bits
    for b in data:
        bits += [0] + [(b >> i) & 1 for i in range(8)] + [1]
    bits += [1] * idle_bits
    edges = []
    for i, v in enumerate(bits):
        if not edges or edges[-1][1] != v:
            edges.append((i * div(clk_hz), v))
    return edges, len(bits) * div(clk_hz)


def decoded(vcd, clk_hz):
    """(bytes, problems): the data sigrok's uart decoder reads, and any
    warning or error annotation."""
    anns = pj.decode(vcd, ["uart:rx=tx:baudrate=%d" % round(clk_hz / div(clk_hz))])
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text]
    data = [int(t, 16) for t in pj.texts(anns, "RX data") if len(t) == 2]
    return bytes(data), problems


def run_fw(clk_hz, path=None):
    rig = pj.Rig(path or pj.fw_path(FW), clk_hz)
    sent = b"".join(messages())
    rig.send(sent)
    rig.run(cycles=(len(sent) * 10 + 20) * div(clk_hz) + len(sent) * pj.HOST_GAP)
    return rig, sent


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_uart_fits(clk_hz):
    _, _, words = pj.assemble(pj.fw_path(FW), clk_hz)
    assert words <= 256
    ok, report = pj.check_timing(pj.fw_path(FW), clk_hz)
    assert ok, report


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_uart_decodes(clk_hz, tmp_path):
    rig, sent = run_fw(clk_hz)
    got, problems = decoded(rig.vcd(tmp_path / "tx.vcd", {"tx": TX}), clk_hz)
    assert not problems, problems[:5]
    assert got == sent, "sent %s, sigrok read %s" % (sent.hex(), got.hex())


def test_uart_timing():
    """Inside each frame (start bit to stop bit) every edge is a whole number
    of bit periods after the start edge, to within one cycle. The idle time
    between frames is free."""
    rig, sent = run_fw(pj.CLOCKS[0])
    d = div(pj.CLOCKS[0])
    e = [x for x in rig.edges(TX) if x[0] > 0]
    frames = 0
    i = 0
    while i < len(e):
        c0, v = e[i]
        if v != 0:
            i += 1
            continue
        frames += 1
        j = i + 1
        while j < len(e) and e[j][0] < c0 + 9.5 * d:
            off = e[j][0] - c0
            assert abs(off - round(off / d) * d) <= 1, "edge %d cycles into the frame at %d" % (off, c0)
            j += 1
        i = j
        while i < len(e) and e[i][1] == 1:
            i += 1
    assert frames == len(sent), "%d frames on TX for %d bytes" % (frames, len(sent))


@pj.need_sigrok()
def test_uart_broken(tmp_path):
    rig, sent = run_fw(pj.CLOCKS[0])
    e = rig.edges(TX)
    start = next(c for c, v in e if v == 0 and c > 0)          # the first start bit
    d = div(pj.CLOCKS[0])
    broken = pj.invert(e, start + 3 * d, start + 4 * d)          # data bit 2 of the first byte
    got, _ = decoded(rig.vcd(tmp_path / "b.vcd", {"tx": TX}, edges={"tx": broken}), pj.CLOCKS[0])
    assert got != sent


@pj.need_sigrok()
def test_uart_selfcheck_model(tmp_path):
    clk = pj.CLOCKS[0]
    sent = b"".join(messages())
    edges, t_end = model_edges(sent, clk)
    got, problems = decoded(pj.write_vcd(tmp_path / "m.vcd", clk, {"tx": edges}, t_end), clk)
    assert got == sent and not problems
    start = edges[1][0]
    broken = pj.invert(edges, start + 3 * div(clk), start + 4 * div(clk))
    got, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk, {"tx": broken}, t_end), clk)
    assert got != sent


@pj.need_sigrok()
def test_uart_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, sent = run_fw(pj.CLOCKS[0], str(null))
    got, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"tx": TX}), pj.CLOCKS[0])
    assert got != sent


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): one short message."""
    clk = clk_hz
    msg = b"Keyer\x00\xff"

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            got, problems = decoded(rig.vcd(os.path.join(d, "rtl.vcd"), {"tx": TX}), clk)
        assert not problems, problems[:5]
        assert got == msg, "sent %s, sigrok read %s" % (msg.hex(), got.hex())

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg), models=[],
                cycles=(len(msg) * 10 + 20) * div(clk), pins={"tx": TX}, check=check)


@pj.need_sigrok()
def test_uart_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
