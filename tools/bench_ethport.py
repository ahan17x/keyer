"""docs/BENCH.md 8.16: Keyer's 10BASE-T transmitter into a real Ethernet
port, the dock's (F-029). The 60 MHz board build, `fw/eth_10bt_tx.s`
unchanged, TX+ and TX- each through one 100 ohm resistor onto pins 3 and 6
of a cut Ethernet cable (docs/FACTS_PROTOCOLS.md BE.1 to BE.19).

    .venv/bin/python tools/bench_ethport.py run --serial PORT
    .venv/bin/python tools/bench_ethport.py judge DIR      # the saved files again
    .venv/bin/python tools/bench_ethport.py spacing --serial PORT      # BENCH 8.17, no cable
    .venv/bin/python tools/bench_ethport.py judge-spacing DIR

The run, in the order that keeps the pins and the port safe:
  1. the plug is OUT of the dock. The firmware starts with nothing staged:
     both pins driven low, a link pulse every 16 ms. The AD3 records one
     pulse on both lines (100 MS/s): TX+ high 4 clocks, TX- low throughout;
  2. you push the plug into the dock; the Mac's interface is read until it
     reports a link (`ifconfig`: status active, and the media it chose);
  3. you start tcpdump in a second window (it asks for your password);
  4. FRAMES frames go out a second apart, each with its own text. The AD3
     records the first on both lines, triggered by TX-'s first rise (TX-
     is high only inside a frame); it is decoded as 8.13 decodes TX+, and
     TX- must be TX+'s complement. The interface's packet counters are
     read before and after;
  5. tcpdump's file is read: every frame it holds against the bytes staged;
  6. you pull the plug out; only then is the thread stopped.
The plug is never in the dock while the pins are not driven (BE.10, BE.17:
a port looking for a partner sends its own pulses onto the pair, and a pin
that is not driven would follow them).

What the Mac's file can and cannot show. The dock's controller checks the
FCS and hands over a frame only if it is right, without the FCS itself: a
frame in tcpdump's file passed the port's check, and the file does not
hold the four bytes. They are in the AD3's recording of the first frame.

`spacing` (BENCH 8.17) needs no cable and no port: the plug is out. The
thread runs with nothing staged, and the AD3's buffer, triggered by one
link pulse, is moved later by whole intervals to find the pulse 1, 10 and
100 intervals on; then by 300 us at a time from the trigger's pulse to the
next, to show that nothing else is on either line between two pulses.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import datetime
import gzip
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import bench_eth60 as be  # noqa: E402
import bench_results as br  # noqa: E402
import peers_eth as pe  # noqa: E402

PORT_IF = "en10"                  # the dock's Ethernet port on this Mac (BE.16)
DIO_TXP, DIO_TXN = 10, 9          # the AD3 leads on the pin side of the two resistors (BENCH 8.16)
OUT = os.path.join(ROOT, "bench_results", "eth_port")
PCAP_IN = os.path.expanduser("~/keyer/eth_port.pcap")      # where the tcpdump command writes
FRAMES = 5
LINK_WAIT_S = 45
PULSE_NS = (50.0, 85.0)           # 4 clocks at 60 MHz, 66.7 ns, with 10 ns samples on each edge
CLK_NS = 1e9 / be.CLOCK
TCPDUMP = "sudo tcpdump -i %s -c %d -e -xx -w ~/keyer/eth_port.pcap --print ether src 02:4b:45:59:45:52" % (PORT_IF, FRAMES)

# the pulses' spacing (BENCH 8.17)
SPACING_OUT = os.path.join(ROOT, "bench_results", "eth_spacing")
PERIOD_CYCLES = 960012            # link pulse to link pulse on the model at 60 MHz: 16 ms and 12 clocks (fw/eth_10bt_tx.s)
PERIOD_NS = PERIOD_CYCLES * CLK_NS
SPACING_AT = (1, 10, 100)         # the pulses looked for: this many intervals after the trigger's
CLOCKS_PPM = 100.0                # allowed between the board's clock and the AD3's: this run's own allowance for two crystals
EDGE_NS = 20.0                    # 10 ns samples, on the trigger's rise and on the pulse's
LINK_MS = (8.0, 24.0)             # BE.7: 16 ms, give or take 8
BUFFER_S = 32768 / 100e6          # the workspace's buffer, 327.68 us; a position is the time of its middle
SWEEP_STEP_S = 300e-6             # buffers 300 us apart overlap by 27 us
SWEEP_N = 54                      # positions 0 to 15.9 ms: from the trigger's pulse past the next one


class PortError(Exception):
    pass


def block(i):
    """The block staged for frame i (1-based): cmd 0x0F and 15 bytes of text."""
    text = b"KEYER TO PORT %d" % i
    assert len(text) == 15
    return [0x0F] + list(text)


# ---------------------------------------------------------------- the recordings

def judge_pulse(csv, txp=DIO_TXP, txn=DIO_TXN):
    """One link pulse in a buffer triggered by TX+'s rise: (ok, lines, bad)."""
    t = br.read_any(csv)
    if abs(t.rate - 100e6) > 1:
        raise PortError("recorded at %.0f Hz, not 100 MS/s" % t.rate)
    p = t.edges_ns(br.channel(t, txp))
    lines, bad = [], []
    if p[0][1] != 0:
        bad.append("TX+ is high at the start of the buffer: the pin is not driven low (is the firmware running?)")
    rises = [(a, b) for (a, va), (b, vb) in zip(p[1:], p[2:]) if va == 1 and vb == 0]
    if len(p) != 3 or len(rises) != 1:
        bad.append("TX+ has %d changes in the buffer, not one pulse" % (len(p) - 1))
    else:
        w = rises[0][1] - rises[0][0]
        lines.append("link pulse on TX+: high for %.0f ns (4 clocks at 60 MHz are 66.7 ns; 10 ns samples), "
                     "nothing else on TX+ in the %.2f ms buffer" % (w, t.n / t.rate * 1e3))
        if not PULSE_NS[0] <= w <= PULSE_NS[1]:
            bad.append("the pulse is %.0f ns wide, not %.0f to %.0f" % (w, PULSE_NS[0], PULSE_NS[1]))
    if txn is not None:
        n = t.edges_ns(br.channel(t, txn))
        if n[0][1] != 0 or len(n) != 1:
            bad.append("TX- is not low throughout the pulse's buffer (%d changes, starts %d)" % (len(n) - 1, n[0][1]))
        else:
            lines.append("TX- low throughout: the pulse is positive, TX+ above TX-")
    return not bad, lines, bad


