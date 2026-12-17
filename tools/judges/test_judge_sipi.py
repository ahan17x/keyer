"""Hidden judge for catalogue tier 2, T2-6: sigrok's `sipi` (NXP Serial
Interprocessor Interface, Zipwire) stacked on `lfast` (NXP LVDS Fast
Asynchronous Serial Transmission). See TASK.md (the writer's sheet) and
facts.md (KT6.n).

Keyer is a SIPI initiator: it sends SIPI command frames inside LFAST frames
on one line, TXP on uo5, at LFAST's low data rate of 5 Mbit/s. The host puts
each command's fields in thread 0's inbox; the firmware adds the LFAST sync
and header, the SIPI header, the 32-bit data copies of an 8 or 16-bit write,
the CRC-16-CCITT and the end bit, and pushes the command byte to its outbox
when the frame is on the wire.

What a judge checks (docs/FACTORY.md):
- fits: 60 and 50 MHz, at most 256 words, keyerasm --check-timing 0 faults
  and no LATE, UNBOUNDED or LIMIT line;
- decodes: sigrok's lfast then sipi read every field that was sent, with
  "CRC OK" and no warning annotation from either layer;
- timing: what the decoders do not check, measured on the edges in cycles
  (the 5 Mbit/s bit time exactly, idle low between frames, the end bit);
- broken: a recording with one address bit inverted does not decode to the
  same frames;
- self-checks without firmware: the judge's own waveform passes and a
  broken copy fails; a firmware that only halts fails.
"""

import os
import random
import re
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import proto_judge as pj  # noqa: E402

FW = "sipi.s"
TX = 16 + 5                # uo5, pin 21: TXP
BAUD = 5_000_000           # LFAST low data rate, lfast_sysclk / 2 at 10 MHz (KT6.3)
GAP_BITS = 16              # TASK.md: at least 16 bit times low between frames
SYNC = 0xA84B              # KT6.4
STACK = ["lfast:data=txp", "sipi"]

# The commands Keyer sends (KT6.7, KT6.8): code -> (name in sigrok's sipi,
# address bytes, data bytes from the host, LFAST payload size code).
CMDS = {
    0x00: ("Read byte", 4, 0, 0b010),
    0x01: ("Read 2 byte", 4, 0, 0b010),
    0x02: ("Read 4 byte", 4, 0, 0b010),
    0x04: ("Write byte with ACK", 4, 1, 0b011),
    0x05: ("Write 2 byte with ACK", 4, 2, 0b011),
    0x06: ("Write 4 byte with ACK", 4, 4, 0b011),
    0x0C: ("Trigger with ACK", 0, 0, 0b001),
    0x12: ("Read 4-byte JTAG ID", 0, 0, 0b001),
}
SIZE_TEXT = {0b001: "32 bit / 4 byte", 0b010: "64 bit / 8 byte", 0b011: "96 bit / 12 byte"}


def bit_cycles(clk_hz):
    p = clk_hz / BAUD
    assert p == int(p), "5 Mbit/s is not a whole number of cycles at %d Hz" % clk_hz
    return int(p)


# ---------------------------------------------------------------- frames

def crc16(data):
    """CRC-16-CCITT, x^16 + x^12 + x^5 + 1, seed 0xFFFF, MSB first, no final
    XOR (KT6.9, KT6.10)."""
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


