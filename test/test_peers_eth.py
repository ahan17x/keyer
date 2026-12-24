# SPDX-License-Identifier: Apache-2.0
"""Keyer's 10BASE-T firmware judged from outside, on the chip through the
pads only (RTL, or the gate-level netlist with GATES=yes).

The judge is tools/peers_eth.py, written from published sources (the
factory's peers/eth/facts.md): its own Manchester decoder on TX+ / TX-
(uio0, uio1), its own encoder onto the receive comparator (ui3), its own
pcap writer, and TShark's own FCS check. The firmware is only assembled
from its path; its behaviour is judged against the contract it was given:

  fw/eth_10bt_tx.s   one 16-byte block in INBOX0 per frame: byte 0 cmd
                     (N = bits 3:0 data bytes, K = bits 7:4 blocks of 96
                     counting bytes), bytes 1..15 data; frame ff:ff:ff:ff:
                     ff:ff, 02:4b:45:59:45:52, 0x88B5, [cmd, d1..dN,
                     generated] (padded to 46 when K = 0), FCS; cmd pushed
                     to OUTBOX0 after each frame and its gap.
  fw/eth_10bt_echo.s CAP_CFG group 7, CAP_BUF 64 / LEN, REP_CFG group 7,
                     REP_BUF 64 / 0 before RUN; a good frame echoed on TX
                     byte for byte, FCS included; OUTBOX0 1 echoed, 2 FCS
                     bad, 3 not captured whole.

PadLockstep (test_catalogue_pads.py) runs the golden model of the whole
chip in lockstep and compares every pad every cycle; the judge's line
models act on the model's pads, which equal the design's. The host here
is this file's own (several blocks for TX; CAP/REP before RUN for RX).

Run from test/ (one test per process in the workflow):
  make NCORES=3 MEM512=1 KEYER_CLK_PS=16667 SIM_BUILD=sim_build/peers_eth \\
       COCOTB_TEST_MODULES=test_peers_eth COCOTB_TEST_FILTER=test_tx_min
  GATES=yes make SIM_BUILD=sim_build/gl_peers_eth KEYER_CLK_PS=16667 ... (the same)
KEYER_PEERS_PCAP_DIR: where the pcaps, TShark's text and a JSON record of
each test go (default sim_build/peers_eth_out).
"""

import json
import os
import random

os.environ.setdefault("KEYER_CLK_PS", "16667")      # 60 MHz: read by test_catalogue_pads at import

import cocotb  # noqa: E402
from cocotb.triggers import ClockCycles  # noqa: E402

import peers_eth as pe  # noqa: E402
import proto_judge as pj  # noqa: E402
from keyer_tb import SpiMaster, R_CTRL, R_INBOX0  # noqa: E402
from test import lineage_off  # noqa: E402
from test_catalogue_pads import PadLockstep, _start  # noqa: E402

CLK_HZ = 60_000_000
CLK_PS = int(os.environ["KEYER_CLK_PS"])
CLK_NS = CLK_PS / 1000.0
OUT = os.environ.get("KEYER_PEERS_PCAP_DIR") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "sim_build", "peers_eth_out")
SRC = "02:4b:45:59:45:52"
ETHERTYPE = 0x88B5
CAP_BASE, CAP_LEN = 64, 448
IDLE_CYCLES = 1500          # TX quiet this long (25 us, past the 9.6 us gap): the echo is over


class PeerSpi(SpiMaster):
    """SpiMaster whose reads may meet X on MISO while `allow_x` is set (a
    program-memory word nothing has written is X in the simulation's SRAM
    model): such a bit reads as 0 and is counted in `x_bits`. Everywhere
    else an X fails, as in SpiMaster."""

    allow_x = False
    x_bits = 0

    async def _byte(self, b, stale=False):
        got = 0
        for i in range(7, -1, -1):
            self.pads.set_spi(0, (b >> i) & 1, 0)
            await ClockCycles(self.dut.clk, self.half)
            self.pads.set_spi(1, (b >> i) & 1, 0)
            miso = str(self.dut.uo_out.value)[-1]
            if miso not in "01" and (stale or self.allow_x):
                self.x_bits += self.allow_x
                miso = "0"
            assert miso in "01", "MISO is %s when the host samples it" % miso
            got = (got << 1) | int(miso)
            await ClockCycles(self.dut.clk, self.half)
        return got