def complement(t, txp, txn, start_ns, end_ns, slack_ns=20.0):
    """Inside the frame TX- must be the complement of TX+: the total time,
    in ns, for which the two lines are equal, not counting `slack_ns`
    around each change of either line (two leads, 10 ns samples)."""
    ev = sorted([(a, "p", v) for a, v in t.edges_ns(br.channel(t, txp))] +
                [(a, "n", v) for a, v in t.edges_ns(br.channel(t, txn))])
    lv = {"p": None, "n": None}
    equal, last, since = 0.0, None, None
    for a, k, v in ev:
        if last is not None and lv["p"] is not None and lv["p"] == lv["n"]:
            lo, hi = max(last + slack_ns, start_ns), min(a - slack_ns, end_ns)
            if hi > lo:
                equal += hi - lo
        lv[k] = v
        last = a
    return equal


def judge_frame(csv, out_dir, blk, txp=DIO_TXP, txn=DIO_TXN, say=print):
    """The first frame on both lines. TX+ is judged by bench_eth60.judge
    (bytes, FCS, bit time, start of idle, TShark); TX- by `complement`."""
    old = be.DIO_TXP
    be.DIO_TXP = txp
    try:
        v = be.judge(csv, out_dir, block=blk, say=lambda s: None)
    finally:
        be.DIO_TXP = old
    lines = [ln.replace('payload 0F "KEYER AT 60 MHZ"', 'payload 0F "%s"' % bytes(blk[1:]).decode()) for ln in v["lines"]]
    bad = list(v["bad"])
    if txn is not None:
        t = br.read_any(csv)
        f = be.decode(t.edges_ns(br.channel(t, txp)))
        start = f["start_ns"] + 60.0
        end = f["mids"][-1][1]
        eq = complement(t, txp, txn, start, end)
        lines.append("TX- against TX+ inside the frame (%.1f us): equal for %.0f ns beyond 20 ns of an edge"
                     % ((end - start) / 1e3, eq))
        if eq > 0:
            bad.append("TX- is not the complement of TX+ for %.0f ns of the frame" % eq)
    for ln in lines:
        say(ln)
    for b in bad:
        say("NOT OK: " + b)
    v.update(ok=not bad, lines=lines, bad=bad)
    return v


# ---------------------------------------------------------------- the Mac's side

def link_state(ifname=PORT_IF):
    """(present, active, media line) from ifconfig."""
    r = subprocess.run(["ifconfig", ifname], capture_output=True, text=True)
    if r.returncode != 0:
        return False, False, ""
    media = re.search(r"media: (.*)", r.stdout)
    status = re.search(r"status: (\S+)", r.stdout)
    return True, bool(status and status.group(1) == "active"), media.group(1).strip() if media else ""


def counters(ifname=PORT_IF):
    """(packets in, input errors, packets out, collisions) from netstat."""
    r = subprocess.run(["netstat", "-n", "-b", "-I", ifname], capture_output=True, text=True)
    for ln in r.stdout.splitlines()[1:]:
        f = ln.split()
        if len(f) >= 11 and f[2].startswith("<Link"):
            return int(f[4]), int(f[5]), int(f[7]), int(f[10])
    raise PortError("no counters for %s in netstat's output" % ifname)


