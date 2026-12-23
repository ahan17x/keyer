"""fw/can.s on the golden model: CAN 2.0A nodes on one open-drain wire.
Run: python3 -m pytest tools/test_fw_can.py -q

Each node is one Machine (one core) running the firmware. The bus is the
wired-AND of every node's drive. Frames are checked against the
independent protocol model (tools/protomodels_can.py): a passive
CanDecoder watches the wire, and a CanNode model can take part as
another node. Expected frames come from that model, not from the
firmware.
"""

import os
import random
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ad3_capture as ad3  # noqa: E402
import keyerasm  # noqa: E402
import protomodels_can as pc  # noqa: E402
from can_host import pack_frame, parse_records  # noqa: E402
from keyersim import Machine  # noqa: E402

FW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fw", "can.s")
CAN = 0                                     # uio0


def assemble(symbols=None):
    with open(FW) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols=symbols)
    return keyerasm.to_list(words), syms


class Bus:
    """Firmware nodes, model nodes and a decoder on one wire."""

    def __init__(self, clk_hz=50_000_000, bps=250_000, n_fw=2, models=()):
        self.words, self.syms = assemble({"CLK_HZ": clk_hz, "CAN_BPS": bps})
        s = self.syms
        self.bit = s["CAN_BIT"] * s["CAN_DIV"]
        self.sample = s["CAN_SP"] * s["CAN_DIV"]
        self.nodes = []
        for _ in range(n_fw):
            m = Machine()
            m.load(self.words)
            m.host_set_pc(1, s["feed"])
            self.nodes.append(m)
        self.models = list(models)
        self.model_out = [1] * len(self.models)
        self.dec = pc.CanDecoder(self.bit, self.sample)
        self.clk_hz = clk_hz
        self.edges = [(0, 1)]                    # (cycle, level) of the wire
        self.cycle = 0
        self.rx = [[] for _ in self.nodes]       # OUTBOX0 bytes
        self.outq = [[] for _ in self.nodes]     # frames waiting for INBOX1 room
        self.tx = [[] for _ in self.nodes]       # OUTBOX1 bytes
        self.slack = []                          # ticks left at each WAITD CAN_SP
        self.sp_pcs = {pc_ for pc_, w in enumerate(self.words)
                       if w == self._waitd_sp()}

    def _waitd_sp(self):
        import keyer_isa
        return keyer_isa.encode("WAITD", k=self.syms["CAN_SP"])

    def send(self, node, ident, data=()):
        """Queue a frame; the host moves it into INBOX1 when there is room."""
        self.outq[node].append(pack_frame(ident, data))
        self.feed()

    def feed(self):
        for m, q in zip(self.nodes, self.outq):
            while q and len(m.threads[1].inbox) <= 16 - len(q[0]):
                for b in q.pop(0):
                    assert m.host_inbox_push(1, b)

    def start(self, nodes=None):
        for i in (range(len(self.nodes)) if nodes is None else nodes):
            self.nodes[i].host_run(0, True)
            self.nodes[i].host_run(1, True)

    def level(self):
        low = any((m.uio_oe & 1) and not (m.uio_out & 1) for m in self.nodes)
        return 0 if low or 0 in self.model_out else 1

    def run(self, cycles):
        for _ in range(cycles):
            lv = self.level()
            if lv != self.edges[-1][1]:
                self.edges.append((self.cycle, lv))
            self.dec.on_level(self.cycle, lv)
            for k, node in enumerate(self.models):
                self.model_out[k] = node.on_cycle(self.cycle, lv)
            for m in self.nodes:
                m.ext_uio = 0xFE | lv
                t0 = m.threads[0]
                if (self.cycle & 1) == 0 and t0.running and t0.pc in self.sp_pcs \
                        and t0.period and not getattr(t0, "_at_sp", False):
                    self.slack.append(t0.deadline + self.syms["CAN_SP"] - t0.now)
                    t0._at_sp = True
                elif t0.pc not in self.sp_pcs:
                    t0._at_sp = False
                m.step()
            if self.cycle % 64 == 0:
                self.drain()
                self.feed()
            self.cycle += 1
        self.drain()

    def drain(self):
        """The host reads both outboxes of every node (between two steps)."""
        for i, m in enumerate(self.nodes):
            for tid, sink in ((0, self.rx[i]), (1, self.tx[i])):
                while (b := m.host_outbox_pop(tid)) is not None:
                    sink.append(b)

    def records(self, i, complete=True):
        recs, rest = parse_records(self.rx[i])
        assert rest == [] or not complete, rest     # a frame still on the wire
        return recs