def _check_config():
    assert CLK_PS == 16667, "the firmware is assembled for 60 MHz: KEYER_CLK_PS must be 16667, not %d" % CLK_PS
    assert os.environ.get("KEYER_NCORES") == "3" and os.environ.get("KEYER_MEM512") == "1", \
        "the chip's configuration is NCORES=3 MEM512=1 (got %s, %s)" % (
            os.environ.get("KEYER_NCORES"), os.environ.get("KEYER_MEM512"))
    assert pe.need_scapy() is not None, "scapy is needed (pip install scapy)"
    assert pe.tshark_path(), "tshark is needed (KEYER_TSHARK or PATH)"


def _words(name):
    img, _, _ = pj.assemble(pj.fw_path(name), CLK_HZ, None, 512)
    used = max(i for i, w in enumerate(img) if w) + 1
    return img[:used]


async def _setup(dut, name):
    _check_config()
    words = _words(name)
    pads = await _start(dut)
    lineage_off(dut)                    # past word 255 (the capture buffer): off the lineage tile
    rx, rec = pe.RxDriver(bit=3), pe.PairRecorder(p=0, n=1)
    ls = PadLockstep(dut, pads, [rx, rec])
    spi = PeerSpi(dut, pads, half=4)
    return words, ls, spi, rec, rx


def _save(name, record, pcaps=()):
    os.makedirs(OUT, exist_ok=True)
    texts = {}
    for tag, frames in pcaps:
        p = os.path.join(OUT, "%s_%s.pcap" % (name, tag))
        pe.write_pcap(p, frames)
        txt = pe.tshark_text(p)
        with open(p[:-5] + ".tshark.txt", "w") as f:
            f.write(txt)
        texts[tag] = pe.tshark(p)
    record["tshark"] = texts
    with open(os.path.join(OUT, name + ".json"), "w") as f:
        json.dump(record, f, indent=1, default=str)
    return texts


def _tshark_all_good(res, lengths, what):
    assert [d["len"] for d in res] == lengths, "%s: TShark saw frame lengths %s, expected %s" % (
        what, [d["len"] for d in res], lengths)
    bad = [(d["number"], d["fcs_status"], d["protocols"], d["expert"]) for d in res if not d["good"]]
    assert not bad, "%s: TShark did not parse these with a good FCS: %s" % (what, bad)


def _frame_summary(ev, clk_ns=CLK_NS):
    ppm, dev, n = pe.timing(ev)
    return dict(start_ns=ev["start_ns"], length=len(ev["bytes"]), preamble_bits=ev["preamble_bits"],
                dribble=ev["dribble"], tail_ns=round(ev["tail_ns"], 1), tail_level=ev["tail_level"],
                errors=ev["errors"], rate_ppm=round(ppm, 1), max_dev_ns=round(dev, 2), crossings=n,
                last_bit_end_ns=ev["end_ns"] - ev["tail_ns"])


def _pulses(events):
    return [(round(e["start_ns"]), round(e["width_ns"], 1), e["level"]) for e in events if e["kind"] == "pulse"]


async def _wait(dut, cond, limit, step=500):
    """Poll cond() (a coroutine) every `step` cycles; False after `limit` cycles."""
    waited = 0
    while not await cond():
        if waited >= limit:
            return False
        await ClockCycles(dut.clk, step)
        waited += step
    return True


# ---------------------------------------------------------------- transmit

def _block(cmd, seed):
    rnd = random.Random(seed)
    return [cmd] + [rnd.randrange(256) for _ in range(15)]


def _expected_tx(block):
    cmd = block[0]
    n, k = cmd & 0xF, cmd >> 4
    payload = bytes([cmd] + block[1:1 + n])
    if k:
        payload += bytes(i & 0xFF for i in range(96 * k))
    else:
        payload += bytes(46 - len(payload))
    return pe.with_fcs(pe.scapy_frame(payload, src=SRC, ethertype=ETHERTYPE))