def read_pcap(path):
    """The frames of a classic pcap file: [bytes]. A pcapng file is first
    converted by TShark."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] not in (b"\xd4\xc3\xb2\xa1", b"\xa1\xb2\xc3\xd4", b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d"):
        ts = pe.tshark_path()
        if not ts:
            raise PortError("%s is not a classic pcap file and TShark is not installed" % os.path.basename(path))
        conv = path + ".classic"
        r = subprocess.run([ts, "-r", path, "-F", "pcap", "-w", conv], capture_output=True, text=True)
        if r.returncode != 0:
            raise PortError("TShark could not convert the capture: %s" % r.stderr.strip()[:200])
        with open(conv, "rb") as f:
            data = f.read()
        os.remove(conv)
    e = "<" if data[:4] in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1") else ">"
    if struct.unpack(e + "I", data[20:24])[0] & 0xFFFF != 1:        # the upper bits can say an FCS is present
        raise PortError("the capture's link type is not Ethernet")
    out, i = [], 24
    while i + 16 <= len(data):
        _, _, incl, orig = struct.unpack(e + "IIII", data[i:i + 16])
        out.append(data[i + 16:i + 16 + incl])
        i += 16 + incl
    return out


def judge_pcap(path, n=FRAMES):
    """tcpdump's file against the frames staged: (frames right, lines, bad).
    A frame is right if its 60 bytes are the frame staged without its FCS
    (the port strips it), or the 64 with it."""
    frames = read_pcap(path)
    want = {i: bytes(be.expected(block(i))) for i in range(1, n + 1)}
    lines, bad, seen = [], [], []
    for k, fr in enumerate(frames, 1):
        hit = [i for i, w in want.items() if fr == w[:-4] or fr == w]
        if not hit:
            bad.append("frame %d of the capture (%d bytes) is none of the %d staged: %s ..." % (
                k, len(fr), n, fr[:24].hex(" ")))
            continue
        seen.append(hit[0])
        with_fcs = fr == want[hit[0]]
        lines.append("tcpdump frame %d: %d bytes, destination ff:ff:ff:ff:ff:ff, source 02:4b:45:59:45:52, EtherType 88b5, "
                     "payload 0F \"%s\" and 30 zeros: every byte as staged%s" % (
                         k, len(fr), bytes(block(hit[0])[1:]).decode(),
                         " (FCS included and right)" if with_fcs else " (the port delivers no FCS)"))
    if len(set(seen)) != len(seen):
        bad.append("a frame is in the capture twice: %s" % seen)
    return len(set(seen)), lines, bad


# ---------------------------------------------------------------- the board

def script(d, name, trig_dio, seconds=25):
    """bench_eth60's buffer (100 MS/s, 32 Ki), triggered by `trig_dio` rising."""
    js = be.script(d, name, seconds)
    a = 'Logic.Channels.DIO%d.Trigger.text = "Rise"' % be.DIO_TXP
    assert a in js
    others = "".join(' Logic.Channels.DIO%d.Trigger.text = "Ignore";' % k for k in (5, 9, 10) if k != trig_dio)
    js = js.replace(a, others.strip() + ' Logic.Channels.DIO%d.Trigger.text = "Rise"' % trig_dio)
    return js.replace("DIO %d \" + Logic.Channels.DIO%d.Trigger.text" % (be.DIO_TXP, be.DIO_TXP),
                      "DIO %d \" + Logic.Channels.DIO%d.Trigger.text" % (trig_dio, trig_dio))


def record(d, name, trig_dio, act, say, seconds=25):
    """Arm the AD3 on `trig_dio` rising, call act(), wait for the buffer.
    Returns the csv path."""
    status, csv, js = (os.path.join(d, name + e) for e in (".status", ".csv", ".js"))
    for p in (status, csv):
        if os.path.exists(p):
            os.remove(p)
    with open(js, "w") as f:
        f.write(script(d, name, trig_dio, seconds))
    be.close_waveforms()
    app = subprocess.Popen([be.WF, be.WORKSPACE, "-script", js], stdout=open(os.path.join(d, name + ".app.log"), "w"),
                           stderr=subprocess.STDOUT)
    try:
        w, text = be._wait_status(status, ("armed", "error"), 90)
        if w != "armed":
            raise PortError("WaveForms did not arm: %s" % (text.strip().splitlines() or ["no status"])[-1])
        act()
        w, text = be._wait_status(status, ("done", "error"), seconds + 30)
        if w != "done":
            raise PortError("the AD3 did not trigger on DIO %d: %s" % (trig_dio, (text.strip().splitlines() or ["no status"])[-1]))
    finally:
        be.close_waveforms()
        if app.poll() is None:
            app.kill()
    return csv


def keep(csv, name, out=None):
    dst = os.path.join(out or OUT, name + ".csv.gz")
    with open(csv, "rb") as src, gzip.open(dst, "wb") as out:
        shutil.copyfileobj(src, out)
    return dst