def expect_frame(f, ident, data):
    assert f["errors"] == [], f["errors"]
    assert (f["id"], bytes(f["data"]), f["crc_ok"], f["acked"]) == (ident, bytes(data), True, True)


def expect_record(r, ident, data):
    bits = pc.frame_fields(ident, data)[1:]
    assert r["bits"] == bits and r["ok"] and not r["error"] and r["pad"] == 0


def test_layout():
    words, syms = assemble()                         # the default clock, 60 MHz (D-066)
    assert max(i for i, w in enumerate(words) if w) < 256
    assert syms["CLK_HZ"] == 60_000_000 and syms["CAN_BIT"] == 120 and syms["CAN_SP"] == 105
    _, s50 = assemble({"CLK_HZ": 50_000_000})
    assert s50["CAN_BIT"] == 100 and s50["CAN_SP"] == 88


@pytest.mark.parametrize("clk", [50_000_000, 60_000_000])
def test_two_cores_arbitrate(clk):
    """Both start the SOF on the same cycle; 0x244 beats 0x245 at ID-0; the
    loser becomes a receiver, ACKs, and sends again after the intermission;
    the winner ACKs that."""
    bus = Bus(clk_hz=clk)
    a, b = (0x244, b"\x01\x02\x03"), (0x245, b"\xAA")
    bus.send(0, *a)
    bus.send(1, *b)
    bus.start()
    bus.run(80_000)
    assert len(bus.dec.frames) == 2, bus.dec.errors
    expect_frame(bus.dec.frames[0], *a)
    expect_frame(bus.dec.frames[1], *b)
    gap = bus.dec.frames[1]["start"] - bus.dec.frames[0]["end"]
    # end = the sample point of the last EOF bit; then three intermission bits
    assert bus.bit - bus.sample + 3 * bus.bit <= gap < bus.bit - bus.sample + 3 * bus.bit + bus.bit // 4
    assert bus.tx == [[0x01], [0x02, 0x01]]
    for i in range(2):                      # every node records every frame, its own included
        recs = bus.records(i)
        assert len(recs) == 2
        expect_record(recs[0], *a)
        expect_record(recs[1], *b)
    assert min(bus.slack) > 0


@pytest.mark.parametrize("clk", [50_000_000, 60_000_000])
def test_sample_point_margin(clk):
    """The longest path from a bit start to its sample point leaves slack
    at 250 kbit/s; at 500 kbit/s the firmware would be late (D-064)."""
    bus = Bus(clk_hz=clk)
    bus.send(0, 0x000, b"\x00" * 8)         # stuffing everywhere, the longest frame
    bus.send(1, 0x7FF, b"\xFF" * 8)
    bus.start()
    bus.run(120_000)
    assert len(bus.dec.frames) == 2 and not bus.dec.errors
    assert min(bus.slack) >= 10
    fast = Bus(clk_hz=clk, bps=500_000)
    fast.send(0, 0x000, b"\x00" * 8)
    fast.send(1, 0x7FF, b"\xFF" * 8)
    fast.start()
    fast.run(60_000)
    assert min(fast.slack) <= 0


def test_model_node_receives_and_acks():
    bus = Bus(n_fw=1, models=[pc.CanNode(200, 175)])
    frames = [(0x123, b""), (0x7FF, b"\xFF" * 8), (0x000, b"\x00" * 5), (0x555, b"\x55\xAA")]
    for f in frames:
        bus.send(0, *f)
    bus.start()
    bus.run(140_000)
    assert [(f["id"], f["data"]) for f in bus.models[0].received] == frames
    for f, d in zip(bus.dec.frames, frames):
        expect_frame(f, *d)
    assert bus.tx[0] == [1] * len(frames)