async def _tx_case(dut, name, cmds):
    words, ls, spi, rec, rx = await _setup(dut, "eth_10bt_tx.s")
    blocks = [_block(c, 100 + i) for i, c in enumerate(cmds)]
    expected = [_expected_tx(b) for b in blocks]
    budget = sum((len(e) + 8) * 8 * 6 + 2000 for e in expected) * 2 + 20000

    async def host():
        await spi.load_program(words)
        await spi.write(R_INBOX0, blocks[0])
        await spi.run(0b01)
        for b in blocks[1:]:
            # the next block goes in once the firmware has taken the last (a frame may be on the wire)
            async def empty():
                return (await spi.levels())[0] == 0
            assert await _wait(dut, empty, budget), "the firmware never took the block"
            await spi.write(R_INBOX0, b)

        async def all_out():
            return (await spi.levels())[1] >= len(blocks)
        done = await _wait(dut, all_out, budget, step=1000)
        return done, await spi.drain_outbox(0)

    done, outbox = await ls.host(host(), step=500)
    await ls.finish()
    events = rec.decode(CLK_NS)
    fr = pe.frames(events)
    rec_frames = [_frame_summary(e) for e in fr]
    gaps = [round(b["start_ns"] - a["last_bit_end_ns"], 1) for a, b in zip(rec_frames, rec_frames[1:])]
    record = dict(test=name, cmds=["0x%02X" % c for c in cmds], expected_lengths=[len(e) for e in expected],
                  frames=rec_frames, gaps_ns=gaps, pulses=_pulses(events), outbox=outbox,
                  cycles=ls.compared)
    res = _save(name, record, [("tx", [(e["bytes"], e["start_ns"]) for e in fr])])
    dut._log.info("%s: %d cycles compared at the pads; frames %s; gaps %s ns; link pulses %s; outbox %s",
                  name, ls.compared, [(f["length"], f["rate_ppm"], f["max_dev_ns"], f["tail_ns"]) for f in rec_frames],
                  gaps, record["pulses"], outbox)
    assert done, "the outbox never held %d bytes (it has %s)" % (len(blocks), outbox)
    assert len(fr) == len(expected), "decoded %d frames, expected %d: %s" % (
        len(fr), len(expected), [e.get("errors") for e in fr])
    for i, (e, want) in enumerate(zip(fr, expected)):
        assert not e["errors"], "frame %d: %s" % (i, e["errors"])
        assert e["preamble_bits"] == 64 and e["dribble"] == 0, (i, e["preamble_bits"], e["dribble"])
        assert e["bytes"] == want, "frame %d: %d bytes decoded, expected %d; first difference at byte %s" % (
            i, len(e["bytes"]), len(want), next((j for j, (a, b) in enumerate(zip(e["bytes"], want)) if a != b),
                                                min(len(e["bytes"]), len(want))))
        assert e["tail_level"] == 1, "frame %d: the start of idle is not positive" % i
        ppm, dev, _ = pe.timing(e)
        assert abs(ppm) <= pe.PPM_LIMIT, "frame %d: bit rate off by %.1f ppm" % (i, ppm)
        assert dev <= 20.0, "frame %d: a zero crossing %.1f ns off the bit grid (PE.14: 20 ns)" % (i, dev)
    assert all(g >= 9600.0 for g in gaps), "inter-frame gaps %s ns, below 96 bit times (PE.11)" % gaps
    _tshark_all_good(res["tx"], [len(w) for w in expected], "transmit")
    assert outbox == list(cmds), "outbox %s, expected the cmd bytes %s" % (outbox, list(cmds))


def _tx_test(name, cmds):
    async def run(dut):
        await _tx_case(dut, name, cmds)
    run.__name__ = run.__qualname__ = name
    return cocotb.test()(run)


# minimum (64 bytes with the FCS: K = 0 with N = 0 and 15), then sizes between, then the maximum
test_tx_min = _tx_test("test_tx_min", [0x00, 0x0F, 0x05])            # 64, 64, 64
test_tx_k1_k2 = _tx_test("test_tx_k1_k2", [0x13, 0x2A])              # 118, 221
test_tx_k7 = _tx_test("test_tx_k7", [0x79])                          # 700
test_tx_k15_n0 = _tx_test("test_tx_k15_n0", [0xF0])                  # 1459
test_tx_max = _tx_test("test_tx_max", [0xFF])                        # 1474, the longest