def run(a, say=print, ask=input):
    import keyerasm
    import keyerhost as kh
    os.makedirs(OUT, exist_ok=True)
    d = os.path.join(ROOT, "captures", "wf")
    os.makedirs(d, exist_ok=True)
    txp, txn = a.txp, (None if a.txn < 0 else a.txn)
    v = dict(start=datetime.datetime.now().isoformat(timespec="seconds"), build=a.build, lines=[], bad=[],
             link=False, media="", frames_right=0, frames_sent=0, pulse_only=bool(a.pulse_only))

    def note(s):
        v["lines"].append(s)
        say(s)

    def fail(s):
        v["bad"].append(s)
        say("NOT OK: " + s)

    present, active, media = link_state()
    if not present:
        raise PortError("the Mac has no %s: is the dock connected?" % PORT_IF)
    if active:
        raise PortError("%s already reports a link (%s): the plug must be OUT of the dock before the run" % (PORT_IF, media))
    note("%s before the run: %s, no link" % (PORT_IF, media))
    with open(be.FW) as f:
        words, _, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": be.CLOCK})
    image = keyerasm.to_list(words, size=max(words) + 1)
    t = kh.open_serial(a.serial, be.CLOCK)
    plugged = False
    try:
        host = kh.KeyerHost(t)

        async def prepare():
            await host.reset()
            n, ver = await host.mcid()
            if n != 3:
                raise PortError("MCID says %d tiles: is build/keyer_60.fs loaded?" % n)
            await host.coresel(1)
            await host.own([1] * kh.OWN_BYTES)
            h = kh.KeyerHost(t, core=0)
            await h.stop()
            await h.load_program(image)
            await h.fifo_clear(0xF)
            return h
        h = kh.run_sync(prepare())
        note("the bridge answers with the core at 60 MHz: tiles 3; fw/eth_10bt_tx.s loaded (%d words), nothing staged" % len(words))
        # 1. one link pulse, the plug out
        csv = record(d, "ethport_pulse", txp, lambda: kh.run_sync(h.run(1)), say)
        ok, lines, bad = judge_pulse(keep(csv, "ethport_pulse"), txp, txn)
        for ln in lines:
            note(ln)
        for b in bad:
            fail(b)
        if not ok:
            raise PortError("the link pulse is not as expected: the plug stays out")
        if a.pulse_only:
            kh.run_sync(h.stop())
            return finish(v, say)
        # 2. the plug in, the link
        ask("\n>>> Push the cable's plug into the dock's Ethernet port now, then press Enter ")
        plugged = True
        t1 = time.time() + LINK_WAIT_S
        t0 = time.time()
        while time.time() < t1:
            _, active, media = link_state()
            if active:
                break
            time.sleep(0.5)
        v["link"], v["media"] = active, media
        if not active:
            fail("%s reports no link %d s after the plug went in (media: %s)" % (PORT_IF, LINK_WAIT_S, media))
        else:
            note("%s reports a link %.0f s after Enter: media %s, status active" % (PORT_IF, time.time() - t0, media))
            # 3. tcpdump, started by hand
            if os.path.exists(PCAP_IN):
                os.rename(PCAP_IN, PCAP_IN + ".before")
            say("\n>>> In the second window run this, and type your password when it asks:\n\n    %s\n" % TCPDUMP)
            ask(">>> When it says \"listening on %s\", press Enter here " % PORT_IF)
            c0 = counters()
            # 4. the frames; the AD3 on the first
            def first():
                kh.run_sync(h.push(0, block(1)))
            csv = record(d, "ethport_frame", txn if txn is not None else txp, first, say)
            v["frames_sent"] = 1
            time.sleep(0.3)
            out = list(kh.run_sync(h.pop(0)))
            for i in range(2, FRAMES + 1):
                time.sleep(1.0)
                kh.run_sync(h.push(0, block(i)))
                time.sleep(0.2)
                out += list(kh.run_sync(h.pop(0)))
                v["frames_sent"] = i
            note("%d frames sent, frame 1 while the AD3 records and the others a second apart after its recording is saved; outbox %s (0F for each block sent)" % (
                FRAMES, " ".join("%02X" % b for b in out) or "(none)"))
            if out != [0x0F] * FRAMES:
                fail("the outbox is not %d times 0F" % FRAMES)
            fv = judge_frame(keep(csv, "ethport_frame"), OUT, block(1), txp, txn, say=lambda s: None)
            for ln in fv["lines"]:
                note("AD3, frame 1: " + ln)
            for b in fv["bad"]:
                fail("AD3, frame 1: " + b)
            time.sleep(1.0)
            c1 = counters()
            _, active2, media2 = link_state()
            note("%s counters over the frames: %d packets in, %d input errors, %d packets out, %d collisions; link still %s (%s)" % (
                PORT_IF, c1[0] - c0[0], c1[1] - c0[1], c1[2] - c0[2], c1[3] - c0[3], "up" if active2 else "DOWN", media2))
            v["counters"] = dict(packets_in=c1[0] - c0[0], input_errors=c1[1] - c0[1], packets_out=c1[2] - c0[2],
                                 collisions=c1[3] - c0[3])
            # 5. tcpdump's file
            ask(">>> tcpdump prints the frames and stops by itself after %d (Ctrl-C it if it has not). Then press Enter here " % FRAMES)
            if not os.path.exists(PCAP_IN) or os.path.getsize(PCAP_IN) <= 24:
                fail("tcpdump's file %s holds no frame" % "~/keyer/eth_port.pcap")
            else:
                shutil.copyfile(PCAP_IN, os.path.join(OUT, "eth_port.pcap"))
                n, lines, bad = judge_pcap(os.path.join(OUT, "eth_port.pcap"))
                v["frames_right"] = n
                for ln in lines:
                    note(ln)
                for b in bad:
                    fail(b)
                note("tcpdump on %s: %d of the %d frames sent, each byte for byte as staged" % (PORT_IF, n, FRAMES))
                if n == 0:
                    fail("no frame of Keyer's in tcpdump's file")
                if pe.tshark_path():
                    with open(os.path.join(OUT, "eth_port_tshark.txt"), "w") as fh:
                        fh.write(pe.tshark_text(os.path.join(OUT, "eth_port.pcap")))
    except (PortError, be.EthError, br.ResultsError, OSError, ValueError, RuntimeError) as e:
        fail(str(e))
    finally:
        # 6. the plug out before the pins stop being driven
        try:
            if plugged:
                ask("\n>>> Pull the cable's plug OUT of the dock now, then press Enter ")
                for _ in range(20):
                    _, active, media = link_state()
                    if not active:
                        break
                    time.sleep(0.5)
                note("%s after the plug came out: %s, %s" % (PORT_IF, media, "no link" if not active else "STILL A LINK"))
                if active:
                    fail("%s still reports a link: the plug is still in the dock" % PORT_IF)
            kh.run_sync(kh.KeyerHost(t, core=0).stop())
        finally:
            t.close()
    return finish(v, say)


