"""docs/BENCH.md 8.13, the part that needs no new wire: the 60 MHz board
build (fpga/tangprimer25k, MHZ=60: the Dock's 50 MHz through the FPGA's
PLL) and Keyer's 10BASE-T transmitter on it, recorded by the AD3 on TX+.

    .venv/bin/python tools/bench_eth60.py run --serial PORT
    .venv/bin/python tools/bench_eth60.py judge DIR        # the saved files again

What it shows, and what it does not. The board must hold build/keyer_60.fs
(tools/evening.py 8.13 loads it and puts keyer.fs back). Then:
  1. the bridge answers at 60 MHz (MCID: 3 tiles), which it does only if
     its 521-clock bit is close to 115200 baud;
  2. fw/eth_10bt_tx.s, built for 60 MHz (its default), sends one frame;
     the AD3 records TX+ (uio0, J4-5, DIO 5) at 100 MS/s. The frame is
     decoded from that recording: preamble and SFD, destination, source,
     EtherType 0x88B5, the payload staged, and the FCS; TShark reads the
     same bytes from a pcap with its FCS check on;
  3. the bit time measured over the frame, which is the core clock: a
     half-bit is 3 clocks.
It does not show that a network card accepts the frame: nothing here is
between the pins and a twisted pair (no transformer, no socket), and TX-
(uio1, J4-6) has no AD3 line, so only one side of the pair is recorded.
The AD3's own clock tolerance is not in FACTS, so the rate is a
measurement against the AD3, not against the 100 ppm of FACTS E1
(unverified).

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import datetime
import gzip
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import bench_results as br  # noqa: E402
import peers_eth as pe  # noqa: E402

WF = "/Applications/WaveForms.app/Contents/MacOS/WaveForms"
WORKSPACE = os.path.join(HERE, "wf", "keyer_catalogue_fast.dwf3work")     # 100 MS/s, 32 Ki
CLOCK = 60_000_000
FW = os.path.join(ROOT, "fw", "eth_10bt_tx.s")
DIO_TXP = 5                       # uio0 = TX+, J4-5 (BENCH 8.1 W1)
OUT = os.path.join(ROOT, "bench_results", "eth60")
NAME = "eth60_buf"
BLOCK = [0x0F] + list(b"KEYER AT 60 MHZ")          # cmd: 15 staged bytes, no generated block
DST = [0xFF] * 6
SRC = [0x02, 0x4B, 0x45, 0x59, 0x45, 0x52]
ETYPE = [0x88, 0xB5]
BIT_NS = 100.0
BIT_TOL_NS = 0.1                  # the PLL's ratio is right or far off: 50 MHz itself would give 120 ns
EDGE_TOL_NS = 15.0                # an edge against the fitted grid: 10 ns samples, a 16.7 ns clock
SOI_NS = (250.0, 450.0)           # FACTS E10 (unverified), as the receiver model holds it


class EthError(Exception):
    pass


def payload(block=BLOCK):
    cmd = block[0]
    n, k = cmd & 15, cmd >> 4
    p = [cmd] + list(block[1:1 + n])
    return p + ([i & 0xFF for i in range(96 * k)] if k else [0] * (46 - len(p)))


def expected(block=BLOCK):
    """The frame from the destination to the FCS."""
    return list(pe.with_fcs(bytes(DST + SRC + ETYPE + payload(block))))


def decode(edges):
    """One frame from TX+'s edges [(t_ns, level)], the first entry the level
    at the start (high while the thread is stopped: the pad's pull-up).
    Returns dict(bytes (preamble and SFD included), mids [(bit,
    t_ns)], soi_ns, start_ns). FACTS E2: the second half of a bit cell is the
    bit, so the middle transition of a 1 rises."""
    ev = list(edges[1:])
    if edges and edges[0][1] == 1 and ev and ev[0][1] == 0:
        ev = ev[1:]              # the pad is pulled up until the firmware's first instructions drive it low
    elif not edges or edges[0][1] != 0:
        raise EthError("TX+ never goes low before a frame")
    if not ev or ev[0][1] != 1:
        raise EthError("no rising edge on TX+")
    bits, mids = [1], [(0, ev[0][0])]            # the first bit's middle: the preamble starts with a 1
    tm, last_rise, i = ev[0][0], ev[0][0], 1
    soi = None
    while i < len(ev):
        t, v = ev[i]
        dt = t - tm
        if dt < 25.0:
            raise EthError("two edges %.0f ns apart at %.0f ns" % (dt, t))
        if dt < 75.0:                            # a cell boundary: the same bit again
            if v:
                last_rise = t
            i += 1
            continue
        if dt <= 125.0:                          # the middle of the next cell
            bits.append(v)
            mids.append((len(bits) - 1, t))
            tm = t
            if v:
                last_rise = t
            i += 1
            continue
        if v:                                    # a rise long after the last cell: not this frame
            raise EthError("TX+ rises %.0f ns after the last bit" % dt)
        soi = t - last_rise                      # the start of idle: high, then back to zero
        break
    if soi is None:
        raise EthError("the recording ends inside the frame")
    if len(bits) % 8:
        raise EthError("%d bits: not whole bytes" % len(bits))
    data = [sum(bits[k + j] << j for j in range(8)) for k in range(0, len(bits), 8)]
    return dict(bytes=data, mids=mids, soi_ns=soi, start_ns=ev[0][0] - BIT_NS / 2, more=len(ev) - i - 1)


def fit(mids):
    """(bit time ns, largest deviation of a middle from the fitted grid ns)."""
    n = len(mids)
    mk, mt = sum(k for k, _ in mids) / n, sum(t for _, t in mids) / n
    b = sum((k - mk) * (t - mt) for k, t in mids) / sum((k - mk) ** 2 for k, _ in mids)
    a = mt - b * mk
    return b, max(abs(t - (a + b * k)) for k, t in mids)


def judge(csv, out_dir, block=BLOCK, say=print):
    """Judge one recording; returns the verdict dict (ok, lines)."""
    t = br.read_any(csv)
    if abs(t.rate - 100e6) > 1:
        raise EthError("recorded at %.0f Hz, not 100 MS/s" % t.rate)
    f = decode(t.edges_ns(br.channel(t, DIO_TXP)))
    bad, lines = [], []
    data = f["bytes"]
    want = [0x55] * 7 + [0xD5] + expected(block)
    lines.append("frame: %d bytes after the SFD (destination to FCS), %d bits on TX+" % (len(data) - 8, len(data) * 8))
    if data[:8] != want[:8]:
        bad.append("preamble and SFD read %s" % " ".join("%02X" % b for b in data[:8]))
    if data != want:
        k = next((i for i, (a, b) in enumerate(zip(data, want)) if a != b), min(len(data), len(want)))
        bad.append("byte %d is %s, expected %s (%d bytes, expected %d)" % (
            k, "%02X" % data[k] if k < len(data) else "missing", "%02X" % want[k] if k < len(want) else "none",
            len(data), len(want)))
    else:
        lines.append("bytes as sent: preamble 7 x 55, SFD D5, destination ff:ff:ff:ff:ff:ff, source 02:4b:45:59:45:52, "
                     "EtherType 88B5, payload 0F \"KEYER AT 60 MHZ\" and 30 zeros, FCS %s (CRC-32 recomputed: right)"
                     % " ".join("%02X" % b for b in data[-4:]))
    if not pe.fcs_ok(bytes(data[8:])):
        bad.append("the FCS is not the CRC-32 of the frame")
    bit, dev = fit(f["mids"])
    mhz = 60.0 * BIT_NS / bit
    lines.append("bit time %.4f ns over %d bits (%+.0f ppm against the AD3's clock): the core clock is %.4f MHz; "
                 "the 50 MHz crystal alone would give 120 ns" % (bit, len(f["mids"]), (BIT_NS / bit - 1) * 1e6, mhz))
    lines.append("largest deviation of a bit's middle edge from the fitted grid: %.1f ns (10 ns samples)" % dev)
    lines.append("start of idle: TX+ high for %.0f ns after its last rise" % f["soi_ns"])
    if abs(bit - BIT_NS) > BIT_TOL_NS:
        bad.append("the bit time is %.4f ns, not 100 ns within %.1f" % (bit, BIT_TOL_NS))
    if dev > EDGE_TOL_NS:
        bad.append("an edge is %.1f ns off the grid (limit %.0f)" % (dev, EDGE_TOL_NS))
    if not SOI_NS[0] <= f["soi_ns"] <= SOI_NS[1]:
        bad.append("the start of idle is %.0f ns (FACTS E10, unverified: 250 to 450)" % f["soi_ns"])
    if f["more"]:
        bad.append("%d more edges after the frame in the buffer" % f["more"])
    pcap = os.path.join(out_dir, "eth60.pcap")
    pe.write_pcap(pcap, [(bytes(data[8:]), 0)])
    if pe.tshark_path():
        rows = pe.tshark(pcap)
        r = rows[0] if rows else {}
        lines.append("TShark on eth60.pcap: %d frame, %s bytes, type %s, source %s, FCS %s" % (
            len(rows), r.get("len"), r.get("type"), r.get("src"), r.get("fcs_status")))
        if len(rows) != 1 or not r.get("good") or r.get("type", "").lower() != "0x88b5" or r.get("src") != "02:4b:45:59:45:52":
            bad.append("TShark does not read one good frame of type 0x88b5 from 02:4b:45:59:45:52")
        with open(os.path.join(out_dir, "eth60_tshark.txt"), "w") as fh:
            fh.write(pe.tshark_text(pcap))
    else:
        lines.append("TShark is not installed: the pcap is written, not read")
    for ln in lines:
        say(ln)
    for b in bad:
        say("NOT OK: " + b)
    return dict(ok=not bad, lines=lines, bad=bad, bit_ns=bit, clock_mhz=mhz, dev_ns=dev, soi_ns=f["soi_ns"],
                frame=" ".join("%02X" % b for b in data))


# ---------------------------------------------------------------- the board

def waveforms_running():
    return subprocess.run(["pgrep", "-qf", "WaveForms.app/Contents/MacOS/WaveForms"]).returncode == 0


def close_waveforms():
    if not waveforms_running():
        return
    subprocess.Popen([WF, "-app", "0", "-killapp"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(12):
        if not waveforms_running():
            return
        time.sleep(0.5)
    subprocess.run(["pkill", "-f", "WaveForms.app/Contents/MacOS/WaveForms"])
    time.sleep(3)


def script(d, name, seconds=20):
    """The workspace's buffer (100 MS/s, 32 Ki, 5 us before the trigger), the
    trigger moved from DIO 6 falling to DIO 5 rising (Script help: Logic
    Channels DIO# Trigger.text)."""
    return "\n".join([
        "// written by tools/bench_eth60.py",
        'var st = File("%s/%s.status");' % (d, name),
        'st.writeLine("device " + Device.name + " " + Device.SN + " connected " + Device.isConnected());',
        "try {",
        '  Logic.Channels.DIO6.Trigger.text = "Ignore"; Logic.Channels.DIO%d.Trigger.text = "Rise"; Logic.config();' % DIO_TXP,
        '  st.appendLine("mode " + Logic.Time.Mode.text + ", " + Logic.Time.Samples.value + " samples at " + '
        'Logic.Time.Rate.value + " Hz, trigger " + Logic.Trigger.Trigger.text + ", DIO %d " + Logic.Channels.DIO%d.Trigger.text);'
        % (DIO_TXP, DIO_TXP),
        '  if (Logic.Time.Rate.value != 100e6) throw "the workspace records at " + Logic.Time.Rate.value;',
        "  Logic.single();",
        "  wait(0.3);",
        '  st.appendLine("armed");',
        '  if (!Logic.wait(%d)) throw "no trigger within %d s (state " + Logic.State.text + ")";' % (seconds, seconds),
        '  st.appendLine("captured " + Logic.Time.Samples.real + " samples at " + Logic.Time.Rate.real + " Hz");',
        '  Logic.Export("%s/%s.csv", "", true, true, true);' % (d, name),
        '  st.appendLine("done");',
        '} catch (e) { st.appendLine("error " + e); }', ""])


def _wait_status(path, words, seconds):
    t1 = time.time() + seconds
    text = ""
    while time.time() < t1:
        if os.path.exists(path):
            with open(path) as f:
                text = f.read()
            for ln in text.splitlines():
                if ln.split(" ")[0] in words:
                    return ln.split(" ")[0], text
        time.sleep(0.05)
    return "", text


def run_board(serial, say=print):
    """MCID at 60 MHz, then one frame into the AD3's buffer. Returns
    dict(csv, status, outbox, tiles)."""
    import keyerasm
    import keyerhost as kh
    d = os.path.join(ROOT, "captures", "wf")
    os.makedirs(d, exist_ok=True)
    status, csv, js = (os.path.join(d, NAME + e) for e in (".status", ".csv", ".js"))
    for p in (status, csv):
        if os.path.exists(p):
            os.remove(p)
    with open(js, "w") as f:
        f.write(script(d, NAME))
    with open(FW) as f:
        words, _, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": CLOCK})
    image = keyerasm.to_list(words, size=max(words) + 1)
    t = kh.open_serial(serial, CLOCK)
    try:
        host = kh.KeyerHost(t)

        async def prepare():
            await host.reset()
            n, ver = await host.mcid()
            if n != 3:
                raise EthError("MCID says %d tiles (front end version %d): is build/keyer_60.fs loaded?" % (n, ver))
            await host.coresel(1)
            await host.own([1] * kh.OWN_BYTES)
            h = kh.KeyerHost(t, core=0)
            await h.stop()
            await h.load_program(image)
            await h.fifo_clear(0xF)
            await h.push(0, BLOCK)
            return n, ver, h
        n, ver, h = kh.run_sync(prepare())
        say("the bridge answers with the core at 60 MHz: tiles %d, front end version %d" % (n, ver))
        close_waveforms()
        app = subprocess.Popen([WF, WORKSPACE, "-script", js], stdout=open(os.path.join(d, NAME + ".app.log"), "w"),
                               stderr=subprocess.STDOUT)
        try:
            w, text = _wait_status(status, ("armed", "error"), 90)
            if w != "armed":
                raise EthError("WaveForms did not arm: %s" % (text.strip().splitlines() or ["no status"])[-1])
            kh.run_sync(h.run(1))                 # the block is staged: the frame is the first thing on TX+
            w, text = _wait_status(status, ("done", "error"), 60)
            if w != "done":
                raise EthError("the recording did not finish: %s" % (text.strip().splitlines() or ["no status"])[-1])
            time.sleep(0.1)
            out = kh.run_sync(h.pop(0))
            kh.run_sync(h.stop())
        finally:
            close_waveforms()
            if app.poll() is None:
                app.kill()
    finally:
        t.close()
    return dict(csv=csv, status=text, outbox=list(out), tiles=n)


def run(a, say=print):
    os.makedirs(OUT, exist_ok=True)
    start = datetime.datetime.now().isoformat(timespec="seconds")
    try:
        r = run_board(a.serial, say)
        keep = os.path.join(OUT, NAME + ".csv.gz")
        with open(r["csv"], "rb") as src, gzip.open(keep, "wb") as dst:
            shutil.copyfileobj(src, dst)
        with open(os.path.join(OUT, NAME + ".status"), "w") as f:
            f.write(r["status"])
        say("outbox after the frame: %s (the firmware reports the block's first byte, 0F)"
            % (" ".join("%02X" % b for b in r["outbox"]) or "(none)"))
        v = judge(keep, OUT, say=say)
        if r["outbox"] != [BLOCK[0]]:
            v["ok"] = False
            v["bad"].append("outbox %s, expected 0F" % r["outbox"])
            say("NOT OK: " + v["bad"][-1])
    except (EthError, br.ResultsError, OSError, ValueError, RuntimeError) as e:
        v = dict(ok=False, lines=[], bad=[str(e)])
        say("NOT OK: %s" % e)
    v.update(start=start, end=datetime.datetime.now().isoformat(timespec="seconds"), build=a.build)
    with open(os.path.join(OUT, "verdict.json"), "w") as f:
        json.dump(v, f, indent=1)
        f.write("\n")
    say("eth60 %s" % ("OK" if v["ok"] else "NOT OK"))
    return 0 if v["ok"] else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--serial", required=True)
    r.add_argument("--build", default="")
    j = sub.add_parser("judge")
    j.add_argument("dir", nargs="?", default=OUT)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        return run(a)
    try:
        v = judge(os.path.join(a.dir, NAME + ".csv.gz"), a.dir)
    except (EthError, br.ResultsError, OSError) as e:
        print("NOT OK: %s" % e)
        return 1
    print("eth60 %s" % ("OK" if v["ok"] else "NOT OK"))
    return 0 if v["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