# ---------------------------------------------------------------- receive and echo

def rx_frame(length, seed, src="02:00:00:00:00:01"):
    """A scapy frame of `length` bytes with its FCS (length >= 64)."""
    rnd = random.Random(seed)
    return pe.with_fcs(pe.scapy_frame(bytes(rnd.randrange(256) for _ in range(length - 18)),
                                      dst=pe.BROADCAST, src=src, ethertype=ETHERTYPE))


def bad_fcs(frame):
    return frame[:-4] + bytes([frame[-4] ^ 0x01]) + frame[-3:]


def bad_bit(frame, byte=40, bit=3):
    """One payload bit flipped, the FCS left as it was."""
    b = bytearray(frame)
    b[byte] ^= 1 << bit
    return bytes(b)


async def _rx_case(dut, name, items, length=CAP_LEN, sweep=False):
    """items: [(frame with FCS, expected status or None, encode kwargs)]."""
    words, ls, spi, rec, rx = await _setup(dut, "eth_10bt_echo.s")
    rnd = random.Random(name)

    async def host():
        await spi.load_program(words)
        await spi.cap_config(7, 0, 0, 0, CAP_BASE, length)
        await spi.rep_config(7, 0, CAP_BASE, 0)
        await spi.run(0b01)
        await ClockCycles(dut.clk, 500)
        got = []
        for i, (frame, want, kw) in enumerate(items):
            kw = dict(kw)
            phase = kw.pop("phase_ns", None)
            phase = rnd.uniform(0, CLK_NS) if phase is None else phase
            kw.setdefault("seed", 1000 + i)
            wave = pe.encode(frame, **kw)
            lv = pe.comparator(pe.sample(wave, CLK_NS, phase))
            rx.send(lv)
            frame_cycles = len(lv)
            # the frame goes out; then a status byte, and the echo, if any, ends
            while rx.busy():
                await ClockCycles(dut.clk, 200)
            start = rx.started[-1]
            limit = frame_cycles * 2 + 6000

            async def status():
                return (await spi.levels())[1] > 0
            ok = await _wait(dut, status, limit)
            st = await spi.drain_outbox(0) if ok else []

            async def quiet():
                return rec.cycle - rec.last_change() >= IDLE_CYCLES
            await _wait(dut, quiet, limit, step=300)
            got.append(dict(index=i, length=len(frame), want=want, status=st, start_cycle=start,
                            rx_cycles=frame_cycles, phase_ns=round(phase, 3),
                            last_bit_end_ns=start * CLK_NS + wave[-1][0] - pe.TAIL_NS - phase,
                            encode={k: v for k, v in kw.items() if k != "beyond_limit"}))
        # what the capture holds, read over SPI with thread 0 stopped (isa.md 6:
        # IMEM_DATA); CR_COUNT is read first and reported. The words read are
        # those the last frame should fill (the buffer, for one too long).
        cnt = await spi.cr_count(3)
        await spi.write(R_CTRL, [0])
        await ClockCycles(dut.clk, 8)
        entries = []
        if read_words:
            spi.allow_x = True
            entries = await spi.read_entries(CAP_BASE, read_words)
            spi.allow_x = False
        return got, cnt, entries

    read_words = 0 if sweep else min(len(items[-1][0]), length)
    got, cnt, entries = await ls.host(host(), step=500)
    n = cnt[0] | ((cnt[2] & 1) << 8)
    await ls.finish()
    events = rec.decode(CLK_NS)
    echoes = pe.frames(events)
    echo_rec = [_frame_summary(e) for e in echoes]
    # the echoes after each frame: those that start before the next frame does
    for i, g in enumerate(got):
        t0 = g["start_cycle"] * CLK_NS
        t1 = got[i + 1]["start_cycle"] * CLK_NS if i + 1 < len(got) else float("inf")
        g["echoes"] = [k for k, e in enumerate(echoes) if t0 <= e["start_ns"] < t1]
        g["echo_equal"] = [echoes[k]["bytes"] == items[i][0] for k in g["echoes"]]
        if g["echoes"]:
            g["echo_gap_ns"] = round(echoes[g["echoes"][0]]["start_ns"] - g["last_bit_end_ns"], 1)
    last = items[-1][0]
    captured = bytes(w & 0xFF for w in entries)
    high = sorted(set(w >> 8 for w in entries))
    record = dict(test=name, items=got, echoes=echo_rec, pulses=_pulses(events), cr_count=cnt,
                  cr_count_recorded=n, captured_words_read=len(entries), captured_x_bits=spi.x_bits,
                  captured_high_bytes=["0x%02X" % h for h in high],
                  captured_matches_last=captured == last[:len(captured)],
                  captured_hex=captured[:64].hex(), cycles=ls.compared)
    res = _save(name, record, [("echo", [(e["bytes"], e["start_ns"]) for e in echoes])])
    dut._log.info("%s: %d cycles compared at the pads; statuses %s; echoes %s; CR_COUNT %s (recorded %d); "
                  "%d words read from %d (%d X bits), high bytes %s, low bytes equal the last frame %s; link pulses %d",
                  name, ls.compared, [(g["length"], g["want"], g["status"]) for g in got],
                  [(r["length"], r["errors"][:1]) for r in echo_rec], cnt, n, len(entries), CAP_BASE,
                  spi.x_bits, record["captured_high_bytes"],
                  record["captured_matches_last"], len(record["pulses"]))
    if sweep:
        return got, echoes
    statuses = [g["status"] for g in got]
    assert statuses == [[w] for _, w, _ in items], "outbox statuses %s, expected %s" % (
        statuses, [[w] for _, w, _ in items])
    want_echo = []
    for g, (frame, want, _) in zip(got, items):
        n_e = len(g["echoes"])
        assert n_e == (1 if want == 1 else 0), "frame %d (%d bytes, status %s): %d echoes" % (
            g["index"], len(frame), want, n_e)
        if want == 1:
            e = echoes[g["echoes"][0]]
            assert not e["errors"], "echo of frame %d: %s" % (g["index"], e["errors"])
            assert e["bytes"] == frame, "echo of frame %d: %d bytes, expected %d (first difference at %s)" % (
                g["index"], len(e["bytes"]), len(frame),
                next((j for j, (a, b) in enumerate(zip(e["bytes"], frame)) if a != b), None))
            want_echo.append(frame)
    _tshark_all_good(res["echo"], [len(w) for w in want_echo], "echo")
    # the capture of the last frame, as the host reads it back
    want_status = items[-1][1]
    first_diff = next((j for j, (a, b) in enumerate(zip(captured, last)) if a != b), None)
    if want_status in (1, 2):
        assert captured == last, "the captured bytes (low byte of each word from %d) differ from the " \
            "last frame at byte %s" % (CAP_BASE, first_diff)
    # status 3: the contract says nothing of the buffer's content; it is recorded, not judged
    return got, echoes