def finish(v, say):
    v["ok"] = not v["bad"] and (v.get("pulse_only") or (v["link"] and v["frames_right"] >= 1))
    v["end"] = datetime.datetime.now().isoformat(timespec="seconds")
    with open(os.path.join(OUT, "verdict.json"), "w") as f:
        json.dump(v, f, indent=1)
        f.write("\n")
    say("ethport %s" % ("OK" if v["ok"] else "NOT OK"))
    return 0 if v["ok"] else 1


# ---------------------------------------------------------------- the pulses' spacing (BENCH 8.17)

def window(csv, txp=DIO_TXP, txn=DIO_TXN, position_s=None):
    """One buffer as changes in ns after its trigger: dict(t0, t1, p, n,
    when). p and n are [(ns, level)], the first entry the level at t0.
    With `position_s` the buffer must be where the script put it."""
    t = br.read_any(csv)
    if abs(t.rate - 100e6) > 1:
        raise PortError("recorded at %.0f Hz, not 100 MS/s" % t.rate)
    t0 = t.t_first * 1e9
    if position_s is not None and abs(t0 + t.n * 5.0 - position_s * 1e9) > 100.0:
        raise PortError("the buffer starts %.6f ms after its trigger: it is not the one asked for at %.6f ms" % (
            t0 / 1e6, position_s * 1e3))

    def line(dio):
        return [(round(t0 + a, 1), v) for a, v in t.edges_ns(br.channel(t, dio))]
    when = [c.split(":", 1)[1].strip() for c in t.comments if c.startswith("#Date Time:")]
    return dict(t0=round(t0, 1), t1=round(t0 + t.n * 1e9 / t.rate, 1), p=line(txp),
                n=line(txn) if txn is not None else None, when=when[0] if when else "")


def pulses(e):
    """[(rise ns, width ns)] of the high pulses that begin and end inside a line's changes."""
    return [(a, b - a) for (a, va), (b, vb) in zip(e, e[1:]) if va == 1 and vb == 0]


def _ms(ns):
    return "%.6f" % (ns / 1e6)


def judge_spacing(wins):
    """{intervals after the trigger: window} -> (ok, lines, bad, ns per
    interval). Each buffer must hold one link pulse on TX+, at the model's
    count of clocks to within CLOCKS_PPM and two samples, TX- low."""
    lines, bad, per = [], [], None
    for k in sorted(wins):
        w = wins[k]
        ps = pulses(w["p"])
        if w["p"][0][1] != 0 or len(ps) != 1 or len(w["p"]) != 3:
            bad.append("%d interval%s after the trigger: TX+ has %d changes in the buffer (%s to %s ms), not one pulse" % (
                k, "" if k == 1 else "s", len(w["p"]) - 1, _ms(w["t0"]), _ms(w["t1"])))
            continue
        rise, width = ps[0]
        if not PULSE_NS[0] <= width <= PULSE_NS[1]:
            bad.append("the pulse %d interval%s on is %.0f ns wide, not %.0f to %.0f" % (
                k, "" if k == 1 else "s", width, PULSE_NS[0], PULSE_NS[1]))
        if w["n"] is not None and (w["n"][0][1] != 0 or len(w["n"]) != 1):
            bad.append("TX- is not low throughout the buffer %d interval%s on" % (k, "" if k == 1 else "s"))
        want = k * PERIOD_NS
        d = rise - want
        lines.append("the pulse %d interval%s after the trigger's rises %s ms after it by the AD3's clock, %.0f ns wide; "
                     "%d x %s clocks at 60 MHz are %s ms: %+.0f ns (%+.2f ppm)" % (
                         k, "" if k == 1 else "s", _ms(rise), width, k, format(PERIOD_CYCLES, ","), _ms(want), d, d / want * 1e6))
        if abs(d) > want * CLOCKS_PPM / 1e6 + EDGE_NS:
            bad.append("the pulse %d interval%s on is %+.0f ns from the model's count: more than %.0f ppm and two samples" % (
                k, "" if k == 1 else "s", d, CLOCKS_PPM))
        one = rise / k
        if not LINK_MS[0] * 1e6 <= one <= LINK_MS[1] * 1e6:
            bad.append("%s ms from pulse to pulse is outside %.0f to %.0f ms (BE.7)" % (_ms(one), LINK_MS[0], LINK_MS[1]))
        per = (k, one)
    if per and not bad:
        lines.append("link pulse to link pulse: %.7f ms by the AD3's clock, over %d interval%s (a transmitter's is 16 ms, "
                     "give or take 8: BE.7)" % (per[1] / 1e6, per[0], "" if per[0] == 1 else "s"))
    return not bad, lines, bad, per[1] if per else None


