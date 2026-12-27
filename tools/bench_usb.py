"""Keyer as a USB low-speed keyboard on the Mac (docs/BENCH.md 8.12, F-019
item 2 a): the real host enumerates it, types what it sends, answers Caps
Lock with SET_REPORT, and ACKs its reports on a wire the AD3 records.

    python3 tools/bench_usb.py --serial PORT --build "BUILD" [--clock 50e6] [--tries 10]
    python3 tools/bench_usb.py --judge bench_results/usb_keyboard        (the committed buffers again)

The bitstream is build/keyer_usb.fs (`USB=1 NCORES=3 bash
fpga/tangprimer25k/build.sh`: the FPGA's weak pull-ups off on J4-9 and
J4-10), wired as BENCH 8.12's U-steps. Tile 0 runs fw/usb_hid_keyboard.s,
unchanged, built with CLK_HZ = 50 MHz (BITP 33 cycles: 1.5152 Mbit/s,
+1.01 %, inside the 1.5 % of FACTS U1). D+ is uio4 (J4-9, AD3 DIO 9), D-
uio5 (J4-10, DIO 10). Thread 0's inbox takes key events [modifiers,
keycode], one boot report each; each SET_REPORT's LED byte comes out of its
outbox.

The run, one command, one terminal log:
1. Chip reset, MCID (3 tiles), the firmware loaded on tile 0 (OWN: every pin
   to tile 0) and started.
2. "Plug the breakout into the hub" (Enter). Then `ioreg -p IOUSB -l -w0`
   every second for up to 20 s until a device with idVendor 4617 (0x1209)
   and idProduct 1 is listed; only that device's block is kept
   (ioreg.txt). Prediction: listed.
3. "TextEdit" (Enter), then 5 s to click into an empty TextEdit window.
   The tool types TEXT1, presses Caps Lock (held HOLD_S), types TEXT2,
   presses Caps Lock again, types TEXT3 and Return; it then asks whether
   the window shows exactly TEXT1 + upper(TEXT2) + TEXT3. After each Caps
   Lock press it waits up to 3 s for an outbox byte. Predictions
   (unverified: that macOS sends SET_REPORT to a boot keyboard is not in
   docs/FACTS.md): bit 1 (Caps Lock, KH.18) set after the first press,
   clear after the second.
4. The capture, up to --tries times: the AD3's buffer (25 MS/s, 32 Ki
   samples, 1.31 ms) triggered by D+ rising (tools/wf/keyer_usb.dwf3work,
   saved once from the GUI). Idle J and keep-alives leave D+ low (FACTS U14,
   M50), so the trigger is the first K of the first packet after arming:
   the Mac's next poll of endpoint 1. A poll is answered with a report only
   if one is waiting, so during each try Keyer holds Left Shift: the inbox
   is kept full of the event [02, 00] (Left Shift, modifier bit 1; nothing
   typed) from before the capture is armed until it is done, then [00, 00]
   releases it. Without the held key the buffer would hold a NAK (the
   arming takes longer than the polling interval, so a key pushed after
   "armed" always misses the first poll). A try passes when sigrok's
   usb_signalling (low speed), usb_packet and usb_request read, for the
   first IN to endpoint 1 in the buffer: the IN token (address, endpoint
   1, CRC5 good), Keyer's DATA0 or DATA1 with the report 02 00 00 00 00 00
   00 00 (CRC16 good), and the Mac's ACK; usb_request's "BULK in: [ ... ] :
   ACK"; no error annotation in that span; Keyer's answer 2 to 7.5 bit
   times after the IN's end of packet (FACTS U8, U9) and the host side's
   ACK starting within 16 bit times of Keyer's end of packet, both measured
   at Keyer's end of the cable. 16 is the earliest a device may give up on
   a response (USB 2.0 7.1.19.1, FACTS U11: "will not time out before 16
   bit times ... measured at the data pins of the device"). The host's own
   7.5 bit times (U10) are "measured at the host's port pins" (7.1.18.1),
   which this bench cannot probe: Keyer sits behind a hub (the dock), whose
   delay and the cable's come on top. Until 2026-12-27 this check held the
   ACK to 7.5 at Keyer's pins; the first run on the board measured 7.92 to
   7.98 through the dock and failed on that alone (FACTORY_LOG FB-064).
   The address is compared with
   ioreg's "USB Address" when ioreg shows one. A try that fails (a NAK, no
   ACK, a partial packet) is reported and another is made.

Everything committed goes to bench_results/usb_keyboard/
(tools/bench_results.py): terminal.log, verdict.json, ioreg.txt,
usb_tryNN.csv.gz (each buffer), usb_tryNN.status, usb_tryNN.sigrok.txt
(usb_packet's packets and fields and usb_request's transfers).

Key codes: the HID Usage Tables 1.5, page 0x07 (usb.org hut1_5.pdf,
fetched 2026-12-23, docs/FACTS_PROTOCOLS.md BU.1): a to z are 0x04 to
0x1D, 1 to 9 0x1E to 0x26, 0 0x27, Return 0x28, Space 0x2C, - 0x2D,
. 0x37, Caps Lock 0x39, Left Shift 0xE1 (modifier bit 1, KH.21's
report descriptor maps E0 to E7 to bits 0 to 7). The table's own note says
these keys are "typically remapped for other languages in the host
system": the Mac's input source decides what appears (a U.S. or ABC layout
is assumed).

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bench_results as br  # noqa: E402
import keyerhost as kh  # noqa: E402
import proto_judge as pj  # noqa: E402

RUN = "usb_keyboard"
CLOCK = 50_000_000
FW = "usb_hid_keyboard.s"
MAX_WORDS = 512
VID, PID = 0x1209, 0x0001          # the firmware's descriptors (FACTS U22, KH.13)
DIO_DP, DIO_DM = 9, 10             # J4-9, J4-10 through breadboard rows 45 and 50 (BENCH 8.12)
BIT_NS = 1e9 / 1.5e6               # FACTS U1
STACK = ["usb_signalling:dp=dp:dm=dm:signalling=low-speed", "usb_packet:signalling=low-speed", "usb_request"]
ERRORS = re.compile(r"ERR|rror|Invalid|UNKNOWN")
WORKSPACE = "keyer_usb.dwf3work"   # in tools/wf/, saved once from the GUI (BENCH 8.12)
# KEYER_USB_WORKSPACE names another saved workspace with the same rate and a rising trigger on a DIO line
# that is wired to D+ as well (2026-12-27: keyer_stick.dwf3work, AD3 DIO 2 moved onto the D+ row)
WORKSPACES = {WORKSPACE: dict(rate=25_000_000, samples=32 * 1024, trig_dio=DIO_DP, edge="rise", pre_us=10.0)}
MIN_RATE = 12_000_000              # 8 samples a bit at least
ACK_BY_BITS = 16.0                 # at the device's pins: it "will not time out before 16 bit times" (FACTS U11)

LSHIFT = 0x02                      # modifier bit 1: Left Shift (E1)
CAPS = 0x39
HOLD = [LSHIFT, 0x00]              # the event kept in the inbox during a capture
RELEASE = [0x00, 0x00]
KEYS = {"\n": 0x28, " ": 0x2C, "-": 0x2D, ".": 0x37, "0": 0x27}
KEYS.update({chr(ord("a") + i): 0x04 + i for i in range(26)})
KEYS.update({str(i): 0x1D + i for i in range(1, 10)})

TEXT1 = "keyer types this "
TEXT2 = "keyer"
TEXT3 = " done"
HOLD_S = 0.5                       # Caps Lock held this long (a short tap may be ignored: unverified)
SETTLE_S = 0.1                     # after the inbox empties, for the last report to be polled
POLL_S = 0.005
LED_WAIT_S = 3.0
IOREG_S = 20
FOCUS_S = 5
TRIES = 10
TRY_SECONDS = 60                   # the buffer script's wait for its trigger


class UsbError(Exception):
    pass


# ---------------------------------------------------------------- key events

def events(text):
    """[[modifiers, keycode], ...]: a press and a release per character."""
    out = []
    for ch in text:
        low = ch.lower()
        if low not in KEYS:
            raise UsbError("no key for %r (the table has a to z, 0 to 9, space, -, . and Return)" % ch)
        mods = LSHIFT if ch != low else 0
        out += [[mods, KEYS[low]], list(RELEASE)]
    return out


def expected_text(t1=TEXT1, t2=TEXT2, t3=TEXT3):
    return t1 + t2.upper() + t3


# ---------------------------------------------------------------- ioreg

def ioreg_text():
    """`ioreg -p IOUSB -l -w0`'s output (the rehearsal replaces this)."""
    p = subprocess.run(["ioreg", "-p", "IOUSB", "-l", "-w0"], capture_output=True, text=True, timeout=30)
    return p.stdout