def _rx_test(name, items, **kw):
    async def run(dut):
        await _rx_case(dut, name, items, **kw)
    run.__name__ = run.__qualname__ = name
    return cocotb.test()(run)


J = pe.JITTER_LIMIT_NS
P = pe.PPM_LIMIT
test_rx_good_small = _rx_test("test_rx_good_small", [(rx_frame(64, 1), 1, {}), (rx_frame(100, 2), 1, {})])
test_rx_good_300 = _rx_test("test_rx_good_300", [(rx_frame(300, 3), 1, {})])
test_rx_good_448 = _rx_test("test_rx_good_448", [(rx_frame(448, 4), 1, {})])
test_rx_too_long = _rx_test("test_rx_too_long", [(rx_frame(449, 5), 3, {})])
test_rx_bad_fcs = _rx_test("test_rx_bad_fcs", [(bad_fcs(rx_frame(64, 6)), 2, {}),
                                               (bad_bit(rx_frame(200, 7)), 2, {}),
                                               (rx_frame(64, 8), 1, {})])
test_rx_ppm_plus = _rx_test("test_rx_ppm_plus", [(rx_frame(448, 9), 1, dict(ppm=+P))])
test_rx_ppm_minus = _rx_test("test_rx_ppm_minus", [(rx_frame(448, 10), 1, dict(ppm=-P))])
test_rx_jitter_alternate = _rx_test("test_rx_jitter_alternate",
                                    [(rx_frame(256, 11), 1, dict(jitter_ns=J, mode="alternate"))])