def judge_quiet(wins):
    """The sweep's buffers, each triggered by a link pulse and moved later:
    together they must cover the time from the trigger's pulse to the next
    without a hole, and hold those two pulses and no other change on TX+,
    none at all on TX-. -> (ok, lines, bad)"""
    ws = sorted(wins, key=lambda w: w["t0"])
    lines, bad, found = [], [], []
    if not ws:
        return False, [], ["no buffer"]
    if ws[0]["t0"] > -EDGE_NS:
        bad.append("the first buffer starts %s ms after the trigger: the trigger's own pulse is not in it" % _ms(ws[0]["t0"]))
    for a, b in zip(ws, ws[1:]):
        if b["t0"] > a["t1"]:
            bad.append("no buffer covers %s to %s ms after the trigger" % (_ms(a["t1"]), _ms(b["t0"])))
    for w in ws:
        ps = pulses(w["p"])
        if w["p"][0][1] != 0:
            bad.append("TX+ is high at the start of the buffer at %s ms" % _ms(w["t0"]))
        elif len(w["p"]) - 1 != 2 * len(ps):
            bad.append("TX+ ends high in the buffer %s to %s ms" % (_ms(w["t0"]), _ms(w["t1"])))
        found += ps
        if w["n"] is not None and (w["n"][0][1] != 0 or len(w["n"]) != 1):
            bad.append("TX- is not low throughout the buffer %s to %s ms (%d changes)" % (
                _ms(w["t0"]), _ms(w["t1"]), len(w["n"]) - 1))
    whens = [w["when"] for w in ws if w.get("when")]
    if len(set(whens)) != len(whens):
        bad.append("two buffers carry one time stamp: a buffer was saved twice")
    uniq = []
    for r, wd in sorted(found):
        if uniq and r - uniq[-1][0] <= 1000.0:        # one pulse, seen by two buffers that overlap
            continue
        uniq.append((r, wd))
    wide = [(r, wd) for r, wd in uniq if not PULSE_NS[0] <= wd <= PULSE_NS[1]]
    if wide:
        bad.append("TX+ is high for %.0f ns at %s ms: not a link pulse" % (wide[0][1], _ms(wide[0][0])))
    if len(uniq) != 2 or abs(uniq[0][0]) > EDGE_NS:
        bad.append("TX+ has pulses at %s ms after the trigger: not the trigger's own and the next one only" % (
            ", ".join(_ms(r) for r, _ in uniq) or "(none)"))
    elif ws[-1]["t1"] < uniq[1][0] + 1000.0:
        bad.append("the last buffer ends at %s ms, before the next pulse is over" % _ms(ws[-1]["t1"]))
    elif not LINK_MS[0] * 1e6 <= uniq[1][0] <= LINK_MS[1] * 1e6:
        bad.append("the next pulse comes %s ms after the trigger's: outside %.0f to %.0f ms (BE.7)" % (
            _ms(uniq[1][0]), LINK_MS[0], LINK_MS[1]))
    if not bad:
        lines.append("between two pulses: %d buffers at 100 MS/s, each triggered by a link pulse and moved %.0f us later than "
                     "the one before, cover %s to %s ms after it without a hole. TX+ has the trigger's pulse, the next one "
                     "%s ms later and no other change; TX- is low in every buffer (the buffers are of %d different "
                     "intervals, not of one)" % (len(ws), SWEEP_STEP_S * 1e6, _ms(ws[0]["t0"]), _ms(ws[-1]["t1"]),
                                                  _ms(uniq[1][0]), len(ws)))
    return not bad, lines, bad