class Msg:
    """One SIPI command: tag 0..7, command code, SIPI channel 0..3, address
    (4 bytes or none), host data (1, 2, 4 bytes or none)."""

    def __init__(self, tag, cmd, ch, addr=b"", data=b""):
        name, na, nd, size = CMDS[cmd]
        assert len(addr) == na and len(data) == nd and 0 <= tag < 8 and 0 <= ch < 4
        self.tag, self.cmd, self.ch, self.addr, self.data = tag, cmd, ch, bytes(addr), bytes(data)
        self.name, self.size = name, size

    def host(self):
        """The bytes the host puts in thread 0's inbox."""
        return bytes([self.tag << 5 | self.cmd, self.ch]) + self.addr + self.data

    def data32(self):
        """The 32-bit data field: an 8 or 16-bit value is copied to fill it
        (KT6.11)."""
        return (self.data * (4 // len(self.data))) if self.data else b""

    def sipi(self):
        """The SIPI frame: header (channel in code table II, KT6.6), address,
        data, CRC."""
        body = bytes([self.tag << 5 | self.cmd, (0b100 | self.ch) << 1]) + self.addr + self.data32()
        c = crc16(body)
        return body + bytes([c >> 8, c & 0xFF])

    def lfast_header(self):
        """Payload size, logical channel type Data Channel A..D (0100b + ch),
        CTS 0 (KT6.5, KT6.6)."""
        return self.size << 5 | (0b0100 + self.ch) << 1

    def bits(self):
        """The frame's bits, first first: sync, header, payload, end bit 0
        (KT6.4, KT6.12)."""
        out = [(SYNC >> (15 - i)) & 1 for i in range(16)]
        for b in bytes([self.lfast_header()]) + self.sipi():
            out += [(b >> (7 - i)) & 1 for i in range(8)]
        return out + [0]

    def expect(self):
        """What sigrok's sipi shows for this frame, in order."""
        s = self.sipi()
        return ("%02X" % self.tag, self.name, str(0b100 | self.ch)) + \
            tuple("%02X" % b for b in s[2:-2]) + ("CRC OK",)

    def lfast_expect(self):
        return (SIZE_TEXT[self.size], "Data Channel %s" % "ABCD"[self.ch], "0")


def decoder_safe(msg):
    """sigrok's lfast drops a frame when, in its header state, no edge comes
    within 9.4 bit times (its timeout, then a reset). The judge sends only
    frames whose runs from bit 16 to bit 24 are at most 9 bits; a real LFAST
    receiver has no such limit, so this restricts the judge, not Keyer."""
    b = msg.bits()
    edges = [i for i in range(1, len(b)) if b[i] != b[i - 1]] + [len(b) + 64]
    return all(nxt - e <= 9 for e, nxt in zip(edges, edges[1:]) if 16 <= e <= 24)


def messages(seed=6, n=8):
    """Each command once, in a seeded random order, with random fields."""
    rng = random.Random(seed)
    cmds = list(CMDS)
    rng.shuffle(cmds)
    out = []
    for cmd in cmds[:n]:
        while True:
            _, na, nd, _ = CMDS[cmd]
            m = Msg(rng.randrange(8), cmd, rng.randrange(4),
                    bytes(rng.randrange(256) for _ in range(na)),
                    bytes(rng.randrange(256) for _ in range(nd)))
            if decoder_safe(m):
                out.append(m)
                break
    return out


def model_edges(msgs, clk_hz, gap_bits=GAP_BITS, lead_bits=4, tail_bits=32):
    """The judge's own waveform: idle low, each frame on the bit grid, then
    gap_bits of low before the next."""
    p = bit_cycles(clk_hz)
    bits = [0] * lead_bits
    for i, m in enumerate(msgs):
        bits += m.bits() + [0] * (gap_bits if i + 1 < len(msgs) else tail_bits)
    edges = [(0, 0)]
    for i, v in enumerate(bits):
        if edges[-1][1] != v:
            edges.append((i * p, v))
    return edges, len(bits) * p


# ---------------------------------------------------------------- decoding

def decoded(vcd):
    """(frames, lfast headers, problems). frames: one tuple per SIPI frame
    in sigrok's sipi annotation order (tag, command, channel, address and
    data bytes, CRC text); lfast: (size, channel type, CTS) per data frame;
    problems: every warning annotation and every sleep request."""
    anns = pj.decode(vcd, STACK)
    problems = [a for a in anns if "arning" in a.row or "rror" in a.text
                or (a.pd.startswith("lfast") and "sleep mode request" in a.text and not a.text.startswith("No"))]
    frames, cur = [], None
    for a in anns:
        if not a.pd.startswith("sipi") or "arning" in a.row:
            continue
        if cur is None or (len(cur) >= 3 and cur[-1].startswith(("CRC OK", "Have "))):
            cur = [a.text]
            frames.append(cur)
        else:
            cur.append(a.text)
    frames = [tuple(f) for f in frames]
    lf, cur = [], []
    for a in anns:
        if a.pd.startswith("lfast") and a.row == "Fields" and a.text != "Sync OK" \
                and len(a.text) != 2 and "sleep" not in a.text:
            cur.append(a.text)
            if len(cur) == 3:
                lf.append(tuple(cur))
                cur = []
    return frames, lf, problems


def check_decode(vcd, msgs):
    frames, lf, problems = decoded(vcd)
    assert not problems, "warning annotations: %s" % [(p.pd, p.text) for p in problems[:5]]
    want = [m.expect() for m in msgs]
    assert frames == want, "sigrok's sipi read\n  %s\nexpected\n  %s" % (frames, want)
    want_lf = [m.lfast_expect() for m in msgs]
    assert lf == want_lf, "sigrok's lfast headers\n  %s\nexpected\n  %s" % (lf, want_lf)


# ---------------------------------------------------------------- timing

def timing_problems(edges, msgs, clk_hz, t_end):
    """TASK.md's wire rules, on an edge list [(cycle, level)]: the line is low
    from reset; each frame's bits sit exactly on a grid of CLK_HZ / 5e6
    cycles from its first rising edge, end bit 0 included; at least
    GAP_BITS bit times of low separate one frame's end bit from the next
    frame's first edge; nothing else moves the line. Returns
    (problems, [(start, end) cycle of each frame])."""
    p = bit_cycles(clk_hz)
    out, spans = [], []
    e = list(edges)
    if e[0][1] != 0:
        return ["the line is not low at reset"], spans
    i = 1
    prev_end = None
    for k, m in enumerate(msgs):
        if i >= len(e):
            out.append("frame %d (%s) never starts" % (k, m.name))
            break
        t0 = e[i][0]
        if e[i][1] != 1:
            out.append("frame %d starts with a falling edge at cycle %d" % (k, t0))
            break
        if prev_end is not None and t0 - prev_end < GAP_BITS * p:
            out.append("frame %d starts %d cycles after the end bit of frame %d; at least %d" %
                       (k, t0 - prev_end, k - 1, GAP_BITS * p))
        bits = m.bits()
        want = []
        for j, v in enumerate(bits):
            if j == 0 or bits[j - 1] != v:
                want.append((t0 + j * p, v))
        end = t0 + len(bits) * p
        got = [x for x in e[i:] if x[0] < end]
        if got != want:
            bad = next((g, w) for g, w in zip(got + [None] * len(want), want + [None] * len(got)) if g != w)
            out.append("frame %d (%s): first wrong edge %s, expected %s (grid %d cycles from cycle %d)" %
                       (k, m.name, bad[0], bad[1], p, t0))
        i += len(got)
        spans.append((t0, end))
        prev_end = end
    if i < len(e) and len(spans) == len(msgs):
        out.append("%d edges after the last frame, from cycle %d" % (len(e) - i, e[i][0]))
    if spans and t_end < spans[-1][1]:
        out.append("the recording ends inside the last frame")
    return out, spans


# ---------------------------------------------------------------- running

TAIL_BITS = 40             # low after the last frame, so lfast's end-of-frame timeout fires


def budget(msgs, clk_hz, host_gap=pj.HOST_GAP):
    """The judge's run length: per frame its host bytes, its own bits and
    200 bit times more (TASK.md), plus 2000 cycles to start."""
    p = bit_cycles(clk_hz)
    return 2000 + sum(len(m.host()) * host_gap + (len(m.bits()) + 200) * p for m in msgs)


def need_fw(path=None):
    path = path or pj.fw_path(FW)
    assert os.path.exists(path), "%s does not exist yet (KEYER_FW_DIR=%s)" % (
        path, os.environ.get("KEYER_FW_DIR"))
    return path


def run_fw(clk_hz, msgs=None, path=None):
    msgs = msgs if msgs is not None else messages()
    rig = pj.Rig(need_fw(path), clk_hz)
    for m in msgs:
        rig.send(m.host())
    rig.run(until=lambda r: len(r.out[0]) >= len(msgs), limit=budget(msgs, clk_hz))
    rig.run(cycles=TAIL_BITS * bit_cycles(clk_hz))
    return rig, msgs


TIMING_FAULT = re.compile(r"^\s+(LATE|UNBOUNDED|LIMIT)\b")


def _fits(path, clk_hz):
    _, _, words = pj.assemble(path, clk_hz)
    assert words <= 256, "%d words" % words
    ok, report = pj.check_timing(path, clk_hz)
    assert ok, report
    bad = [ln for ln in report.splitlines() if TIMING_FAULT.match(ln)]
    assert not bad, "check-timing at %d Hz: %s" % (clk_hz, bad)


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sipi_fits(clk_hz):
    path = need_fw()
    _fits(path, clk_hz)
    if clk_hz == pj.CLOCKS[0]:      # and with no -D: the file's own .equ CLK_HZ
        p = subprocess.run([sys.executable, os.path.join(os.path.dirname(pj.__file__), "keyerasm.py"),
                            path, "--check-timing"], capture_output=True, text=True, timeout=120)
        out = p.stdout + p.stderr
        assert p.returncode == 0, out
        bad = [ln for ln in out.splitlines() if TIMING_FAULT.match(ln)]
        assert not bad, "check-timing with no -D: %s" % bad


@pj.need_sigrok()
@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sipi_decodes(clk_hz, tmp_path):
    rig, msgs = run_fw(clk_hz)
    want = [m.host()[0] for m in msgs]
    check_decode(rig.vcd(tmp_path / "tx.vcd", {"txp": TX}), msgs)
    assert rig.out[0] == want, "outbox %s, expected the command bytes %s" % (
        bytes(rig.out[0]).hex(), bytes(want).hex())


@pytest.mark.parametrize("clk_hz", pj.CLOCKS)
def test_sipi_timing(clk_hz):
    """Every frame exactly on the 5 Mbit/s grid (0 cycles of error), end bit
    0, at least GAP_BITS of low between frames, nothing else on the line,
    and each command byte pushed during its frame's end bit or after it and
    before the next frame starts."""
    rig, msgs = run_fw(clk_hz)
    problems, spans = timing_problems(rig.edges(TX), msgs, clk_hz, rig.cycle)
    assert not problems, problems[:5]
    p = bit_cycles(clk_hz)
    assert len(rig.out_at[0]) == len(msgs), "%d command bytes in the outbox for %d frames" % (
        len(rig.out_at[0]), len(msgs))
    for k, (t, (s, e)) in enumerate(zip(rig.out_at[0], spans)):
        nxt = spans[k + 1][0] if k + 1 < len(spans) else rig.cycle
        assert e - p <= t <= nxt, "frame %d: command byte pushed at cycle %d; its end bit is [%d, %d), " \
            "the next frame starts at %d" % (k, t, e - p, e, nxt)


def broken_edges(edges, msgs, clk_hz):
    """Invert one address bit (bit 3 of the first address byte) of the first
    frame that has an address."""
    p = bit_cycles(clk_hz)
    _, spans = timing_problems(edges, msgs, clk_hz, 1 << 62)
    k = next(i for i, m in enumerate(msgs) if m.addr)
    assert len(spans) > k, "frame %d is not on TXP" % k
    pos = 16 + 8 + 16 + 3
    t0 = spans[k][0]
    return pj.invert(edges, t0 + pos * p, t0 + (pos + 1) * p)


@pj.need_sigrok()
def test_sipi_broken(tmp_path):
    clk = pj.CLOCKS[0]
    rig, msgs = run_fw(clk)
    e = rig.edges(TX)
    vcd = rig.vcd(tmp_path / "b.vcd", {"txp": TX}, edges={"txp": broken_edges(e, msgs, clk)})
    frames, _, _ = decoded(vcd)
    assert frames != [m.expect() for m in msgs]


@pj.need_sigrok()
def test_sipi_selfcheck_model(tmp_path):
    for clk in pj.CLOCKS:
        msgs = messages()
        edges, t_end = model_edges(msgs, clk)
        check_decode(pj.write_vcd(tmp_path / "m.vcd", clk, {"txp": edges}, t_end), msgs)
        problems, _ = timing_problems(edges, msgs, clk, t_end)
        assert not problems, problems
        # the gap rule bites: frames 15 bit times apart fail the timing check
        e15, t15 = model_edges(msgs, clk, gap_bits=GAP_BITS - 1)
        assert timing_problems(e15, msgs, clk, t15)[0]
        # one cycle off the grid fails the timing check
        late = [(c + 1, v) if i == 5 else (c, v) for i, (c, v) in enumerate(edges)]
        assert timing_problems(late, msgs, clk, t_end)[0]
        # a broken copy fails the decode
        frames, _, _ = decoded(pj.write_vcd(tmp_path / "mb.vcd", clk,
                                            {"txp": broken_edges(edges, msgs, clk)}, t_end))
        assert frames != [m.expect() for m in msgs]
    # the CRC matches the reference manual's worked example (KT6.10)
    assert Msg(1, 0x06, 1, bytes.fromhex("11223344"), bytes.fromhex("CCDDEEFF")).sipi().hex() == \
        "260a11223344ccddeeffbf7d"
    assert Msg(2, 0x02, 2, bytes.fromhex("89ABCDEF")).sipi()[-2:].hex() == "6b80"


@pj.need_sigrok()
def test_sipi_selfcheck_null(tmp_path):
    null = tmp_path / "null.s"
    null.write_text("        halt\n")
    rig, msgs = run_fw(pj.CLOCKS[0], path=str(null))
    frames, _, _ = decoded(rig.vcd(tmp_path / "n.vcd", {"txp": TX}))
    assert frames != [m.expect() for m in msgs]
    assert timing_problems(rig.edges(TX), msgs, pj.CLOCKS[0], rig.cycle)[0]


def rtl_case(clk_hz=pj.CLOCKS[0]):
    """The nightly RTL run (test/test_catalogue.py) and the bench run
    (tools/bench_catalogue.py, at the board's clock): one frame, the
    reference manual's own example (a 32-bit write on channel 1 with
    transaction ID 1, CRC BF7Dh, KT6.10), 10 host bytes. LFAST has no rate
    below 5 Mbit/s, so the wire runs at 5 Mbit/s at every clock: a bench
    recording must sample at 50 MS/s or more (10 samples a bit); at 1 MS/s
    it cannot be judged."""
    clk = clk_hz
    msg = Msg(1, 0x06, 1, bytes.fromhex("11223344"), bytes.fromhex("CCDDEEFF"))
    p = bit_cycles(clk)

    def check(rig):
        if not pj.sigrok_ready():
            return
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"txp": TX}), [msg])

    return dict(fw=FW, clk_hz=clk, symbols={}, inbox=list(msg.host()), models=[],
                cycles=3000 + (len(msg.bits()) + GAP_BITS + TAIL_BITS) * p, pins={"txp": TX}, check=check)


@pj.need_sigrok()
def test_sipi_rtl_case():
    """rtl_case() on the golden model, the way test/test_catalogue.py runs it."""
    case = rtl_case()
    rig = pj.Rig(need_fw(pj.fw_path(case["fw"])), case["clk_hz"], case["symbols"], host_gap=0)
    rig.send(case["inbox"])
    for f in case["models"]:
        rig.add(f)
    rig.run(cycles=case["cycles"])
    case["check"](rig)