def test_firmware_receives_model_frames():
    node = pc.CanNode(200, 175)
    node.idle_from = 4000                   # after the firmware's bus integration
    frames = [(0x0F0, b"\x12"), (0x001, b"\x00\x00\x00\x00\x00\x00\x00\x00"), (0x3C5, b"")]
    for f in frames:
        node.queue(*f)
    bus = Bus(n_fw=1, models=[node])
    bus.start()
    bus.run(100_000)
    assert len(node.sent) == len(frames) and not node.ack_errors
    recs = bus.records(0)
    for r, f in zip(recs, frames):
        expect_record(r, *f)


def _firmware_sof(setup):
    """Cycle of the firmware's first SOF, from a dry run with no other node."""
    bus = setup(None)
    while bus.level():
        bus.run(1)
        assert bus.cycle < 200_000, "no SOF (cycle cap, BUGS 98)"
    return bus.cycle


@pytest.mark.parametrize("lead", [0, 10])
def test_firmware_loses_to_model(lead):
    """The model node starts with a lower ID on the same cycle as the
    firmware's SOF, or `lead` cycles before it (the firmware then joins at
    the edge): the firmware loses, receives, ACKs and retries."""
    def setup(node):
        bus = Bus(n_fw=1, models=[node] if node else [])
        bus.send(0, 0x101, b"\x02")
        bus.nodes[0].host_run(0, True)
        bus.nodes[0].host_run(1, True)
        return bus
    sof = _firmware_sof(setup)
    node = pc.CanNode(200, 175)
    node.queue(0x100, b"\x01")
    node.idle_from = sof - 1 - lead          # its SOF starts at sof - lead
    bus = setup(node)
    bus.run(60_000)
    ids = [f["id"] for f in bus.dec.frames]
    assert ids[:2] == [0x100, 0x101], (ids, bus.dec.errors)
    assert not bus.dec.errors
    assert bus.tx[0] == [0x02, 0x01]
    assert [(r["id"], r["ok"]) for r in bus.records(0)] == [(0x100, True), (0x101, True)]


def test_ack_error_retries():
    """Alone on the bus nobody ACKs: the frame is sent again and again."""
    bus = Bus(n_fw=1)
    bus.send(0, 0x321, b"\x42")
    bus.start()
    bus.run(60_000)
    assert len(bus.dec.frames) >= 2
    assert all(not f["acked"] for f in bus.dec.frames[:2])
    assert bus.tx[0][:2] == [0x02, 0x02]
    recs = bus.records(0, complete=False)
    assert recs and all(r["error"] for r in recs)


class _Glitch:
    """A model node that pulls the wire low between cycles a and b."""

    def __init__(self):
        self.a = self.b = -1

    def on_cycle(self, cycle, level):
        return 0 if self.a <= cycle < self.b else 1


@pytest.mark.parametrize("clk,k", [(60_000_000, 14), (50_000_000, 12)])
def test_error_flag_with_the_longest_pad(clk, k):
    """docs/outside_cores.md B14: the record is padded while the error flag
    is on the wire, so the 11-bit count starts at the flag's end. The worst
    case (a sweep of every bit of 8-byte frames, 2026-12-22): a bit error
    just after DLC 8 is seen, 80 bits to pad, here at raw bit k. The flag
    may outlast six bits, but not the 13 dominant bits another node
    tolerates (FACTS_PROTOCOLS OC11); the record is the padded one."""
    bus = Bus(clk_hz=clk, n_fw=1, models=[_Glitch()])
    bus.send(0, 0x0AA, b"\xFF" * 8)
    bus.start()
    bus.run(3000)
    m = bus.nodes[0]

    def keyer_low():
        return (m.uio_oe & 1) and not (m.uio_out & 1)
    while not keyer_low():
        bus.run(1)
    sof = bus.cycle
    g = bus.models[0]
    g.a, g.b = sof + k * bus.bit + bus.bit // 4, sof + k * bus.bit + 3 * bus.bit // 4
    runs, start = [], None
    for _ in range(40 * bus.bit):
        bus.run(1)
        if keyer_low():
            start = bus.cycle if start is None else start
        elif start is not None:
            runs.append((start, bus.cycle - start))
            start = None
    flag = max(d for a, d in runs if a > g.a) / bus.bit
    assert 6 <= flag < 13, flag
    assert flag > 9, "the case no longer pads the most: sweep again (%.2f bits)" % flag
    r = bus.records(0, complete=False)[0]
    assert r["error"] and r["dlc"] == 8 and len(r["bits"]) == 97 and r["pad"] == 0
    assert bus.tx[0][:1] == [2]


