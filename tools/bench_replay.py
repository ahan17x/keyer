"""Capture and replay on the bench (docs/BENCH.md 8.4): record the OLED's
start-up I2C traffic once, then replay it from the capture buffer with no
firmware driving the bus. The display must come up the same.

    python3 tools/bench_replay.py --serial PORT --clock 50e6 record "REPLAY KEYER" [--out FILE]
    python3 tools/bench_replay.py --serial PORT --clock 50e6 replay [--in FILE]
    python3 tools/bench_replay.py model "REPLAY KEYER"       # both, on the golden model

Needs a Keyer-N build with at least two tiles (OWN, SEMANTICS 16).

record: tile 0 runs fw/i2c_master.s and sends the SSD1306 start-up (its
init commands, the address window, a full frame of text, tools/bench.py)
as short write transactions. Tile 1 runs nothing: its capture engine
watches uio2 (SCL) and uio3 (SDA), group 0 under mask 0xC, triggered on
the START (SDA low while SCL high, after not). One transaction is one
capture: arm, send it, wait for its status byte and a little more for the
STOP, disarm, read the entries, check that they decode (tools/keyerhost.py
decode_capture) to exactly the bytes sent, address ACKed, STOP included.
A transaction is short enough (CHUNK data bytes) that its entries fit one
capture buffer (511 entries: at most 3 entries a bit, 27 a byte), and
that its whole message to tile 0 fits the 16-byte inbox, so the host
sends it in one go: a message in two parts leaves the bus waiting for
the second with SCL low for as long as the host's link takes (22 ms on
the bench), and the capture writes an idle entry every 4095 clocks (82
us at 50 MHz) until its buffer is full. The entries of every
transaction go to a JSON file.

replay: every tile stopped (no firmware runs), OWN gives uio2 and uio3 to
tile 1, tile 1's PINMODE makes them open-drain, and each recording is
loaded into tile 1's program memory and replayed on the same two pins
(REP_CFG group 0, drive mask 0xC), one after the other. The replay drives
through the open-drain rules (CAPTURE.md): a 1 releases the line, a 0
pulls it low, so the ACK bits recorded low are pulled low while the
display pulls them low too.

The check on the bench is the display: power it off and on between record
and replay (the SSD1306 loses its RAM and its settings), and after replay
it shows the same text as after record. The AD3 can record both runs;
sigrok's i2c decoder must read the same transfers from both (BENCH 8.4).

model: both phases on the golden model (Keyer-N, three tiles) with an
I2C device ACKing 0x3C on the pins and a passive decoder on the bus; the
transfers seen during replay must equal those seen during record.
tools/test_bench_replay.py runs it.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bench  # noqa: E402
import keyerhost as kh  # noqa: E402

SCL_BIT, SDA_BIT = 2, 3          # uio2, uio3: bits 2 and 3 of group 0
GROUP, MASK = 0, 0xC
START_PAT = 1 << SCL_BIT          # SCL high, SDA low
IDLE_PINS = MASK                  # both released
CAP_BASE, CAP_LEN = 0, 511        # tile 1 holds no program: its whole memory
CHUNK = 10                        # data bytes a transaction: 12 on the wire, and a 16-byte message to tile 0
DEFAULT_OUT = os.path.join(HERE, "..", "captures", "replay", "oled.json")
CMD_LEN = {0xD5: 2, 0xA8: 2, 0xD3: 2, 0x8D: 2, 0x20: 2, 0xDA: 2, 0x81: 2, 0x21: 3, 0x22: 3}


def commands(cmds):
    """Split an SSD1306 command list into whole commands (FACTS M11: the
    two- and three-byte commands used here)."""
    out, i = [], 0
    while i < len(cmds):
        n = CMD_LEN.get(cmds[i], 1)
        out.append(cmds[i:i + n])
        i += n
    return out


def transactions(text, height=64, addr=bench.OLED_ADDR, chunk=CHUNK):
    """The start-up as a list of payloads (one write each, the control byte
    first): the init commands packed into writes of at most `chunk` bytes
    without splitting a command, the address window, then the frame in
    writes of `chunk` data bytes (horizontal addressing carries on from
    one write to the next)."""
    out, cur = [], []
    for c in commands(bench.oled_init_cmds(height)) + [[0x21, 0, 127, 0x22, 0, height // 8 - 1]]:
        if cur and len(cur) + len(c) > chunk:
            out.append([bench.CTRL_CMD] + cur)
            cur = []
        cur += c
    out.append([bench.CTRL_CMD] + cur)
    frame = bench.oled_frame(text, height)
    for i in range(0, len(frame), chunk):
        out.append([bench.CTRL_DATA] + frame[i:i + chunk])
    return out


def trim(entries):
    """Drop the idle entries after the last change (the bus is released
    then), so a replay ends at the STOP."""
    k = len(entries)
    while k > 1 and entries[k - 1][1] == entries[k - 2][1]:
        k -= 1
    return entries[:k]


def check_entries(entries, addr, payload):
    """The recording decodes to one write of `payload` to `addr`, ACKed,
    ending in a STOP with the bus released. Returns a problem or None."""
    if not entries:
        return "nothing recorded"
    if entries[-1][1] != IDLE_PINS:
        return "the recording ends with the bus held (pins %X): the STOP is missing" % entries[-1][1]
    res, _ = kh.decode_capture(entries, GROUP, "i2c", scl=SCL_BIT, sda=SDA_BIT, initial=IDLE_PINS)
    if res["errors"]:
        return "decode errors: %s" % (res["errors"][:3],)
    tr = res["transfers"]
    if len(tr) != 1:
        return "%d transfers decoded, 1 expected" % len(tr)
    _, a, rw, ack, data, end = tr[0]
    got = [b for b, _ in data]
    if (a, rw, ack, end) != (addr, 0, 0, "stop") or got != payload or any(k for _, k in data):
        return "decoded %s, expected a write of %d bytes to 0x%02X, all ACKed, then STOP" % (
            tr[0], len(payload), addr)
    return None


async def record(fe, h0, h1, payloads, addr, clock_hz, i2c_hz, settle, log=print):
    """Tile 0 sends each payload while tile 1 records it. Returns the list
    of trimmed recordings."""
    words, _ = bench._program("i2c_master.s", clock_hz) if i2c_hz is None else _i2c_program(clock_hz, i2c_hz)
    await fe.reset()
    for h in (h0, h1):
        await h.stop()
    await fe.own([1, 1, 1, 1])                       # uio0..3 to tile 0
    await h0.load_program(words)
    await h0.run(1)
    recs = []
    for i, p in enumerate(payloads):
        msg = bench.i2c_write(addr, p)
        if len(msg) > kh.FIFO_DEPTH:                  # two pushes: the bus would wait between them
            raise kh.KeyerError("write %d: a %d-byte message does not fit the inbox in one go" % (i, len(msg)))
        await h1.capture_config(GROUP, MASK, START_PAT, MASK, base=CAP_BASE, length=CAP_LEN)
        await h1.capture_arm()
        await h0.push(0, msg)
        st = await h0.pop(0, 1, wait=True)
        if st[0] != 0:
            raise kh.KeyerError("write %d: status %02X (no ACK from 0x%02X)" % (i, st[0], addr))
        await fe.t.idle(settle)                       # the STOP follows the status byte
        await h1.capture_disarm()
        await h1.wait_capture_done()
        s = await h1.cr_status()
        if s["overflow"]:
            raise kh.KeyerError("write %d: the capture overflowed" % i)
        e = trim(await h1.capture_read())
        bad = check_entries(e, addr, p)
        if bad:
            idle = sum(1 for (d, v), (_, w) in zip(e[1:], e) if v == w)
            raise kh.KeyerError("write %d: %s (%d entries of %d, %d of them idle)" % (i, bad, len(e), CAP_LEN, idle))
        recs.append(e)
        log("write %2d: %2d bytes, %3d entries" % (i, len(p) + 1, len(e)))
    await h0.stop()
    return recs


def _i2c_program(clock_hz, i2c_hz):
    import keyerasm
    with open(os.path.join(bench.FW, "i2c_master.s")) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": int(clock_hz), "I2C_HZ": int(i2c_hz)})
    return keyerasm.to_list(words, size=max(words) + 1), syms


async def replay(fe, h0, h1, recs, log=print):
    """No firmware: every tile stopped, uio2/uio3 to tile 1, open-drain,
    each recording replayed in turn."""
    for h in (h0, h1):
        await h.stop()
    await fe.own([1, 1, 2, 2])                       # uio2, uio3 to tile 1
    await h1.pinmode(1 << SCL_BIT | 1 << SDA_BIT)
    for i, e in enumerate(recs):
        await h1.replay_load(e, base=CAP_BASE)
        await h1.replay_config(GROUP, MASK, base=CAP_BASE, length=len(e))
        await h1.replay_start()
        await h1.wait_replay_done()
        s = await h1.cr_status()
        if s["underrun"]:
            raise kh.KeyerError("replay %d underran" % i)
    log("replayed %d recordings, no underrun" % len(recs))


def save(path, text, height, addr, clock_hz, payloads, recs):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as f:
        json.dump({"text": text, "height": height, "addr": addr, "clock_hz": clock_hz,
                   "group": GROUP, "mask": MASK, "payloads": payloads, "entries": recs}, f)


def load(path):
    with open(path) as f:
        d = json.load(f)
    return d, [[tuple(x) for x in e] for e in d["entries"]]


def run_model(text, height=64, limit=None, i2c_hz=400_000, clock_hz=50_000_000, log=print):
    """Record and replay on the golden model. Returns (transfers during
    record, transfers during replay, recordings)."""
    import protomodels as pm
    from keyersim_n import KeyerN, ModelTransport
    k = KeyerN(3)
    dev = pm.I2cSlaveModel(scl=SCL_BIT, sda=SDA_BIT, address=bench.OLED_ADDR, min_high=20, min_low=20)
    dec = [pm.I2cDecoder(scl=SCL_BIT, sda=SDA_BIT)]

    def oc(m):
        dev.on_cycle(m)
        dec[0].on_cycle(m)
    t = ModelTransport(k, on_cycle=oc)
    fe, h0, h1 = kh.KeyerHost(t, poll_limit=100000), kh.KeyerHost(t, core=0, poll_limit=100000), \
        kh.KeyerHost(t, core=1, poll_limit=100000)
    payloads = transactions(text, height)[:limit]
    recs = kh.run_sync(record(fe, h0, h1, payloads, bench.OLED_ADDR, clock_hz, i2c_hz, 2000, log))
    rec_tr = dec[0].transfers
    dec[0] = pm.I2cDecoder(scl=SCL_BIT, sda=SDA_BIT)
    kh.run_sync(replay(fe, h0, h1, recs, log))
    errs = dev.errors + dec[0].errors
    if errs:
        raise kh.KeyerError("bus errors: %s" % (errs[:3],))
    return rec_tr, dec[0].transfers, recs


def squeeze_idle(t_end, edges, keep_ns=1_000_000):
    """The recording with every stretch in which no line changes cut to
    `keep_ns`: the same edges in the same order with the same levels, and
    every gap shorter than that as it was. I2C is clocked by its own SCL,
    so the transfers read the same; sigrok-cli reads a VCD sample by sample
    at its 1 ns timescale, and 70 s of mostly idle bus takes it longer
    than the run. Returns (t_end, edges)."""
    ev = sorted((t, b, v) for b in edges for t, v in edges[b][1:])
    out = {b: [edges[b][0]] for b in edges}
    cut, last = 0, 0
    for t, b, v in ev:
        if t - last > keep_ns:
            cut += t - last - keep_ns
        last = t
        out[b].append((t - cut, v))
    if t_end - last > keep_ns:
        cut += t_end - last - keep_ns
    return t_end - cut, out


def i2c_transfers(path, scl_dio=3, sda_dio=4):
    """sigrok's i2c decoder (pinned) on an AD3 recording (CSV or VCD):
    [(address or data text, ...)] per transfer, from START to STOP."""
    import tempfile
    import ad3_capture
    import proto_judge as pj
    with tempfile.TemporaryDirectory() as d:
        if path.lower().endswith(".csv"):       # 70 s at 1 MS/s: too many rows to hold, so its changes only
            small = os.path.join(d, "changes.csv")
            ad3_capture.changes_csv(path, small)
            path = small
        t_end, sigs = ad3_capture.read_capture(path)
    edges = {0: ad3_capture.signal(sigs, scl_dio), 1: ad3_capture.signal(sigs, sda_dio)}
    t_end, edges = squeeze_idle(t_end, edges)
    with tempfile.TemporaryDirectory() as d:
        vcd = os.path.join(d, "i2c.vcd")
        ad3_capture.write_vcd(vcd, t_end, edges, names={0: "scl", 1: "sda"})
        anns = pj.decode(vcd, ["i2c:scl=scl:sda=sda"])
    out, cur = [], None
    for a in anns:
        if a.row not in ("Address/data", "Address/Data") and not a.row.lower().startswith("address"):
            continue
        t = a.text
        if t.startswith("Start"):
            cur = []
        elif t.startswith("Stop"):
            if cur is not None:
                out.append(tuple(cur))
            cur = None
        elif cur is not None:
            cur.append(t)
    return out, [a for a in anns if "arning" in a.row]


def compare(a, b):
    """The two recordings' transfers, and whether they are the same."""
    ta, wa = i2c_transfers(a)
    tb, wb = i2c_transfers(b)
    return ta, tb, ta == tb and not wa and not wb