def blocks(text):
    """Each `+-o` line with the lines under it, up to the next `+-o`."""
    out, cur = [], None
    for line in text.splitlines():
        if line.lstrip(" |").startswith("+-o "):
            if cur:
                out.append(cur)
            cur = [line]
        elif cur is not None:
            cur.append(line)
    if cur:
        out.append(cur)
    return ["\n".join(b) for b in out]


def keyer_block(text, vid=VID, pid=PID):
    """The block of the device with this vendor and product, or None. The
    property names are the ones macOS's ioreg is expected to show
    ("idVendor", "idProduct", "USB Address": unverified, not in FACTS)."""
    for b in blocks(text):
        if re.search(r'"idVendor" = %d\b' % vid, b) and re.search(r'"idProduct" = %d\b' % pid, b):
            return b.rstrip(" |\n") + "\n"
    return None


def usb_address(block):
    m = re.search(r'"USB Address" = (\d+)', block or "")
    return int(m.group(1)) if m else None


def wait_listed(timeout=IOREG_S):
    t0 = time.time()
    while True:
        b = keyer_block(ioreg_text())
        if b or time.time() - t0 >= timeout:
            return b, time.time() - t0
        time.sleep(1.0)


# ---------------------------------------------------------------- the board

def load(t, clk):
    """Reset, MCID, the firmware on tile 0 (every pin tile 0's), running.
    Returns (tile 0's host, words, BITP)."""
    words, syms, used = pj.assemble(pj.fw_path(FW), clk, max_words=MAX_WORDS)
    host = kh.KeyerHost(t, poll_limit=200000)

    async def go():
        await host.reset()
        n, ver = await host.mcid()
        if n != 3:
            raise UsbError("MCID says %d tiles (front end version %d): load build/keyer_usb.fs, the three-core "
                           "build with USB=1 (BENCH 8.12)" % (n, ver))
        await host.coresel(1)
        await host.own([1] * kh.OWN_BYTES)
        h = kh.KeyerHost(t, core=0, poll_limit=200000)
        await h.stop()
        await h.load_program(words[:max(i for i, w in enumerate(words) if w) + 1])
        await h.fifo_clear(0xF)
        await h.run(1)
        return h
    return kh.run_sync(go()), used, syms["BITP"]