def test_random_frames_between_cores():
    rng = random.Random(7)
    bus = Bus()
    bus.start()
    bus.run(3000)                           # both past bus integration
    sent = []
    for _ in range(4):
        i = rng.randrange(2)
        f = (rng.randrange(2048), bytes(rng.randrange(256) for _ in range(rng.randrange(9))))
        bus.send(i, *f)
        bus.run(40_000)
        sent.append(f)
    assert [(f["id"], bytes(f["data"])) for f in bus.dec.frames] == sent
    assert not bus.dec.errors
    for i in range(2):
        assert [(r["id"], r["data"]) for r in bus.records(i)] == sent


@pytest.mark.skipif(not shutil.which("sigrok-cli") and not os.environ.get("KEYER_REQUIRE_SIGROK"),
                    reason="sigrok-cli not installed")
def test_sigrok_decodes_the_arbitration(tmp_path):
    """sigrok's own CAN decoder (independent of ours) reads the wire of the
    two-core arbitration: both frames, their identifiers, data, and ACKs,
    and no warning."""
    bus = Bus()
    a, b = (0x244, b"\x01\x02\x03"), (0x245, b"\xAA")
    bus.send(0, *a)
    bus.send(1, *b)
    bus.start()
    bus.run(80_000)
    ns = 1e9 / bus.clk_hz
    vcd = tmp_path / "can.vcd"
    ad3.write_vcd(str(vcd), int(bus.cycle * ns), {0: [(int(c * ns), v) for c, v in bus.edges]},
                  {0: "can"})
    res = subprocess.run(["sigrok-cli", "-i", str(vcd), "-P",
                          "can:can_rx=can:nominal_bitrate=250000:sample_point=87.5"],
                         capture_output=True, text=True, check=True).stdout
    lines = [ln.split(": ", 1)[1] for ln in res.splitlines() if ": " in ln]
    assert not [ln for ln in lines if "arn" in ln or "rror" in ln], res
    ids = [ln for ln in lines if ln.startswith("Identifier: ")]
    assert ids[0].startswith("Identifier: 580 (0x244)") and ids[1].startswith("Identifier: 581 (0x245)"), res
    data = [ln for ln in lines if ln.startswith("Data byte")]
    assert [int(ln.split("0x")[1][:2], 16) for ln in data] == [1, 2, 3, 0xAA], res
    assert [ln for ln in lines if ln.startswith("ACK slot")] == ["ACK slot: ACK"] * 2, res
    crcs = [int(ln.split("0x")[1], 16) for ln in lines if ln.startswith("CRC-15 sequence")]
    assert crcs == [pc.crc15(pc.frame_fields(*f)[:-15]) for f in (a, b)], res


def test_pair_on_the_keyer_n_model():
    """can_host.pair, the board's two-tile exchange (BENCH 5), on the Keyer-N
    model through the same host code: 0x244 from tile 0 wins, 0x245 from
    tile 1 retries, both tiles record both frames."""
    import keyerhost
    import keyersim_n
    from can_host import pair
    m = keyersim_n.KeyerN(n=2)
    t = keyersim_n.ModelTransport(m, half=4)
    keyerhost.run_sync(t.reset())
    frames = [[(0x244, b"\x01\x02\x03")], [(0x245, b"\xAA")]]
    got = keyerhost.run_sync(pair(t, frames))
    for recs, _ in got:
        assert [(r["id"], r["data"], r["ok"]) for r in recs] == [(0x244, b"\x01\x02\x03", True), (0x245, b"\xAA", True)]
    assert got[0][1] == [1] and got[1][1] == [2, 1]