test_rx_jitter_random = _rx_test("test_rx_jitter_random",
                                 [(rx_frame(256, 12), 1, dict(jitter_ns=J, mode="sign")),
                                  (rx_frame(256, 13), 1, dict(jitter_ns=J, mode="uniform"))])
test_rx_jitter_ppm = _rx_test("test_rx_jitter_ppm",
                              [(rx_frame(256, 14), 1, dict(ppm=+P, jitter_ns=J, mode="uniform")),
                               (rx_frame(256, 15), 1, dict(ppm=-P, jitter_ns=J, mode="alternate"))])

SWEEP_J = tuple(float(v) for v in os.environ.get(       # KEYER_PEERS_SWEEP_J=0,13.5 for a short local run
    "KEYER_PEERS_SWEEP_J", "0,4,8,9,10,11,12,13.5,15,16,18,20").split(","))
SWEEP_DRAWS = 3             # frames per step: sampling phases 0, 1/3 and 2/3 of a cycle, each its own data and seed


async def _sweep(dut, mode):
    """Reported, not asserted: SWEEP_DRAWS 64-byte frames at each jitter of
    SWEEP_J (encode() mode `mode`, past the limit with beyond_limit), each
    with its outcome: the status bytes and whether the echo equals the
    frame. Logged and written to <name>_table.json: the frames echoed whole
    per step, the smallest jitter with a lost frame, and the largest at
    which every draw passed."""
    name = "test_rx_jitter_sweep_" + mode
    items = [(rx_frame(64, 2000 + int(j * 10) + 7 * len(mode) + 1000 * d), 1,
              dict(jitter_ns=j, mode=mode, beyond_limit=True, phase_ns=d * CLK_NS / SWEEP_DRAWS, seed=77 + d))
             for j in SWEEP_J for d in range(SWEEP_DRAWS)]
    got, echoes = await _rx_case(dut, name, items, sweep=True)
    rows = []
    for g, (frame, _, kw) in zip(got, items):
        rows.append(dict(mode=mode, jitter_ns=kw["jitter_ns"], status=g["status"],
                         echo_equal=g["echo_equal"], ok=g["status"] == [1] and g["echo_equal"] == [True]))
    per = {j: sum(r["ok"] for r in rows if r["jitter_ns"] == j) for j in SWEEP_J}
    first_fail = next((j for j in SWEEP_J if per[j] < SWEEP_DRAWS), None)
    all_pass = max((j for j in SWEEP_J if per[j] == SWEEP_DRAWS), default=None)
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, name + "_table.json"), "w") as f:
        json.dump(dict(rows=rows, passed_per_step=per, draws=SWEEP_DRAWS, first_fail_ns=first_fail,
                       largest_all_pass_ns=all_pass, limit_ns=J), f, indent=1)
    for r in rows:
        dut._log.info("sweep: %-9s %5.1f ns: status %s, echo equal %s", mode, r["jitter_ns"],
                      r["status"], r["echo_equal"])
    dut._log.info("sweep: %s: frames echoed whole per step %s of %d; first step with a loss %s ns; "
                  "largest step with none %s ns (the limit is %.1f ns)",
                  mode, ", ".join("%g: %d" % (j, per[j]) for j in SWEEP_J), SWEEP_DRAWS, first_fail, all_pass, J)


def _sweep_test(mode):
    async def run(dut):
        await _sweep(dut, mode)
    run.__name__ = run.__qualname__ = "test_rx_jitter_sweep_" + mode
    return cocotb.test()(run)


test_rx_jitter_sweep_uniform = _sweep_test("uniform")
test_rx_jitter_sweep_sign = _sweep_test("sign")
test_rx_jitter_sweep_alternate = _sweep_test("alternate")