def push_events(h, evs, timeout=30.0):
    """Push whole events as the inbox has room."""
    data = [b for e in evs for b in e]
    i, t0 = 0, time.time()
    while i < len(data):
        lv = kh.run_sync(h.levels())
        free = (kh.FIFO_DEPTH - lv[0]) & ~1
        if free:
            n = min(free, len(data) - i)
            kh.run_sync(h.write(kh.R_INBOX0, data[i:i + n]))
            i += n
            continue
        if time.time() - t0 > timeout:
            raise UsbError("the inbox stayed full for %.0f s: is the Mac polling? (%d of %d events taken)"
                           % (timeout, i // 2, len(data) // 2))
        time.sleep(POLL_S)


def drain(h, timeout=30.0):
    """Until Keyer has taken every event, then SETTLE_S for the last report."""
    t0 = time.time()
    while kh.run_sync(h.levels())[0]:
        if time.time() - t0 > timeout:
            raise UsbError("Keyer took no event for %.0f s: is the Mac polling?" % timeout)
        time.sleep(POLL_S)
    time.sleep(SETTLE_S)


def outbox(h):
    return kh.run_sync(h.pop(0))


def wait_outbox(h, timeout=LED_WAIT_S):
    t0 = time.time()
    while True:
        got = outbox(h)
        if got or time.time() - t0 >= timeout:
            return got
        time.sleep(0.02)


def type_text(h, text):
    push_events(h, events(text))
    drain(h)


def caps_lock(h):
    """Press Caps Lock, hold it HOLD_S, release; the LED bytes that came."""
    push_events(h, [[0, CAPS]])
    drain(h)
    time.sleep(HOLD_S)
    push_events(h, [list(RELEASE)])
    drain(h)
    return wait_outbox(h)


def ask(prompt):
    return input(prompt)


def ask_yn(prompt):
    while True:
        a = input(prompt + " [y/n] ").strip().lower()
        if a in ("y", "n"):
            return a == "y"


def capture_try(h, k, out):
    """One buffer, Left Shift held while it is armed and filled."""
    name = "usb_try%02d" % k
    env = dict(os.environ, KEYER_WF_WORKSPACE=os.path.join(ROOT, "tools", "wf",
                                                           os.environ.get("KEYER_USB_WORKSPACE", WORKSPACE)))
    push_events(h, [list(HOLD)] * (kh.FIFO_DEPTH // 2))
    cap = subprocess.Popen(["bash", os.path.join(HERE, "wf_capture_buf.sh"), name, str(TRY_SECONDS)],
                           cwd=ROOT, env=env)
    held = 0
    t0 = time.time()
    while cap.poll() is None and time.time() - t0 < TRY_SECONDS + 100:
        lv = kh.run_sync(h.levels())
        free = (kh.FIFO_DEPTH - lv[0]) & ~1
        if free:
            kh.run_sync(h.write(kh.R_INBOX0, HOLD * (free // 2)))
            held += free // 2
        time.sleep(0.02)
    rc = cap.wait()
    push_events(h, [list(RELEASE)])
    drain(h)
    wf = os.path.join(ROOT, "captures", "wf")
    br.copy_if(os.path.join(wf, name + ".status"), os.path.join(out, name + ".status"))
    csv = os.path.join(wf, name + ".csv")
    if rc != 0 or not os.path.exists(csv):
        return name, None, held
    br.gzip_file(csv, os.path.join(out, name + ".csv.gz"))
    return name, csv, held


# ---------------------------------------------------------------- the judge

def _states(table):
    """[(t_ns, state)] of the bus from D+ and D-: 'J', 'K', 'SE0', 'SE1'."""
    dp = table.edges_ns(br.channel(table, DIO_DP))
    dm = table.edges_ns(br.channel(table, DIO_DM))
    ts = sorted({t for t, _ in dp} | {t for t, _ in dm})
    name = {(0, 1): "J", (1, 0): "K", (0, 0): "SE0", (1, 1): "SE1"}
    out, i, j, a, b = [], 0, 0, dp[0][1], dm[0][1]
    for t in ts:
        while i < len(dp) and dp[i][0] <= t:
            a = dp[i][1]
            i += 1
        while j < len(dm) and dm[j][0] <= t:
            b = dm[j][1]
            j += 1
        s = name[(a, b)]
        if not out or out[-1][1] != s:
            out.append((t, s))
    return out


def _se0_end(states, t0, t1):
    """The SE0-to-J time of the end of packet inside [t0, t1], or None."""
    for (ta, sa), (tb, sb) in zip(states, states[1:]):
        if t0 <= tb <= t1 + BIT_NS and sa == "SE0" and sb == "J":
            return tb
    return None


def _first_k(states, after):
    return next((t for t, s in states if t > after and s == "K"), None)


def judge_buffer(table, want, addr=None):
    """One buffer: (ok, lines, annotations, info). `want`: the 8-byte report
    Keyer should send; `addr`: ioreg's USB Address if known."""
    if table.rate < MIN_RATE:
        return False, ["the buffer is %.1f MS/s; low speed needs at least %.0f (8 samples a bit): check the "
                       "workspace's rate" % (table.rate / 1e6, MIN_RATE / 1e6)], [], {}
    with tempfile.TemporaryDirectory() as d:
        vcd, off = br.sigrok_vcd(table, os.path.join(d, "usb.vcd"), {"dp": DIO_DP, "dm": DIO_DM})
        anns = pj.decode(vcd, STACK)
    pk = [a for a in anns if a.pd.startswith("usb_packet") and a.row == "Packets"]
    names = " / ".join(a.text for a in pk[:6]) + (" ..." if len(pk) > 6 else "")
    info = dict(packets=[a.text for a in pk])
    i = next((k for k, a in enumerate(pk) if re.match(r"IN ADDR \d+ EP 1$", a.text)), None)
    if i is None:
        return False, ["no IN to endpoint 1 in the buffer (packets: %s)" % (names or "none")], anns, info
    tin = pk[i]
    a_in = int(re.match(r"IN ADDR (\d+)", tin.text).group(1))
    info["address"] = a_in
    nxt = pk[i + 1] if i + 1 < len(pk) else None
    if nxt is None:
        return False, ["the IN to address %d endpoint 1 has no answer in the buffer" % a_in], anns, info
    if nxt.text == "NAK":
        return False, ["Keyer answered the IN with NAK: no report was waiting (packets: %s)" % names], anns, info
    m = re.match(r"(DATA[01]) \[ ?([0-9A-F ]*?) ?\]$", nxt.text)
    if not m:
        return False, ["the IN was answered with %r, not a DATA packet" % nxt.text], anns, info
    pid, payload = m.group(1), [int(x, 16) for x in m.group(2).split()]
    info.update(pid=pid, report=payload)
    ack = pk[i + 2] if i + 2 < len(pk) else None
    lines, ok = [], True
    if payload != list(want):
        ok = False
        lines.append("Keyer's %s carries %s, the report sent is %s" % (pid, " ".join("%02X" % b for b in payload),
                                                                       " ".join("%02X" % b for b in want)))
    if ack is None or ack.text != "ACK":
        return False, lines + ["no ACK from the Mac after Keyer's %s (next: %s)"
                               % (pid, ack.text if ack else "nothing in the buffer")], anns, info
    span = (tin.start, ack.end)
    fields = [a for a in anns if a.pd.startswith("usb_packet") and a.row == "Packet fields"
              and span[0] <= a.start <= span[1]]
    errs = [a for a in anns if ERRORS.search(a.text) and a.end >= span[0] and a.start <= span[1]]
    crc5 = [a.text for a in fields if a.text.startswith("CRC5")]
    crc16 = [a.text for a in fields if a.text.startswith("CRC16")]
    req = [a.text for a in anns if a.pd.startswith("usb_request") and a.text.startswith("BULK in")]
    want_req = "BULK in: [ %s ] : ACK" % " ".join("%02X" % b for b in want)
    if errs:
        ok = False
        lines.append("error annotations in the transaction: %s" % [a.text for a in errs[:4]])
    if len(crc5) != 1 or len(crc16) != 1:
        ok = False
        lines.append("CRC fields: %s %s (one CRC5 and one CRC16 expected, no ERROR)" % (crc5, crc16))
    if want_req not in req:
        ok = False
        lines.append("usb_request read %s, expected %r" % (req or "no BULK in", want_req))
    if addr is not None and a_in != addr:
        ok = False
        lines.append("the IN is to address %d; ioreg lists Keyer at USB Address %d" % (a_in, addr))
    st = _states(table)                                  # the VCD starts at the table's start: off is 0
    in_j = _se0_end(st, tin.start, tin.end)
    data_k = _first_k(st, in_j) if in_j is not None else None
    data_j = _se0_end(st, nxt.start, nxt.end)
    ack_k = _first_k(st, data_j) if data_j is not None else None
    resp = (data_k - in_j) / BIT_NS if in_j is not None and data_k is not None else None
    host = (ack_k - data_j) / BIT_NS if data_j is not None and ack_k is not None else None
    info.update(keyer_bits=resp, mac_bits=host)
    if resp is None or not 2.0 <= resp <= 7.5:
        ok = False
        lines.append("Keyer's answer %s bit times after the IN (USB: 2 to 7.5, FACTS U8, U9)"
                     % ("unmeasured" if resp is None else "%.2f" % resp))
    if host is None or host >= ACK_BY_BITS:
        ok = False
        lines.append("the host side's ACK %s bit times after Keyer's packet, at Keyer's pins (a device waits at "
                     "least %g, USB 2.0 7.1.19.1, FACTS U11)"
                     % ("unmeasured" if host is None else "%.2f" % host, ACK_BY_BITS))
    head = ("IN ADDR %d EP 1 (%s), Keyer's %s [ %s ] (%s), the Mac's ACK; usb_request: %s; Keyer answered %.2f "
            "bit times after the IN, the Mac %.2f after Keyer%s"
            % (a_in, crc5[0] if crc5 else "no CRC5", pid, " ".join("%02X" % b for b in payload),
               crc16[0] if crc16 else "no CRC16", req[0] if req else "nothing", resp or 0, host or 0,
               "" if addr is None else "; address %s ioreg's USB Address %d" % ("=" if a_in == addr else "!=", addr)))
    return ok, [head] + lines, anns, info


def report_of(event):
    return [event[0], 0, event[1], 0, 0, 0, 0, 0]


def judge_file(path, want, addr=None, out_txt=None):
    table = br.read_any(path)
    ok, lines, anns, info = judge_buffer(table, want, addr)
    if out_txt:
        br.write_annotations(out_txt, [a for a in anns if a.pd.startswith("usb_packet") and
                                       a.row in ("Packets", "Packet fields") or a.pd.startswith("usb_request")])
    info.update(rate=table.rate, samples=table.n)
    return ok, lines, info


# ---------------------------------------------------------------- main

def predictions(t1=TEXT1, t2=TEXT2, t3=TEXT3):
    return dict(listed="macOS lists a device with idVendor 4617 (0x1209) and idProduct 1 in ioreg",
                text="TextEdit shows exactly %r and a new line" % expected_text(t1, t2, t3),
                caps_on="after the first Caps Lock: an outbox byte with bit 1 set (unverified)",
                caps_off="after the second: an outbox byte with bit 1 clear (unverified)",
                capture="a buffer holds IN to Keyer's address endpoint 1, Keyer's DATA [ %s ], good CRCs, the "
                        "Mac's ACK" % " ".join("%02X" % b for b in report_of(HOLD)))


def run(a, out):
    clk = int(a.clock)
    v = dict(run=RUN, section="BENCH 8.12", build=a.build, bitstream="fpga/tangprimer25k/build/keyer_usb.fs (USB=1)",
             clock_hz=clk, date=datetime.datetime.now().isoformat(timespec="seconds"),
             prediction=predictions(a.text1, a.text2, a.text3),
             text=dict(t1=a.text1, t2=a.text2, t3=a.text3, expected=expected_text(a.text1, a.text2, a.text3)))
    t = kh.open_serial(a.serial, clk)
    try:
        h, used, bitp = load(t, clk)
        rate = clk / bitp
        print("tile 0 runs fw/%s at %.0f MHz: %d words, BITP %d cycles = %.4f Mbit/s (%+.2f %%; FACTS U1 allows "
              "1.5 %%)" % (FW, clk / 1e6, used, bitp, rate / 1e6, (rate / 1.5e6 - 1) * 100))
        v["firmware"] = dict(words=used, bitp=bitp, bit_rate=rate)
        ask("Now plug Keyer's USB-A plug into the hub or dock on the Mac. Press Enter once it is in. ")
        block, secs = wait_listed()
        v["listed"] = bool(block)
        addr = usb_address(block)
        if block:
            with open(os.path.join(out, "ioreg.txt"), "w") as f:
                f.write(block)
            print("macOS lists Keyer after %.0f s: idVendor 4617, idProduct 1%s (ioreg.txt: that device's block "
                  "only)" % (secs, ", USB Address %d" % addr if addr is not None else
                             "; no \"USB Address\" line (not compared)"))
        else:
            print("macOS does NOT list a device with idVendor 4617 and idProduct 1 after %.0f s: stop here and "
                  "tell me (the wiring of U1 to U10, the bitstream keyer_usb.fs)" % secs)
            v["ok"] = False
            return v
        v["usb_address"] = addr
        v["outbox_at_attach"] = outbox(h)
        if v["outbox_at_attach"]:
            print("outbox after attach: %s (SET_REPORT from the Mac)" % " ".join("%02X" % b for b in
                                                                                v["outbox_at_attach"]))
        ask("If a Keyboard Setup Assistant window opened, close it. Open TextEdit with an empty document "
            "(File > New). Press Enter here, then click into the TextEdit window within %d s, and leave the "
            "keyboard alone until this says so. " % FOCUS_S)
        for k in range(FOCUS_S, 0, -1):
            print("  typing in %d s" % k)
            time.sleep(1.0)
        type_text(h, a.text1)
        led1 = caps_lock(h)
        type_text(h, a.text2)
        led2 = caps_lock(h)
        type_text(h, a.text3 + "\n")
        v["leds"] = [led1, led2]
        on = bool(led1) and bool(led1[-1] & 0x02)
        off = bool(led2) and not (led2[-1] & 0x02)
        print("Caps Lock 1: outbox %s: %s" % (" ".join("%02X" % b for b in led1) or "nothing within 3 s",
                                            "bit 1 set, as predicted" if on else "NOT as predicted"))
        print("Caps Lock 2: outbox %s: %s" % (" ".join("%02X" % b for b in led2) or "nothing within 3 s",
                                            "bit 1 clear, as predicted" if off else "NOT as predicted"))
        v["caps_as_predicted"] = on and off
        want_text = expected_text(a.text1, a.text2, a.text3)
        seen = ask_yn("Click back into this terminal. Does the TextEdit window show exactly %r and a new line?"
                      % want_text)
        v["text_seen"] = seen
        print("TextEdit: %s" % ("as predicted" if seen else "NOT as predicted (Ahan's answer)"))
        ask("The capture: hands off the keyboard and mouse (Keyer holds Left Shift during each try, about 25 s "
            "a try, up to %d tries). Press Enter to start. " % a.tries)
        want = report_of(HOLD)
        tries = []
        for k in range(1, a.tries + 1):
            name, csv, held = capture_try(h, k, out)
            if csv is None:
                print("try %d: the capture failed (captures/wf/%s.status)" % (k, name))
                tries.append(dict(name=name, ok=False, lines=["the capture failed"]))
                continue
            ok, lines, info = judge_file(csv, want, addr, os.path.join(out, name + ".sigrok.txt"))
            print("try %d: %s %s" % (k, "PASS" if ok else "FAIL", lines[0]))
            for ln in lines[1:]:
                print("  " + ln)
            tries.append(dict(name=name, ok=ok, lines=lines, info=info, held_events=held))
            if ok:
                break
        v["tries"] = tries
        v["capture_ok"] = any(x["ok"] for x in tries)
        v["ok"] = v["listed"] and v["text_seen"] and v["capture_ok"]
        print("V0: unplug Keyer's USB-A plug now, before anything else (BENCH 8.12, the V-steps).")
    finally:
        t.close()
    return v


def rejudge(d):
    with open(os.path.join(d, "verdict.json")) as f:
        v = json.load(f)
    want = report_of(HOLD)
    ok_any = False
    for x in v.get("tries", []):
        p = os.path.join(d, x["name"] + ".csv.gz")
        if not os.path.exists(p):
            print("%s: no buffer" % x["name"])
            continue
        ok, lines, _ = judge_file(p, want, v.get("usb_address"))
        ok_any |= ok
        print("%s: %s %s" % (x["name"], "PASS" if ok else "FAIL", lines[0]))
        for ln in lines[1:]:
            print("  " + ln)
    print("capture %s" % ("OK" if ok_any else "NOT OK"))
    return 0 if ok_any else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--serial", help="the Dock's serial port")
    src.add_argument("--judge", metavar="DIR", help="judge the committed buffers in DIR again (no board)")
    ap.add_argument("--build", default="", help="git describe of the bitstream's commit, with N=3 USB")
    ap.add_argument("--clock", type=float, default=CLOCK)
    ap.add_argument("--tries", type=int, default=TRIES)
    ap.add_argument("--text1", default=TEXT1)
    ap.add_argument("--text2", default=TEXT2, help="typed with Caps Lock on")
    ap.add_argument("--text3", default=TEXT3)
    a = ap.parse_args(argv)
    if a.judge:
        return rejudge(a.judge)
    for s in (a.text1, a.text2, a.text3):
        events(s)
    out = br.run_dir(RUN, ROOT)
    with br.terminal_log(os.path.join(out, "terminal.log")):
        print("bench_usb: BUILD %s, %s, %.0f MHz" % (a.build or "(not given)",
                                                     datetime.datetime.now().isoformat(timespec="seconds"),
                                                     a.clock / 1e6))
        for k, p in predictions(a.text1, a.text2, a.text3).items():
            print("prediction (%s): %s" % (k, p))
        try:
            v = run(a, out)
        except (UsbError, kh.KeyerError, br.ResultsError, pj.SigrokError, OSError, ValueError) as e:
            print("usb: %s" % e)
            br.save_json(os.path.join(out, "verdict.json"), dict(run=RUN, build=a.build, ok=False, error=str(e)))
            return 2
        print("usb %s: listed %s; TextEdit %s; Caps Lock %s; capture %s"
              % ("OK" if v.get("ok") else "NOT OK", "yes" if v.get("listed") else "no",
                 "as predicted" if v.get("text_seen") else "not as predicted",
                 "as predicted" if v.get("caps_as_predicted") else "not as predicted",
                 ("try %d" % next(i + 1 for i, x in enumerate(v["tries"]) if x["ok"])) if v.get("capture_ok")
                 else "no try held IN, DATA and ACK"))
        br.save_json(os.path.join(out, "verdict.json"), v)
        print("saved %s/ (commit it: git add %s)" % (br.rel(out, ROOT), br.RESULTS))
    return 0 if v.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