def script_many(d, name, trig_dio, positions, seconds=10):
    """One WaveForms session: the workspace's buffer (100 MS/s, 32 Ki),
    triggered by `trig_dio` rising, once at each position (the time of the
    buffer's middle after the trigger, s). Buffer i goes to name_i.csv."""
    others = "".join(' Logic.Channels.DIO%d.Trigger.text = "Ignore";' % k for k in (5, 6, 9, 10) if k != trig_dio)
    return "\n".join([
        "// written by tools/bench_ethport.py",
        'var st = File("%s/%s.status");' % (d, name),
        'st.writeLine("device " + Device.name + " " + Device.SN + " connected " + Device.isConnected());',
        "try {",
        " %s Logic.Channels.DIO%d.Trigger.text = \"Rise\";" % (others, trig_dio),
        "  var pos = [%s];" % ", ".join(repr(float(x)) for x in positions),
        "  for (var i = 0; i < pos.length; i++) {",
        "    Logic.Time.Position.value = pos[i]; Logic.config();",
        '    if (Logic.Time.Rate.value != 100e6) throw "the workspace records at " + Logic.Time.Rate.value;',
        "    Logic.single();",
        "    wait(0.3);",
        '    if (!Logic.wait(%d + Math.ceil(pos[i]))) throw "no trigger within %d s at position " + pos[i] + '
        '" (state " + Logic.State.text + ")";' % (seconds, seconds),
        '    Logic.Export("%s/%s_" + i + ".csv", "", true, true, true);' % (d, name),
        '    st.appendLine("captured " + i + " at " + Logic.Time.Position.value + " s, " + Logic.Time.Samples.real + '
        '" samples at " + Logic.Time.Rate.real + " Hz, trigger " + Logic.Trigger.Trigger.text + ", DIO %d " + '
        "Logic.Channels.DIO%d.Trigger.text);" % (trig_dio, trig_dio),
        "  }",
        '  st.appendLine("done");',
        '} catch (e) { st.appendLine("error " + e); }', ""])


def record_many(d, name, trig_dio, positions, seconds=10):
    """Run script_many while the thread sends its pulses. Returns the csv paths."""
    status, js = (os.path.join(d, name + e) for e in (".status", ".js"))
    csvs = [os.path.join(d, "%s_%d.csv" % (name, i)) for i in range(len(positions))]
    for p in [status] + csvs:
        if os.path.exists(p):
            os.remove(p)
    with open(js, "w") as f:
        f.write(script_many(d, name, trig_dio, positions, seconds))
    be.close_waveforms()
    app = subprocess.Popen([be.WF, be.WORKSPACE, "-script", js], stdout=open(os.path.join(d, name + ".app.log"), "w"),
                           stderr=subprocess.STDOUT)
    try:
        w, text = be._wait_status(status, ("done", "error"), 90 + sum(positions) + len(positions) * (seconds + 2))
        if w != "done":
            raise PortError("the AD3 did not record every buffer: %s" % (text.strip().splitlines() or ["no status"])[-1])
    finally:
        be.close_waveforms()
        if app.poll() is None:
            app.kill()
    return csvs


def run_spacing(a, say=print):
    import keyerasm
    import keyerhost as kh
    os.makedirs(SPACING_OUT, exist_ok=True)
    d = os.path.join(ROOT, "captures", "wf")
    os.makedirs(d, exist_ok=True)
    txp, txn = a.txp, (None if a.txn < 0 else a.txn)
    v = dict(start=datetime.datetime.now().isoformat(timespec="seconds"), build=a.build, lines=[], bad=[],
             period_ms=None, spacing={}, sweep=[])

    def note(s):
        v["lines"].append(s)
        say(s)

    def fail(s):
        v["bad"].append(s)
        say("NOT OK: " + s)

    present, active, media = link_state()
    if active:
        raise PortError("%s reports a link (%s): the plug must be OUT of the dock for this run" % (PORT_IF, media))
    note("%s before the run: %s" % (PORT_IF, (media + ", no link: the plug is out") if present else "not there (no dock): no plug"))
    with open(be.FW) as f:
        words, _, _ = keyerasm.assemble(f.read(), symbols={"CLK_HZ": be.CLOCK})
    image = keyerasm.to_list(words, size=max(words) + 1)
    t = kh.open_serial(a.serial, be.CLOCK)
    try:
        host = kh.KeyerHost(t)

        async def prepare():
            await host.reset()
            n, ver = await host.mcid()
            if n != 3:
                raise PortError("MCID says %d tiles: is build/keyer_60.fs loaded?" % n)
            await host.coresel(1)
            await host.own([1] * kh.OWN_BYTES)
            h = kh.KeyerHost(t, core=0)
            await h.stop()
            await h.load_program(image)
            await h.fifo_clear(0xF)
            await h.run(1)
            return h
        h = kh.run_sync(prepare())
        note("the bridge answers with the core at 60 MHz: tiles 3; fw/eth_10bt_tx.s loaded (%d words) and running, nothing staged" % len(words))
        try:
            # 1. the pulses 1, 10 and 100 intervals after the trigger's
            pos = [round(k * 0.016, 6) for k in SPACING_AT]
            csvs = record_many(d, "ethspacing", txp, pos)
            wins = {}
            for k, p, csv in zip(SPACING_AT, pos, csvs):
                wins[k] = window(keep(csv, "ethport_spacing_%d" % k, SPACING_OUT), txp, txn, position_s=p)
            v["spacing"] = {str(k): w for k, w in wins.items()}
            ok, lines, bad, per = judge_spacing(wins)
            for ln in lines:
                note(ln)
            for b in bad:
                fail(b)
            v["period_ms"] = per / 1e6 if per else None
            # 2. the sweep: nothing else between two pulses
            if ok and not a.no_sweep:
                pos = [round(i * SWEEP_STEP_S, 7) for i in range(SWEEP_N)]
                say("the sweep: %d buffers, %.0f us apart (a few minutes)" % (SWEEP_N, SWEEP_STEP_S * 1e6))
                csvs = record_many(d, "ethquiet", txp, pos)
                sw = [window(csv, txp, txn, position_s=p) for p, csv in zip(pos, csvs)]
                v["sweep"] = sw
                ok, lines, bad = judge_quiet(sw)
                for ln in lines:
                    note(ln)
                for b in bad:
                    fail(b)
        finally:
            kh.run_sync(kh.KeyerHost(t, core=0).stop())
    except (PortError, be.EthError, br.ResultsError, OSError, ValueError, RuntimeError) as e:
        fail(str(e))
    finally:
        t.close()
    v["ok"] = not v["bad"] and v["period_ms"] is not None and (bool(v["sweep"]) or bool(a.no_sweep))
    v["end"] = datetime.datetime.now().isoformat(timespec="seconds")
    with open(os.path.join(SPACING_OUT, "verdict.json"), "w") as f:
        json.dump(v, f, indent=None, separators=(",", ":"))
        f.write("\n")
    say("ethspacing %s" % ("OK" if v["ok"] else "NOT OK"))
    return 0 if v["ok"] else 1


