#!/usr/bin/env python3
"""Keyer in one minute, with Python alone (FACTORY_LOG F-016 1).

    python3 tools/quickstart.py            speak: one core sends a line of UART
    python3 tools/quickstart.py flip       corrupt it live: a second core flips
                                           one bit, a third core receives it
                                           and catches the error

Both run the repository's own assembler (tools/keyerasm.py) and golden model
(tools/keyersim_n.py, a three-tile Keyer-N chip) on the catalogue's UART
firmware (fw/uart.s). No simulator, no sigrok, nothing to install.

The chip, as the bench and the fault matrix use it (docs/faults.md section 1;
a tile is one of the chip's three cores):

  tile 0  fw/uart.s, thread 0: sends the text on TX (uo2).
  tile 1  fw/fault_at.s: waits for TX's first change, then for a delay, then
          inverts one bit period of the passed-through copy (with `flip`).
  tile 2  fw/uart.s, thread 1 alone, assembled with RX = uio0: receives the
          flipped copy and reports to the host what it got. Its receive
          stream marks a byte whose stop bit was low as POSIX termios PARMRK
          does (fw/uart.s's header).

TX leaves the chip on uo2 and comes back in on ui7 (on a board, a jumper;
here the model copies the pad each cycle). The crossbar (SEMANTICS 18.2)
passes ui7 to two pins that tile 1 owns: uio0 through XOR with tile 1's
output bit (the copy tile 1 can corrupt) and uio2 without (the clean copy).
Both copies are two cycles behind ui7.

Output: the bytes a plain UART decoder reads on the line (in this file, so
nothing outside Python is needed), what tile 2 received, and a waveform
file (VCD, for GTKWave or Surfer) with TX, both copies and tile 1's bit.

The browser playground (site/playground/) runs this same file through
Pyodide; tools/test_quickstart.py keeps both commands and the playground's
output equal to this command line's.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import keyerasm  # noqa: E402
import keyerhost as kh  # noqa: E402
from keyersim_n import KeyerN, ModelTransport  # noqa: E402

FW = os.path.join(REPO, "fw")
UART_FW = "uart.s"
FAULT_FW = "fault_at.s"

TEXT = "Hello Keyer!"         # the middle byte, the one flip corrupts, is the K
CLK_HZ = 12_000_000          # a clock the catalogue's cases use (lin, ook_oregon); --clock sets another
BAUD = 115_200
MAX_TEXT = 16                # tile 0's inbox is 16 deep; the host pushes the text before it starts

TX = 18                      # uo2: fw/uart.s's TX (pin numbers as keyer_isa: uio 0-7, ui 8-15, uo 16-23)
WIRE = 15                    # ui7: the outside wire's end, the crossbar's source
FLIP = 0                     # uio0: the copy through XOR (tile 1's bit), tile 2's RX
CLEAN = 2                    # uio2: the clean copy
SIGNALS = (("tx", TX), ("line_flipped", FLIP), ("line_clean", CLEAN))
PASS_LATENCY = 2             # a passed-through copy is two cycles behind its source (18.1)


class QuickstartError(Exception):
    pass


def read_fw(name):
    with open(os.path.join(FW, name)) as f:
        return f.read()


def assemble(source, symbols):
    """keyerasm on source text with -D symbols: (512-word image, symbols)."""
    words, syms, _ = keyerasm.assemble(source, symbols=symbols)
    return keyerasm.to_list(words), syms


def trim(words):
    used = max((i for i, w in enumerate(words) if w), default=-1) + 1
    return words[:used]


# ---------------------------------------------------------------- a UART decoder

def uart_decode(changes, div, end):
    """Decode 8N1 from a line's changes [(cycle, level)] (the first entry is
    the level at the start), one bit every `div` cycles, sampling each bit in
    its middle, until cycle `end`. Returns [(start cycle, byte, stop bit ok)].
    A start bit is a fall from high; after a frame, the next start bit is the
    next fall, so a low stop bit is followed by a search for a high level
    first."""
    def level_at(c):
        lo, hi = 0, len(changes) - 1
        while lo < hi:                       # the last change at or before c
            mid = (lo + hi + 1) // 2
            if changes[mid][0] <= c:
                lo = mid
            else:
                hi = mid - 1
        return changes[lo][1]

    frames = []
    i = 1
    while i < len(changes):
        c, v = changes[i]
        if v != 0 or changes[i - 1][1] != 1:
            i += 1
            continue
        if c + 10 * div > end:
            break
        if level_at(c + div // 2) != 0:      # a glitch, not a start bit
            i += 1
            continue
        b = 0
        for k in range(8):
            b |= level_at(c + div + k * div + div // 2) << k
        stop = level_at(c + 9 * div + div // 2)
        frames.append((c, b, bool(stop)))
        after = c + 9 * div + div // 2
        while i < len(changes) and changes[i][0] <= after:
            i += 1
    return frames


# ---------------------------------------------------------------- the chip

class Demo:
    """One run of the three tiles. flip: None, or (delay, width) for tile 1
    in cycles after it observes TX's first change (fw/fault_at.s)."""

    progress = None      # f(cycles done, cycles in all), called between pieces of a run

    def __init__(self, text, clk_hz, baud, flip=None, source=None):
        self.text, self.clk_hz, self.baud, self.flip_arg = text, int(clk_hz), int(baud), flip
        self.div = (self.clk_hz + self.baud // 2) // self.baud
        k = self.k = KeyerN(3)
        k.ext_uio = 0xFF                         # pull-ups on released uio pads
        self.changes = {name: [] for name, _ in SIGNALS}
        self.flip_changes = []
        self.t0 = None
        self.received = []
        t = ModelTransport(k, on_cycle=self._pre)
        self.hosts = [kh.KeyerHost(t, core=i) for i in range(3)]
        self.front = kh.KeyerHost(t)
        run = kh.run_sync
        syms = {"CLK_HZ": self.clk_hz, "BAUD": self.baud}
        self.tx_words, _ = assemble(read_fw(UART_FW) if source is None else source, dict(syms))
        self.rx_words, rx_syms = assemble(read_fw(UART_FW), dict(syms, RX=FLIP))
        self.fa_words, _ = assemble(read_fw(FAULT_FW), {"CLK_HZ": self.clk_hz, "SRC": WIRE})
        h0, h1, h2 = self.hosts
        run(h0.load_program(trim(self.tx_words)))
        run(h1.load_program(trim(self.fa_words)))
        run(h2.load_program(trim(self.rx_words)))
        own = [0x01] * kh.OWN_BYTES              # every pin tile 0's, but the two copies
        own[FLIP] = own[CLEAN] = 0x02            # tile 1's
        cfg = [0] * kh.PASS_BYTES
        cfg[FLIP] = kh.pass_byte(WIRE, xor=True)
        cfg[CLEAN] = kh.pass_byte(WIRE)
        run(self.front.own(own))
        run(self.front.passthru(cfg))
        run(h2.set_pc(1, rx_syms["rx_init"]))    # tile 2: the receiver thread alone
        run(h2.run(2))
        if flip is not None:
            d, w = flip
            run(h1.push(0, fault_inbox(0, 1 << FLIP, d, w)))
            run(h1.run(1))
        run(h0.push(0, list(text.encode("latin-1"))))
        run(h0.run(1))                           # tile 0 starts: TX goes high (idle)

    def _pre(self, k):
        """Before every step: the outside wire (uo2 to ui7), then the
        recording of the coming cycle."""
        pad = k.pad()
        tx = (pad >> TX) & 1
        k.ext_ui = (k.ext_ui & ~(1 << (WIRE - 8))) | (tx << (WIRE - 8))
        if self.t0 is None:
            if not k.tiles[0].threads[0].running:
                return
            self.t0 = k.cycle
        pad = k.pad()
        for name, pin in SIGNALS:
            v = (pad >> pin) & 1
            ch = self.changes[name]
            if not ch or ch[-1][1] != v:
                ch.append((k.cycle, v))
        b = k.tiles[1].uio_out & 1
        if not self.flip_changes or self.flip_changes[-1][1] != b:
            self.flip_changes.append((k.cycle, b))

    def go(self):
        """Run until the whole text has gone out and two idle frames more,
        draining tile 2's outbox as it fills."""
        frames = len(self.text) + 2
        end = self.t0 + 64 + frames * 10 * self.div
        k, h2 = self.k, self.hosts[2]
        while k.cycle < end:
            for _ in range(min(4 * 10 * self.div, end - k.cycle)):
                self._pre(k)
                k.step()
            self.received += kh.run_sync(h2.pop(1))
            if Demo.progress:
                Demo.progress(k.cycle - self.t0, end - self.t0)
        self.end = k.cycle
        return self

    def flip_span(self):
        """(start, width) in cycles where the two copies differ, or None."""
        diff = []
        a, b = self.changes["line_flipped"], self.changes["line_clean"]
        ev = sorted({c for c, _ in a} | {c for c, _ in b})
        def at(ch, c):
            v = ch[0][1]
            for cc, vv in ch:
                if cc > c:
                    break
                v = vv
            return v
        for c in ev:
            d = at(a, c) != at(b, c)
            if not diff or diff[-1][1] != d:
                diff.append((c, d))
        spans = [(c, diff[i + 1][0] - c) for i, (c, d) in enumerate(diff) if d and i + 1 < len(diff)]
        if len(spans) > 1:
            raise QuickstartError("the copies differ in %d places, not one: %r" % (len(spans), spans))
        return spans[0] if spans else None


def encode_delay(d):
    """(P, K, R) with P * K + R = d (fw/fault_at.s; tools/faults.py)."""
    d = int(d)
    if d < 80:
        raise QuickstartError("delay %d under 80 cycles" % d)
    k = max(1, -(-(d - 64) // 60000))
    p = (d - 64) // k
    return p, k, d - p * k


def fault_inbox(act, mask, d, w):
    p, k, r = encode_delay(d)
    w = int(w)
    return [act, mask, p >> 8, p & 0xFF, k, r >> 8, r & 0xFF, w >> 8, w & 0xFF]


# ---------------------------------------------------------------- the two commands

def frame_bits(byte):
    """The ten bits of an 8N1 frame on the wire: start, data LSB first, stop."""
    return [0] + [(byte >> i) & 1 for i in range(8)] + [1]


def run_demo(text=TEXT, clk_hz=CLK_HZ, baud=BAUD, flip_byte=None, flip_bit="stop", source=None):
    """The result of either command, as a JSON-able dict. flip_byte None:
    no flip. Otherwise tile 1 inverts bit `flip_bit` ("stop", "start" or a
    data bit 0-7) of byte `flip_byte` of the text. source: tile 0's program
    in place of fw/uart.s (the playground's editor); it must send its inbox
    on TX (uo2) as 8N1 at BAUD from CLK_HZ, as uart.s does."""
    if not 1 <= len(text) <= MAX_TEXT:
        raise QuickstartError("the text is 1 to %d characters" % MAX_TEXT)
    try:
        data = list(text.encode("latin-1"))
    except UnicodeEncodeError:
        raise QuickstartError("the text must be Latin-1")
    t_start = time.time()
    try:
        clean = Demo(text, clk_hz, baud, source=source).go()
    except keyerasm.AsmError as e:
        raise QuickstartError("assembler: %s" % e)
    div = clean.div
    if div < 12:
        raise QuickstartError("clock %d Hz is too slow for %d baud (fw/uart.s needs 12 cycles a bit)"
                              % (clk_hz, baud))
    tx_frames = uart_decode(clean.changes["tx"], div, clean.end)
    res = dict(text=text, clk_hz=int(clk_hz), baud=int(baud), div=div,
               firmware=[UART_FW if source is None else "(typed)", FAULT_FW],
               sent=data, flip=None)
    runs = 1
    demo = clean
    if flip_byte is not None:
        if not 0 <= flip_byte < len(data):
            raise QuickstartError("byte %r: the text has bytes 0 to %d" % (flip_byte, len(data) - 1))
        pos = {"start": 0, "stop": 9}.get(flip_bit)
        if pos is None:
            if not (isinstance(flip_bit, int) or str(flip_bit).isdigit()) or not 0 <= int(flip_bit) <= 7:
                raise QuickstartError("bit %r: stop, start or a data bit 0 to 7" % (flip_bit,))
            flip_bit = int(flip_bit)
            pos = 1 + flip_bit
        if len(tx_frames) != len(data):
            raise QuickstartError("the clean run sent %d frames, not %d" % (len(tx_frames), len(data)))
        # Cycles count from each run's own first change of TX (high at tile
        # 0's start): the host's set-up takes longer in a run with a flip.
        first_edge = clean.changes["tx"][1][0]
        start = tx_frames[flip_byte][0] - first_edge + pos * div + PASS_LATENCY   # on the copies
        want = (start, div)
        o_b, o_w = OVERHEAD
        for _ in range(4):
            d = want[0] - o_b
            w = want[1] - o_w
            demo = Demo(text, clk_hz, baud, flip=(d, w), source=source).go()
            runs += 1
            got = demo.flip_span()
            if got is None:
                raise QuickstartError("tile 1 did not flip within the run")
            got = (got[0] - demo.changes["tx"][1][0], got[1])
            if got == want:
                break
            o_b += got[0] - want[0]
            o_w += got[1] - want[1]
        else:
            # A thread acts every 2 cycles, so when the bit time is an odd count of cycles (521 at
            # 60 MHz and 115200 baud) the flip cannot sit on the bit to the cycle: one cycle off at
            # either end is the nearest slot and is taken (D-108's review of this script).
            if abs(got[0] - want[0]) > 1 or abs(got[1] - want[1]) > 1:
                raise QuickstartError("tile 1 did not land the flip at %r (got %r)" % (want, got))
        res["flip"] = dict(byte=flip_byte, bit=flip_bit, char=chr(data[flip_byte]),
                           bit_was=frame_bits(data[flip_byte])[pos],
                           start=got[0] + demo.changes["tx"][1][0] - demo.t0, width=got[1])
        if got != want:
            res["flip"]["off"] = [got[0] - want[0], got[1] - want[1]]     # cycles, start and width
    line = uart_decode(demo.changes["line_flipped"], div, demo.end)
    got_bytes, errors = kh.uart_unmark(demo.received)
    res.update(
        decoded=[dict(byte=b, stop_ok=ok) for _, b, ok in line],
        clean_decoded=[b for _, b, _ in uart_decode(demo.changes["line_clean"], div, demo.end)],
        received=got_bytes, received_errors=errors, received_raw=list(demo.received),
        cycles=demo.end - demo.t0, runs=runs,
        waves={name: [[c - demo.t0, v] for c, v in demo.changes[name]] for name, _ in SIGNALS},
        flip_bit_wave=[[c - demo.t0, v] for c, v in demo.flip_changes],
        frames=[[c - demo.t0, b] for c, b, _ in uart_decode(demo.changes["line_clean"], div, demo.end)])
    res["caught"] = bool(errors)
    res["seconds"] = round(time.time() - t_start, 2)
    return res


# fw/fault_at.s's fixed delays from the observed first edge to the flip on
# the copy (o_b) and its width's excess (o_w), as tools/faults.py measures
# them. run_demo corrects them if they are off, at the cost of a run.
OVERHEAD = (26, 6)          # measured 2026-12-22 at 12 and 60 MHz, 9600 and 115200 baud


def result_core(res):
    """The parts of a result that the playground must reproduce exactly
    (everything but the wall-clock time)."""
    return {k: v for k, v in res.items() if k != "seconds"}


# ---------------------------------------------------------------- output

def write_vcd(res, path):
    """A VCD of the run: TX, both copies and tile 1's bit, 1 ns steps."""
    ns = 1e9 / res["clk_hz"]
    sig = [("tx", "!", "TX (uo2, core 0)"), ("line_flipped", '"', "uio0, through XOR: core 2's RX"),
           ("line_clean", "#", "uio2, the clean copy"), ("flip", "%", "core 1's XOR bit")]
    waves = dict(res["waves"], flip=res["flip_bit_wave"])
    ev = {}
    for name, code, _ in sig:
        for c, v in waves[name]:
            ev.setdefault(max(c, 0), []).append((code, v))
    lines = ["$comment Keyer quickstart: %s, %d Hz, %d baud $end" % (res["text"], res["clk_hz"], res["baud"]),
             "$timescale 1ns $end", "$scope module keyer $end"]
    for name, code, desc in sig:
        lines.append("$var wire 1 %s %s $end" % (code, name))
    lines += ["$upscope $end", "$enddefinitions $end"]
    for c in sorted(ev):
        lines.append("#%d" % round(c * ns))
        lines += ["%d%s" % (v, code) for code, v in ev[c]]
    lines.append("#%d" % round(res["cycles"] * ns))
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    return path


def show(b):
    return chr(b) if 32 <= b < 127 else "\\x%02x" % b


def text_of(bs):
    return "".join(show(b) for b in bs)


def bit_strip(res, which, byte):
    """One frame of a line as characters, a bit per pair: '‾‾' high, '__' low."""
    c0 = res["frames"][byte][0]
    div = res["div"]
    ch = res["waves"][which]
    out = []
    for k in range(10):
        c = c0 + k * div + div // 2
        v = ch[0][1]
        for cc, vv in ch:
            if cc > c:
                break
            v = vv
        out.append("‾‾" if v else "__")
    return "".join(out)


def report(res):
    out = []
    say = out.append
    say("Keyer quickstart: fw/uart.s on the three-core golden model, %s Hz, %d baud (%d cycles a bit)"
        % (format(res["clk_hz"], ","), res["baud"], res["div"]))
    say("  host -> core 0's inbox:      %r" % res["text"])
    say("  decoded on the line (uio0):  %r%s" % (text_of(d["byte"] for d in res["decoded"]),
        "" if all(d["stop_ok"] for d in res["decoded"]) else
        "   framing error at byte %s" % ", ".join(str(i) for i, d in enumerate(res["decoded"]) if not d["stop_ok"])))
    f = res["flip"]
    if f:
        say("  core 1 flipped:              the %s of byte %d (%r): %d cycles (one bit) at cycle %d"
            % ("stop bit" if f["bit"] == "stop" else "start bit" if f["bit"] == "start" else "data bit %s" % f["bit"],
               f["byte"], f["char"], f["width"], f["start"]))
        say("      clean copy (uio2)     %s" % bit_strip(res, "line_clean", f["byte"]))
        say("      flipped copy (uio0)   %s" % bit_strip(res, "line_flipped", f["byte"]))
        say("                            st 0 1 2 3 4 5 6 7 sp")
    errs = res["received_errors"]
    say("  core 2 received:             %r%s" % (text_of(res["received"]),
        "" if not errs else "   framing error reported at byte %s" % ", ".join(map(str, errs))))
    if f:
        if res["caught"]:
            say("CAUGHT: core 2's receiver reported the corrupted byte to the host.")
        elif res["received"] != res["sent"]:
            say("SILENT: the byte changed and nothing reported it. 8N1 carries no check on its data bits;")
            say("        flip the stop bit (the default) to see the receiver catch it.")
        else:
            say("MASKED: the flip changed nothing the receiver kept.")
    elif res["received"] == res["sent"]:
        say("OK: the line decodes to the text, and core 2 received it unchanged.")
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Keyer in one minute: one core speaks UART; with 'flip', a second core "
                    "corrupts one bit live and a third catches it.")
    ap.add_argument("command", nargs="?", choices=("run", "flip"), default="run")
    ap.add_argument("--text", default=TEXT, help="what core 0 sends (1 to 16 Latin-1 characters)")
    ap.add_argument("--byte", type=int, default=None, help="flip: which byte (default the middle one)")
    ap.add_argument("--bit", default="stop", help="flip: stop (default), start, or a data bit 0-7")
    ap.add_argument("--clock", type=float, default=CLK_HZ,
                    help="model clock, Hz (default 12e6, which the model runs in a second or two; 60e6 is "
                         "the chip's clock and takes five times as long)")
    ap.add_argument("--baud", type=int, default=BAUD)
    ap.add_argument("--vcd", default=None, help="waveform file (default keyer_quickstart[_flip].vcd here)")
    ap.add_argument("--json", action="store_true", help="print the result as JSON instead")
    a = ap.parse_args(argv)
    flip_byte = None
    if a.command == "flip":
        flip_byte = len(a.text) // 2 if a.byte is None else a.byte
    last = [time.time(), 0]

    def progress(done, total):          # a long run (a slow baud at a fast clock) says it is alive
        if done < last[1]:
            last[1] = 0                 # the next model run
        if time.time() - last[0] >= 5 and done > last[1]:
            last[0], last[1] = time.time(), done
            print("quickstart: %d of %d cycles of this model run" % (done, total), file=sys.stderr, flush=True)
    Demo.progress = progress
    try:
        res = run_demo(a.text, int(a.clock), a.baud, flip_byte, a.bit)
    except QuickstartError as e:
        print("quickstart: %s" % e, file=sys.stderr)
        return 2
    finally:
        Demo.progress = None
    vcd = a.vcd or ("keyer_quickstart_flip.vcd" if a.command == "flip" else "keyer_quickstart.vcd")
    write_vcd(res, vcd)
    if a.json:
        print(json.dumps(result_core(res), sort_keys=True))
        return 0
    print(report(res))
    print("Waveform: %s (GTKWave or Surfer). %d cycles simulated, %d model runs, %.1f s."
          % (vcd, res["cycles"], res["runs"], res["seconds"]))
    if a.command == "run":
        print("Next: python3 tools/quickstart.py flip")
    return 0


if __name__ == "__main__":
    sys.exit(main())