def expected_transfers(payloads, addr):
    """What sigrok's i2c decoder prints for the writes of `payloads` to a
    display that ACKs each byte: one transfer a payload."""
    out = []
    for p in payloads:
        t = ["Address write: %02X" % addr, "Write", "ACK"]
        for b in p:
            t += ["Data write: %02X" % b, "ACK"]
        out.append(tuple(t))
    return out


def compare_verdict(ta, tb, same, want):
    """QA F24: two recordings that are the same are a pass only when there
    is something in them and it is what was written (`want`: the transfers
    of the record step's own payloads). (ok, why)."""
    if not ta or not tb:
        return False, "no transfer in %s: SCL (DIO 3) or SDA (DIO 4) is not on the bus" % (
            "either recording" if not ta and not tb else "the first recording" if not ta else "the second recording")
    if not same:
        return False, "the recordings differ"
    if want is None:
        return False, "nothing to compare with: the record step's file (captures/replay/oled.json) is missing"
    if ta != want:
        k = next((i for i, (x, y) in enumerate(zip(ta, want)) if x != y), min(len(ta), len(want)))
        return False, "not the text written: %d transfers for %d written, the first difference at transfer %d" % (
            len(ta), len(want), k)
    return True, "the same, and the %d writes of the text written" % len(want)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--serial", help="the Dock's serial port")
    ap.add_argument("--clock", type=float, default=bench.CLOCK_HZ,
                    help="the chip's clock, Hz (the Tang Primer build: 50e6)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record", help="send the start-up from tile 0, record it on tile 1")
    r.add_argument("text")
    r.add_argument("--height", type=int, choices=(32, 64), default=64)
    r.add_argument("--out", default=DEFAULT_OUT)
    p = sub.add_parser("replay", help="replay the recordings from tile 1, no firmware")
    p.add_argument("--in", dest="inp", default=DEFAULT_OUT)
    c = sub.add_parser("compare", help="sigrok's i2c on two AD3 recordings (record, replay)")
    c.add_argument("a")
    c.add_argument("b")
    c.add_argument("--in", dest="inp", default=DEFAULT_OUT, help="the record step's file: the text written")
    m = sub.add_parser("model", help="both on the golden model")
    m.add_argument("text")
    m.add_argument("--height", type=int, choices=(32, 64), default=32)
    m.add_argument("--limit", type=int, default=None, help="only the first N writes")
    a = ap.parse_args(argv)

    if a.cmd == "model":
        rec, rep, recs = run_model(a.text, a.height, a.limit)
        same = rec == rep
        print("record: %d transfers; replay: %d transfers; %s" % (len(rec), len(rep), "same" if same else "DIFFERENT"))
        return 0 if same else 1
    if a.cmd == "compare":
        ta, tb, same = compare(a.a, a.b)
        want = None
        if os.path.exists(a.inp):
            d, _ = load(a.inp)
            want = expected_transfers(d["payloads"], d["addr"])
        ok, why = compare_verdict(ta, tb, same, want)
        print("%s: %d transfers; %s: %d transfers; %s" % (a.a, len(ta), a.b, len(tb),
                                                           why if ok else "DIFFERENT or not as written: " + why))
        for k, (x, y) in enumerate(zip(ta, tb)):
            if x != y:
                print("first difference, transfer %d:\n  %s\n  %s" % (k, x, y))
                break
        return 0 if ok else 1
    if not a.serial:
        ap.error("--serial is needed on the board")
    clk = int(a.clock)
    t = kh.open_serial(a.serial, clk)
    fe = kh.KeyerHost(t, poll_limit=200000)
    h0, h1 = kh.KeyerHost(t, core=0, poll_limit=200000), kh.KeyerHost(t, core=1, poll_limit=200000)
    n, fev = kh.run_sync(fe.mcid())
    if n < 2:
        print("this build has %d tiles: record and replay need two (BENCH 6.2's NCORES=3 build)" % n)
        return 1
    print("chip: %d tiles, front end version %d" % (n, fev))
    if a.cmd == "record":
        payloads = transactions(a.text, a.height)
        recs = kh.run_sync(record(fe, h0, h1, payloads, bench.OLED_ADDR, clk, None, clk // 1000))
        save(a.out, a.text, a.height, bench.OLED_ADDR, clk, payloads, recs)
        print("record: %d writes, %d entries, saved to %s" % (
            len(recs), sum(map(len, recs)), os.path.relpath(a.out, os.path.join(HERE, ".."))))
        print("now: unplug the OLED's VCC wire (J4-1) for two seconds, plug it back, then run replay")
    else:
        d, recs = load(a.inp)
        if d["clock_hz"] != clk:
            print("note: recorded at %d Hz, replaying at %d Hz (the replay counts cycles)" % (d["clock_hz"], clk))
        kh.run_sync(replay(fe, h0, h1, recs))
        print("replay: done; the display should show %r as after record" % d["text"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