def judge_spacing_dir(d, say=print):
    """The saved files of a spacing run again: the three recordings, and
    the sweep's changes as verdict.json holds them."""
    bad = []
    try:
        wins = {k: window(os.path.join(d, "ethport_spacing_%d.csv.gz" % k), position_s=round(k * 0.016, 6)) for k in SPACING_AT}
        ok, lines, b, _ = judge_spacing(wins)
        bad += b
        for ln in lines:
            say(ln)
        with open(os.path.join(d, "verdict.json")) as f:
            sw = [dict(w, p=[tuple(x) for x in w["p"]], n=None if w["n"] is None else [tuple(x) for x in w["n"]])
                  for w in json.load(f).get("sweep", [])]
        if sw:
            ok, lines, b = judge_quiet(sw)
            bad += b
            for ln in lines:
                say(ln)
        else:
            say("no sweep in verdict.json")
    except (PortError, br.ResultsError, OSError, ValueError, KeyError) as e:
        bad.append(str(e))
    for b in bad:
        say("NOT OK: %s" % b)
    say("ethspacing %s" % ("OK" if not bad else "NOT OK"))
    return 0 if not bad else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--serial", required=True)
    r.add_argument("--build", default="")
    r.add_argument("--txp", type=int, default=DIO_TXP, help="AD3 DIO on TX+")
    r.add_argument("--txn", type=int, default=DIO_TXN, help="AD3 DIO on TX-; -1: none")
    r.add_argument("--pulse-only", action="store_true", help="step 1 only: the link pulse, no plug, no frames")
    j = sub.add_parser("judge")
    j.add_argument("dir", nargs="?", default=OUT)
    sp = sub.add_parser("spacing")
    sp.add_argument("--serial", required=True)
    sp.add_argument("--build", default="")
    sp.add_argument("--txp", type=int, default=DIO_TXP, help="AD3 DIO on TX+")
    sp.add_argument("--txn", type=int, default=DIO_TXN, help="AD3 DIO on TX-; -1: none")
    sp.add_argument("--no-sweep", action="store_true", help="the three pulses only, not the sweep between two")
    js = sub.add_parser("judge-spacing")
    js.add_argument("dir", nargs="?", default=SPACING_OUT)
    a = ap.parse_args(argv)
    if a.cmd == "spacing":
        try:
            return run_spacing(a)
        except (PortError, be.EthError, OSError) as e:
            print("NOT OK: %s" % e)
            print("ethspacing NOT OK")
            return 1
    if a.cmd == "judge-spacing":
        return judge_spacing_dir(a.dir)
    if a.cmd == "run":
        try:
            return run(a)
        except (PortError, be.EthError, OSError) as e:
            print("NOT OK: %s" % e)
            print("ethport NOT OK")
            return 1
    bad = []
    try:
        ok, lines, b = judge_pulse(os.path.join(a.dir, "ethport_pulse.csv.gz"))
        bad += b
        for ln in lines:
            print(ln)
        fv = judge_frame(os.path.join(a.dir, "ethport_frame.csv.gz"), a.dir, block(1))
        bad += fv["bad"]
        n, lines, b = judge_pcap(os.path.join(a.dir, "eth_port.pcap"))
        bad += b
        for ln in lines:
            print(ln)
        if n == 0:
            bad.append("no frame of Keyer's in the capture")
    except (PortError, be.EthError, br.ResultsError, OSError) as e:
        bad.append(str(e))
    for b in bad:
        print("NOT OK: %s" % b)
    print("ethport %s" % ("OK" if not bad else "NOT OK"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
