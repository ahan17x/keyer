"""The GarageBand shot (docs/BENCH.md 8.7, VIDEO.md): Keyer sends the song
file from one core to another over a wire, GarageBand plays the file that
arrived, and the buzzer plays live from the chip.

    python3 tools/bench_garageband.py run [--serial PORT]          the shot: one Enter, nothing else
    python3 tools/bench_garageband.py calibrate [--tries 5]        GarageBand's start delay, by the microphone
    python3 tools/bench_garageband.py check                        the macOS permissions the run needs
    python3 tools/bench_garageband.py ready                        the display's KEYER screen, after a power-up

run, in order:
1. Tile 0 sends every byte of SONG (the 45-second .mid) on uo5 as a UART at
   31,250 baud (fw/uart.s, thread 0, TX = uo5). The jumper of W2 and W4
   takes uo5 to ui7, where tile 1 receives it (fw/uart.s, thread 1, RX =
   ui7) and hands each byte to the host. The host never lets more bytes
   be on their way than tile 1's outbox can hold (16, an 0xFF counting
   twice: uart.s marks it as 0xFF 0xFF), so nothing is lost for want of
   room. Then: bytes sent, bytes received, and whether they are the same.
2. Only the received bytes are written, as a new .mid
   (captures/garageband/received_TIME.mid). If nothing arrived, or a byte
   is missing or different, the run says so and stops: GarageBand is not
   started and the original file is never used in its place.
3. GarageBand opens the received file (its three tracks, the drums
   included); any project already open is closed without saving (System
   Events presses the dialog's button); the run waits for the window.
   The GarageBand and Terminal windows are put side by side.
4. 3-2-1, then GarageBand's play (a space key sent to GarageBand) and the
   buzzer and LED part on tile 2 (fw/song.s; song.py's top line of the
   original file, moved up by octaves, --octaves auto) start together:
   the one that takes longer to sound starts first by the measured
   difference (calibrate). Tile 2 drives the buzzer (uo4) and the stick
   (uo2) only: song.s's MIDI pin (uo3) is left to tile 0, so no MIDI
   from the original file leaves the chip.
5. At the end GarageBand is stopped, the buzzer is silent (song.s ends
   low), the stick is turned off, and one closing line is printed.

calibrate: the microphone hears the buzzer start (tile 2 alone, one
note) and, two seconds later, GarageBand start (the space key); the
difference between "keyed" and "heard" for each, over several tries,
gives the offset that run applies, and its spread. Saved in
captures/garageband/offset.json.

macOS permissions (check prints what is missing): the app that runs this
(Terminal) needs Accessibility (System Settings > Privacy & Security >
Accessibility) for the space key and the window placement, Automation of
System Events (asked on first use), and, for calibrate only, Microphone.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import ctypes
import ctypes.util
import glob
import json
import os
import statistics
import subprocess
import sys
import threading
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import keyerasm  # noqa: E402
import keyerhost as kh  # noqa: E402
import song  # noqa: E402
from keyerhost_pc import uart_unmark  # noqa: E402

CLK = 50_000_000                 # the Tang Primer 25K build
BAUD = 31_250
TX_PIN, RX_PIN = 21, 15          # uo5, ui7 (the jumper of W2 and W4)
SONG = os.path.join(ROOT, "captures", "song", "final2_45.mid")
OUT = os.path.join(ROOT, "captures", "garageband")
OFFSET = os.path.join(OUT, "offset.json")
OUTBOX = 16                      # tile 1's outbox, in marked bytes
BATCH = 48                       # request bytes a batch (song.BATCH_MAX)
SILENT_S = 0.4                   # nothing framed this long after the first byte went: nothing arrives
STALL_S = 1.5
OWN_SONG = (8, 10)               # OWN bytes of uo2 (the stick) and uo4 (the buzzer): tile 2
GB = "GarageBand"
LEAD = 0.5                       # song.LEAD_S


def sel(mask):
    return ("w", kh.R_CORESEL, [mask])


def program(name, **sym):
    with open(os.path.join(ROOT, "fw", name)) as f:
        words, syms, _ = keyerasm.assemble(f.read(), symbols=dict(CLK_HZ=CLK, **sym))
    return keyerasm.to_list(words, size=max(words) + 1), syms


def port():
    p = sorted(glob.glob("/dev/cu.usbserial-*1"))
    if not p:
        raise SystemExit("The Dock is not connected (no /dev/cu.usbserial-...1): plug in its USB-C cable.")
    return p[0]


# ---------------------------------------------------------------- macOS

def osa(script, check=True):
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(r.stderr.strip())
    return r.stdout.strip()


# macOS only: on GitHub's Linux runners (the check job imports this file for
# its tests) there is no ApplicationServices, and only the transfer is tested.
KEY_SPACE, KEY_RETURN = 49, 36
if sys.platform == "darwin":
    _ax = ctypes.cdll.LoadLibrary(ctypes.util.find_library("ApplicationServices"))
    _ax.AXIsProcessTrusted.restype = ctypes.c_bool
    _ax.CGEventCreateKeyboardEvent.restype = ctypes.c_void_p
    _ax.CGEventCreateKeyboardEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint16, ctypes.c_bool]
    _ax.CGEventPostToPid.argtypes = [ctypes.c_int, ctypes.c_void_p]
    _cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
    _cf.CFRelease.argtypes = [ctypes.c_void_p]

    _cf.CFStringCreateWithCString.restype = ctypes.c_void_p
    _cf.CFStringCreateWithCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32]
    _cf.CFArrayGetCount.restype = ctypes.c_long
    _cf.CFArrayGetCount.argtypes = [ctypes.c_void_p]
    _cf.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
    _cf.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
    _cf.CFStringGetCString.restype = ctypes.c_bool
    _cf.CFStringGetCString.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32]
    _cf.CFGetTypeID.restype = ctypes.c_ulong
    _cf.CFGetTypeID.argtypes = [ctypes.c_void_p]
    _cf.CFStringGetTypeID.restype = ctypes.c_ulong
    _ax.AXUIElementCreateApplication.restype = ctypes.c_void_p
    _ax.AXUIElementCreateApplication.argtypes = [ctypes.c_int]
    _ax.AXUIElementCopyAttributeValue.restype = ctypes.c_int
    _ax.AXUIElementCopyAttributeValue.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    _ax.AXUIElementPerformAction.restype = ctypes.c_int
    _ax.AXUIElementPerformAction.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
UTF8 = 0x08000100


def _cfs(text):
    return _cf.CFStringCreateWithCString(None, text.encode(), UTF8)


def _attr(el, name):
    v = ctypes.c_void_p()
    k = _cfs(name)
    err = _ax.AXUIElementCopyAttributeValue(el, k, ctypes.byref(v))
    _cf.CFRelease(k)
    return v.value if err == 0 else None


def _str(v):
    if not v or _cf.CFGetTypeID(v) != _cf.CFStringGetTypeID():
        return None
    buf = ctypes.create_string_buffer(1024)
    return buf.value.decode() if _cf.CFStringGetCString(v, buf, 1024, UTF8) else None


def _kids(el):
    a = _attr(el, "AXChildren")
    return [_cf.CFArrayGetValueAtIndex(a, i) for i in range(_cf.CFArrayGetCount(a))] if a else []


def gb_play_button(pid):
    """GarageBand's Play checkbox (Tracks window > Control Bar), as an AX
    element to press: AXPress does not depend on keyboard focus."""
    app = _ax.AXUIElementCreateApplication(pid)
    for w in _kids(app):
        if "Tracks" not in (_str(_attr(w, "AXTitle")) or ""):
            continue
        for g in _kids(w):
            if _str(_attr(g, "AXDescription")) != "Control Bar":
                continue
            for c in _kids(g):
                if _str(_attr(c, "AXTitle")) == "Play":
                    return c
    raise RuntimeError("GarageBand's Play button was not found")


def press(el):
    k = _cfs("AXPress")
    err = _ax.AXUIElementPerformAction(el, k)
    _cf.CFRelease(k)
    return err


def trusted():
    return bool(_ax.AXIsProcessTrusted())


def gb_pid():
    r = subprocess.run(["pgrep", "-x", GB], capture_output=True, text=True)
    return int(r.stdout.split()[0]) if r.stdout.strip() else None


def key_to(pid, code):
    """One key press and release posted to the process (needs Accessibility)."""
    for down in (True, False):
        e = _ax.CGEventCreateKeyboardEvent(None, code, down)
        _ax.CGEventPostToPid(pid, e)
        _cf.CFRelease(e)


def gb_windows():
    out = osa('tell application "System Events" to if exists process "GarageBand" then '
              'get name of every window of process "GarageBand"', check=False)
    return [w.strip() for w in out.split(",") if w.strip()]


CB = ('first group of (first window whose name contains "Tracks") whose description is "Control Bar"')


def gb_prepare(strict=False):
    """Stopped, playhead at the beginning, Metronome Click and Count In off
    (the metronome clicks during playback). A narrow window hides the
    metronome and count-in buttons (and shows Stop for Go to Beginning at
    the start), so run() calls it with strict=True at full width, before
    arrange(); later calls accept them hidden. Returns True when it is so."""
    out = osa('''tell application "System Events" to tell process "GarageBand"
  set cb to %s
  repeat with t in {"Play", "Metronome Click", "Count In"}
    try
      set c to (first checkbox of cb whose title is t)
      if value of c is 1 then click c
    end try
  end repeat
  repeat with b in buttons of cb
    try
      if value of attribute "AXTitle" of b is "Go to Beginning" then click b
    end try
  end repeat
  delay 0.1
  set r to ""
  repeat with t in {"Play", "Metronome Click", "Count In"}
    try
      set r to r & (value of (first checkbox of cb whose title is t)) & ","
    on error
      set r to r & "x,"
    end try
  end repeat
  return r
end tell''' % CB, check=False)
    v = out.split(",")
    if len(v) < 3 or v[0] != "0":
        return False
    return all(x == "0" for x in v[1:3]) if strict else all(x in ("0", "x") for x in v[1:3])


def gb_playing(tries=4):
    """GarageBand's Play button is on. System Events now and then fails to
    find the window for a moment (seen 2026-12-24 at the end of a run), so
    a failed read is tried again."""
    for k in range(tries):
        out = osa('''tell application "System Events" to tell process "GarageBand"
  set cb to %s
  return value of (first checkbox of cb whose title is "Play")
end tell''' % CB, check=False).strip()
        if out in ("0", "1"):
            return out == "1"
        time.sleep(0.15)
    return False


def gb_stop(tries=4):
    """Stop GarageBand if it plays; True when it is stopped."""
    for k in range(tries):
        out = osa('''tell application "System Events" to tell process "GarageBand"
  set cb to %s
  set c to (first checkbox of cb whose title is "Play")
  if value of c is 1 then click c
  delay 0.1
  return value of c
end tell''' % CB, check=False).strip()
        if out == "0":
            return True
        time.sleep(0.15)
    return False


def gb_volume(v=None):
    """GarageBand's Master Volume slider: read it, or set it (0 to 1)."""
    act = "set value of s to %s" % v if v is not None else "return value of s"
    return osa('''tell application "System Events" to tell process "GarageBand"
  set cb to %s
  set s to (first slider of cb whose description is "Master Volume")
  %s
end tell''' % (CB, act))


def gb_warm_up(play):
    """GarageBand's first play after opening a project sounds about 100 ms
    later than the ones after it (calibrate, 2026-12-24): play a third of
    a second with the master volume at 0, then stop, rewind and put the
    volume back, in one script. True when it is stopped at the start."""
    vol = gb_volume()
    gb_volume(0)
    try:
        press(play)
        time.sleep(0.35)
    finally:
        out = osa('''tell application "System Events" to tell process "GarageBand"
  set cb to %s
  set c to (first checkbox of cb whose title is "Play")
  if value of c is 1 then click c
  repeat with b in buttons of cb
    try
      if value of attribute "AXTitle" of b is "Go to Beginning" then click b
    end try
  end repeat
  set value of (first slider of cb whose description is "Master Volume") to %s
  delay 0.1
  return value of c
end tell''' % (CB, vol), check=False)
    return out.strip() == "0"


def gb_close_state():
    """'prompt' (a save? prompt is up), 'gone' (no project window) or
    'busy'. Closing the last project brings up GarageBand's own Choose a
    Project window, so counting windows does not tell."""
    return osa('''tell application "System Events" to tell process "GarageBand"
  repeat with w in windows
    if exists button "Don't Save" of w then return "prompt"
    if exists button "Don’t Save" of w then return "prompt"
    if exists sheet 1 of w then return "prompt"
  end repeat
  if exists (first window whose name contains "Tracks") then return "busy"
  return "gone"
end tell''', check=False) or "gone"


def gb_close_all(timeout=10):
    """Close every GarageBand project window, answering 'save?' (its own
    small window, or a sheet) with the button that discards it."""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = osa('''tell application "System Events" to tell process "GarageBand"
  repeat with w in windows
    repeat with b in {"Don't Save", "Don’t Save", "Delete"}
      if exists button b of w then
        click button b of w
        return "answered"
      end if
      if exists sheet 1 of w then
        if exists button b of sheet 1 of w then
          click button b of sheet 1 of w
          return "answered"
        end if
      end if
    end repeat
  end repeat
  if exists (first window whose name contains "Tracks") then
    click (first button of (first window whose name contains "Tracks") whose subrole is "AXCloseButton")
    return "closing"
  end if
  return "none"
end tell''', check=False)
        if r == "none":
            return True
        # one click at a time: wait for the prompt to appear or the window to go before looking again
        t1 = time.time()
        while time.time() - t1 < 3 and gb_close_state() == "busy":
            time.sleep(0.05)
    return False


def gb_open(path, timeout=30):
    """Open the file in GarageBand and wait for its Tracks window."""
    subprocess.run(["open", "-a", GB, path], check=True)
    t0 = time.time()
    while time.time() - t0 < timeout:
        wins = [w for w in gb_windows() if "Tracks" in w]
        if wins:
            time.sleep(0.3)              # the regions drawn; gb_prepare retries until the controls answer
            return wins[0]
        time.sleep(0.1)
    raise RuntimeError("GarageBand did not open %s in %d s" % (path, timeout))


def _layout():
    """(screen width, height, menu bar height, where GarageBand ends): GarageBand
    on the left 55 %, Terminal on the rest."""
    b = osa('tell application "Finder" to get bounds of window of desktop', check=False)
    try:
        _, _, w, h = (int(x) for x in b.split(","))
    except ValueError:
        w, h = 1280, 832
    return w, h, 38, int(w * 0.55)


def arrange_terminal():
    """Terminal's front window (the one running this) on the right, before
    anything is drawn in it: resizing it later would move the text."""
    w, h, top, split = _layout()
    osa('''tell application "System Events" to tell process "Terminal"
  set position of window 1 to {%d, %d}
  set size of window 1 to {%d, %d}
end tell''' % (split, top, w - split, h - top), check=False)


def arrange():
    """GarageBand's Tracks window on the left, then GarageBand in front."""
    w, h, top, split = _layout()
    osa('''tell application "System Events" to tell process "GarageBand"
  set w to first window whose name contains "Tracks"
  set position of w to {0, %d}
  set size of w to {%d, %d}
end tell''' % (top, split, h - top), check=False)
    osa('tell application "GarageBand" to activate', check=False)


def check_permissions(need_mic=False):
    ok = True
    if not trusted():
        ok = False
        print("Accessibility: this app (Terminal) is not allowed yet. System Settings > Privacy & Security >\n"
              "  Accessibility: turn Terminal on (add it with + if it is not listed), then quit and reopen Terminal.")
    else:
        print("Accessibility: allowed")
    r = subprocess.run(["osascript", "-e", 'tell application "System Events" to get name of first process'],
                       capture_output=True, text=True)
    if r.returncode:
        ok = False
        print("Automation of System Events: not allowed (%s). Answer OK to the macOS question, or System Settings >\n"
              "  Privacy & Security > Automation > Terminal > System Events: on." % r.stderr.strip()[-60:])
    else:
        print("Automation of System Events: allowed")
    if need_mic:
        print("Microphone: calibrate asks for it on its first recording (System Settings > Privacy & Security >\n"
              "  Microphone > Terminal: on).")
    return ok


# ---------------------------------------------------------------- the screen (filmed)

class Screen:
    """The run's output in Terminal: plain lines, the progress bar redrawn
    on its own line, 'start: 3 2 1' on one line. Make the font large with
    View > Bigger for the film; nothing here depends on its size."""

    def __init__(self, out=sys.stdout):
        import shutil
        self.out = out
        self.cols = max(40, min(100, shutil.get_terminal_size((60, 30)).columns))
        self.last = 0.0
        self.counting = False

    def w(self, text=""):
        if self.counting:
            self.out.write("\n")
            self.counting = False
        self.out.write(text + "\n")
        self.out.flush()

    def progress(self, n, total, recent=None, force=False):
        now = time.time()
        if not force and now - self.last < 0.05:
            return
        self.last = now
        tail = "  %3d%%  %d/%d" % (n * 100 // total, n, total)
        width = max(10, self.cols - len(tail) - 3)
        full = n * width // total
        self.out.write("\r[" + "#" * full + "." * (width - full) + "]" + tail)
        self.out.flush()

    def end_progress(self):
        self.out.write("\n")
        self.out.flush()

    def countdown(self, n):
        self.out.write(("start: " if not self.counting else " ") + n)
        self.out.flush()
        self.counting = True

    def error(self, text):
        self.w("error: " + text)
        self.close()

    def close(self):
        if self.counting:
            self.w()


# ---------------------------------------------------------------- the chip

LANE_BUDGET = 28                 # request bytes of display traffic a transfer batch carries


class OledLane:
    """The SSD1306 on uio2/uio3, drawn by fw/i2c_master.s on one tile while
    the other tiles work: its bytes ride in the batches the rest of the run
    sends anyway (ops()), or go in batches of their own (flush()). A screen
    is eight lines of text (bench.py's 5x7 font, upper case, centred) and
    an optional bar on line 6; only the lines that changed are written."""

    def __init__(self, k):
        self.k, self.mask = k, 1 << k
        self.q, self.lv, self.status, self.writes = [], [0, 0, 0, 0], [], 0
        self.shown = [None] * 8

    @staticmethod
    def line_bytes(text):
        import bench
        text = text.upper()[:21]
        cols = [c for ch in text for c in bench.glyph_columns(ch) + [0]]
        x = max(0, (128 - len(cols)) // 2)
        return ([0] * x + cols + [0] * 128)[:128]

    @staticmethod
    def bar_bytes(frac, label=""):
        """A bar from x 4 to 94 (outline, filled up to frac) and the label
        right-aligned after it, on one line: one page write a step."""
        import bench
        out = [0] * 128
        a, b = 4, 94
        fill = a + int(round((b - a) * max(0.0, min(1.0, frac))))
        for x in range(a, b):
            out[x] = 0x7E if x < fill else 0x42      # filled, or the outline only
        out[a - 1] = out[b] = 0x7E
        cols = [c for ch in label for c in bench.glyph_columns(ch) + [0]]
        for i, c in enumerate(cols[-30:]):
            out[127 - len(cols[-30:]) + i] = c
        return out

    def assume(self, lines):
        """The display already shows these lines (the run before ended with
        them): screen() then writes only what differs."""
        self.shown = [self.line_bytes(t) for t in lines]

    def _page(self, p, data, before=None):
        """Write the columns of page p that differ from what it showed:
        runs of changed columns less than 12 apart are written as one."""
        import bench
        if before is None:
            runs = [(0, 127)]
        else:
            diff = [x for x in range(128) if data[x] != before[x]]
            runs = []
            for x in diff:
                if runs and x - runs[-1][1] < 12:
                    runs[-1] = (runs[-1][0], x)
                else:
                    runs.append((x, x))
        for a, b in runs:
            self.q += bench.i2c_write(bench.OLED_ADDR, [bench.CTRL_CMD, 0x21, a, b, 0x22, p, p])
            self.q += bench.i2c_write(bench.OLED_ADDR, [bench.CTRL_DATA] + data[a:b + 1])
            self.writes += 2

    def screen(self, lines, bar=None):
        """lines: eight strings; bar: None, or (0..1, label) for line 6."""
        for p in range(8):
            data = self.bar_bytes(*bar) if (p == 6 and bar is not None) else self.line_bytes(lines[p] if p < len(lines) else "")
            if data != self.shown[p]:
                self._page(p, data, self.shown[p])
                self.shown[p] = data

    def busy(self):
        return bool(self.q) or len(self.status) < self.writes

    def ops(self, budget):
        """[sel(k), the status read, an inbox write, the levels read], at
        most budget request bytes; [] when there is nothing to do."""
        if not self.busy():
            return []
        ops = [sel(self.mask)]
        if self.lv[1]:
            ops.append(("r", kh.R_OUTBOX0, self.lv[1]))
        room = budget - song.op_bytes(ops) - 8 - 4
        n = min(kh.FIFO_DEPTH - self.lv[0], len(self.q), room)
        if n > 0:
            ops.append(("w", kh.R_INBOX0, self.q[:n]))
        ops.append(("r", kh.R_LEVELS, 4))
        self._n = max(0, n)
        return ops if song.op_bytes(ops) <= budget else []

    def take(self, ops, res):
        del self.q[:self._n]
        self._n = 0
        for (op, reg, _), got in zip(ops, res):
            if op == "r" and reg == kh.R_OUTBOX0:
                self.status += got
            elif op == "r" and reg == kh.R_LEVELS:
                self.lv = list(got)

    async def flush(self, host, timeout=3.0):
        """Batches of its own until every byte is pushed and every write
        has its status. Returns True when every write was ACKed."""
        t0 = time.time()
        while self.busy() and time.time() - t0 < timeout:
            ops = self.ops(song.BATCH_MAX)
            if not ops:
                break
            self.take(ops, await host.batch(ops))
        return not self.busy() and not any(self.status)

    async def start(self, host, own, lines, bar=None, flush=False, assume=None):
        """Load fw/i2c_master.s on tile k (stopped first), give it uio2 and
        uio3 (own: the OWN list to write, its entries 2 and 3 set here),
        start thread 0, then draw the first screen with the display's
        initialisation in front."""
        import bench
        words, syms = program("i2c_master.s")
        own = list(own)
        own[2] = own[3] = self.mask
        await host.own(own)
        await host.coresel(self.mask)
        await host.stop()
        await host.write(kh.R_CTRL, [0x0C])          # timer, flags, LR, FIFOs of both threads
        await host.load_program(words)
        await host.set_pc(0, syms["i2c_init"])      # a soft reset keeps the PC of the program before
        await host.run(1)
        self.lv, self.status, self.writes, self.q = [0, 0, 0, 0], [], 1, []
        self.q += bench.i2c_write(bench.OLED_ADDR, [bench.CTRL_CMD] + bench.oled_init_cmds(64))
        self.shown = [None] * 8
        if assume is not None:
            self.assume(assume)
        self.screen(lines, bar)
        return await self.flush(host) if flush else True


def oled_lines(kind, n=0, total=0):
    """The display's screens: plain words, the bar on line 6 for 'send'."""
    return {
        "idle": ["", "", "", "KEYER", "", "", "", ""],
        "send": ["", "SENDING", "", "%d BYTES" % total, "", "", "", ""],
        "match": ["", "", "ALL BYTES MATCH", "", "%d BYTES" % n, "", "", ""],
        "playing": ["", "", "", "PLAYING", "", "", "", ""],
        "nothing": ["", "", "NOTHING RECEIVED", "", "0 / %d BYTES" % total, "", "", ""],
        "differ": ["", "", "BYTES DIFFER", "", "%d / %d BYTES" % (n, total), "", "", ""],
    }[kind]


async def oled_to_tile0(host, lane2, n):
    """After the transfer: tile 2 finishes its last screen and stops (the
    song is loaded on it next); tile 0, done sending, takes the display."""
    await lane2.flush(host)
    await host.batch([sel(0b100), ("w", kh.R_CTRL, [0])])
    lane0 = OledLane(0)
    ok = await lane0.start(host, [0b001] * kh.OWN_BYTES, oled_lines("match", n), flush=True)
    return lane0, ok


async def _sleep(s):
    time.sleep(s)                       # keyerhost.run_sync runs with no event loop


async def transfer(host, data, progress=None, clock=time.time, baud=BAUD, pause=_sleep, lane=None):
    """Tile 0 sends data on uo5, tile 1 receives it on ui7. Returns
    (received bytes, their framing errors, seconds, bytes sent).
    progress(received, total, last bytes), if given, after each read.
    clock and pause: the model's own time in tools/test_bench_garageband.py.
    lane: an OledLane on tile 2, which shows the progress meanwhile."""
    await host.reset()
    tx, _ = program("uart.s", BAUD=baud, TX=TX_PIN)
    rx, rsyms = program("uart.s", BAUD=baud, RX=RX_PIN)
    await host.coresel(0b001)
    await host.stop()
    await host.load_program(tx)
    await host.set_pc(0, rsyms["tx_init"])
    await host.coresel(0b010)
    await host.stop()
    await host.load_program(rx)
    await host.set_pc(1, rsyms["rx_init"])
    if lane is not None:                    # the display on tile 2: uio2, uio3 are its, the rest tile 0's
        await lane.start(host, [0b001] * kh.OWN_BYTES, oled_lines("send", 0, len(data)), (0.0, "0"),
                         assume=oled_lines("idle"))
    step = -1
    await host.coresel(0b001)
    await host.run(1)                       # TX first: uo5 high before the receiver looks
    await pause(0.005)
    await host.coresel(0b010)
    await host.run(2)
    def weight(bs):
        return sum(2 if b == 0xFF else 1 for b in bs)

    sent, raw, lv1 = 0, [], [0, 0, 0, 0]
    t0 = last = clock()
    before = 0
    while True:
        got, errs = uart_unmark(raw)
        if len(got) > before:
            before, last = len(got), clock()
        if progress:
            progress(min(len(got), len(data)), len(data), got[-12:])
        m = min(len(got), len(data))
        if lane is not None and not lane.busy() and m * 10 // len(data) > step:
            step = m * 10 // len(data)                # every 10 %: the count and the bar
            lane.screen(oled_lines("send", m, len(data)), (m / len(data), str(m)))
        now = clock()
        if len(got) >= len(data):
            break
        if len(got) - len(errs) == 0 and now - t0 > SILENT_S:
            break                                    # nothing framed: no line on ui7
        if len(errs) > 8 or now - last > STALL_S:
            break
        # bytes on their way (in tile 0's inbox, on the wire, in tile 1's outbox) never pass OUTBOX
        w = weight(data[len(got):sent])
        n = 0
        while sent + n < len(data) and n < 24 and w + weight([data[sent + n]]) <= OUTBOX:
            w += weight([data[sent + n]])
            n += 1
        k = lv1[3]
        ops = [sel(0b001), ("w", kh.R_INBOX0, data[sent:sent + n])] if n else []
        ops.append(sel(0b010))
        if k:
            ops.append(("r", kh.R_OUTBOX1, k))
        ops.append(("r", kh.R_LEVELS, 4))
        mine = len(ops)
        extra = lane.ops(LANE_BUDGET) if lane is not None else []
        res = await host.batch(ops + extra)
        if extra:
            lane.take(extra, res[mine:])
        res = res[:mine]
        sent += n
        if k:
            raw += res[-2]
        lv1 = res[-1]
    await host.batch([sel(0b011), ("w", kh.R_CTRL, [0])])
    got, errs = uart_unmark(raw)
    return got, errs, clock() - t0, sent


async def song_tile(host, plan):
    """Load fw/song.s on tile 2 and fill its inboxes; tile 2 owns the stick
    and the buzzer only."""
    own = [0b001] * kh.OWN_BYTES
    for i in OWN_SONG:
        own[i] = 0b100
    await host.own(own)
    await host.coresel(0b100)
    await host.stop()
    await host.write(kh.R_CTRL, [0x0C])          # tile 2 drew the display before: timer, flags, LR, FIFOs
    feed = song.SongFeed(host, plan, log=lambda *a, **k: None)
    await feed.load()
    _, ssyms = program("song.s")
    await host.set_pc(0, ssyms["t0_init"])       # load() sets thread 1's; thread 0's is the old program's
    await feed.prefill()
    return feed


async def lights_off(host):
    import bench
    await bench.run_on_chip(host, "melody.s", 0, bench.leds_stream(8, (0, 0, 0)), 1, clock_hz=CLK)


# ---------------------------------------------------------------- run

def offset():
    """(seconds the buzzer must start before GarageBand's key, its spread)."""
    try:
        with open(OFFSET) as f:
            o = json.load(f)
        return o["keyer_first_s"], o["spread_s"]
    except (OSError, KeyError, ValueError):
        return LEAD - 0.15, None        # not calibrated: song.s's lead less a typical key-to-sound delay


async def show(host, plan, keyer_first, log, play, scr=None, oled=None, n=0):
    """The countdown, the two starts, the song, the end. play: GarageBand's
    Play button, warmed up and at the beginning."""
    feed = await song_tile(host, plan)
    log("  (chip loaded)") if os.environ.get("BENCH_TIMES") else None
    # the first note sounds as the countdown ends: song.s plays its first
    # event LEAD after the start, so the chip starts LEAD before the end
    t_count = time.perf_counter()
    for i, s in enumerate(("3", "2", "1")):
        while time.perf_counter() < t_count + i:
            time.sleep(0.005)
        scr.countdown(s) if scr else log("  %s" % s)
    if oled is not None:
        while time.perf_counter() < t_count + 2.1:
            time.sleep(0.005)
        oled.screen(oled_lines("playing"))       # drawn now: no display traffic once the song runs
        await oled.flush(host, timeout=0.25)
    await host.coresel(0b100)
    t = t_count + 3.0 - LEAD
    t_keyer, t_key = (t, t + keyer_first) if keyer_first >= 0 else (t - keyer_first, t)
    keyed = {}

    def go():
        while time.perf_counter() < t_key:
            pass
        keyed["t"] = time.perf_counter()
        keyed["err"] = press(play)
        time.sleep(0.4)
        keyed["playing"] = gb_playing()

    th = threading.Thread(target=go)
    th.start()
    while time.perf_counter() < t_keyer:
        pass
    await host.batch([sel(0b100), ("w", kh.R_CTRL, [3])])
    feed.started()
    show.first_note = time.time() + LEAD - T0[0]
    if scr:
        scr.w("playing")
    else:
        log("  playing: GarageBand plays the file that arrived; the buzzer plays live from the chip")
    gb_ok = None
    while not feed.finished():
        await feed.step()
        if feed.gave_up():
            break
        if gb_ok is None and "playing" in keyed:
            gb_ok = keyed["playing"]
            if not gb_ok:
                (scr.error("garageband did not start") if scr else
                 log("  GarageBand did not start (AXPress %s): stopping." % keyed["err"]))
                break
    th.join()
    show.gb_ok = keyed.get("playing", False)
    gb_stop()
    await host.batch([sel(0b100), ("w", kh.R_CTRL, [0])])
    if oled is not None:
        oled.screen(oled_lines("idle"))           # ready for the next run
        show.oled_ok = await oled.flush(host)
    await host.batch([sel(0b111), ("w", kh.R_CTRL, [0])])
    await host.coresel(0b100)                    # tile 2 owns the stick
    await lights_off(host)
    return feed.flags


T0 = [0.0]


def run(a):
    """Every run, whatever its end, leaves one `end` line in runs.log (the
    take, the exit code and the last error shown)."""
    T0[0] = time.time()
    os.makedirs(OUT, exist_ok=True)
    started = time.strftime("%Y%m%d_%H%M%S")
    end = {"code": None, "why": ""}
    try:
        end["code"] = _run_screen(a, end)
        return end["code"]
    except BaseException as e:
        end["why"] = "%s: %s" % (type(e).__name__, e)
        raise
    finally:
        with open(os.path.join(OUT, "runs.log"), "a") as f:
            f.write("%s end take %s exit %s%s\n" % (started, getattr(a, "take", "") or "-", end["code"],
                                                    " (%s)" % end["why"] if end["why"] else ""))


def _run_screen(a, end):
    timed = bool(os.environ.get("BENCH_TIMES"))
    log = print
    if timed:
        def log(*x, **k):
            print("[%5.2f]" % (time.time() - T0[0]), *x, **k)
    if not trusted():
        check_permissions()
        return 2
    if not timed:
        arrange_terminal()
    scr = None if timed else Screen()
    if scr:
        error = scr.error

        def kept(text):
            end["why"] = text
            return error(text)
        scr.error = kept
    try:
        return _run(a, log, scr, timed)
    finally:
        if scr:
            scr.close()


def _run(a, log, scr, timed):
    def note(text):
        if timed:
            log("  (%s)" % text)

    with open(a.song, "rb") as f:
        data = list(f.read())
    song.set_clock(CLK)
    plan = song.plan_file(a.song, octaves="auto")
    keyer_first, spread = offset()
    host = kh.KeyerHost(kh.open_serial(a.serial or port(), CLK), poll_limit=200000)
    if scr:
        scr.w("keyer: sending %s (%d bytes)" % (os.path.basename(a.song), len(data)))
        scr.w("tile 0 uo5 -> tile 1 ui7 at %d baud" % BAUD)
        scr.progress(0, len(data), force=True)
        progress = scr.progress
    else:
        log("Keyer sends the song file from one core to another over a wire (uo5 -> jumper -> ui7).")
        progress = None
    lane2 = OledLane(2)
    got, errs, secs, sent = kh.run_sync(transfer(host, data, progress, lane=lane2))
    good = len(got) - len(errs)
    if scr:
        scr.progress(min(len(got), len(data)) if good else 0, len(data), force=True)
        scr.end_progress()
    else:
        log("  bytes sent %d, bytes received %d, in %.1f s" % (sent, len(got) if good else 0, secs))
    if good == 0:
        lane2.screen(oled_lines("nothing", total=len(data)))
        kh.run_sync(lane2.flush(host))
        if scr:
            scr.error("nothing received on ui7 (0/%d bytes)" % len(data))
            scr.w("not starting garageband")
        else:
            log("Nothing arrived on ui7: no byte was received. GarageBand is not started.")
        return 1
    same = got == data and not errs
    if not same:
        first = next((i for i, (x, y) in enumerate(zip(got, data)) if x != y), min(len(got), len(data)))
        lane2.screen(oled_lines("differ", len(got), len(data)))
        kh.run_sync(lane2.flush(host))
        if scr:
            scr.error("received %d/%d bytes, %d bad frames" % (len(got), len(data), len(errs)))
            scr.w("first difference at byte %d" % first)
            scr.w("not starting garageband")
        else:
            log("Not the same: %d of %d bytes received, %d with a framing error, the first difference at byte %d. "
                "Stopping; GarageBand is not started." % (len(got), len(data), len(errs), first))
        return 1
    stamp = time.strftime("%Y%m%d_%H%M%S")
    path = os.path.join(OUT, "received_%s.mid" % stamp)
    with open(path, "wb") as f:
        f.write(bytes(got))
    if scr:
        scr.w("received %d/%d bytes in %.1f s, all match" % (len(got), len(data), secs))
        scr.w("saved %s" % os.path.basename(path))
        scr.w("garageband: opening the received file")
    else:
        log("  match: all %d bytes arrived and are the same. Saved only what arrived: %s"
            % (len(got), os.path.relpath(path, ROOT)))
    handover = {}

    def oled_job():                              # the serial link is free while GarageBand opens
        try:
            handover["lane"], handover["ok"] = kh.run_sync(oled_to_tile0(host, lane2, len(got)))
        except Exception as e:                   # the display is not worth the run
            handover["error"] = e

    oled_thread = threading.Thread(target=oled_job)
    oled_thread.start()
    note("closing the old project")
    if not gb_close_all():
        return (scr.error("garageband would not close its open project") if scr else
                log("GarageBand would not close its open project: stopping.")) or 1
    gb_open(path)
    note("opened")
    t, ready = time.time(), gb_prepare(strict=True)
    while not ready and time.time() - t < 3:
        time.sleep(0.2)
        ready = gb_prepare(strict=True)
    if not ready:
        return (scr.error("garageband not ready") if scr else
                log("GarageBand would not stop, rewind and turn its metronome off: stopping.")) or 1
    note("prepared")
    play = gb_play_button(gb_pid())
    if not gb_warm_up(play):                     # at full width: the volume slider shows
        return (scr.error("garageband not ready after its warm-up") if scr else
                log("GarageBand would not stop and rewind after its warm-up: stopping.")) or 1
    note("warmed up")
    arrange()
    play = gb_play_button(gb_pid())              # again: resizing the window rebuilds the control bar
    if scr:
        scr.w("garageband: ready")
    else:
        log("GarageBand opened the received file (%s). Starting together:" % os.path.basename(path))
    oled_thread.join()
    note("display on tile 0: %s" % handover)
    flags = kh.run_sync(show(host, plan, keyer_first, log, play, scr, handover.get("lane"), len(got)))
    late = {t: [hex(x) for x in fl if x] for t, fl in flags.items()}
    if not show.gb_ok:
        with open(os.path.join(OUT, "runs.log"), "a") as f:
            f.write("%s GarageBand did not start\n" % stamp)
        return 1
    with open(os.path.join(OUT, "runs.log"), "a") as f:
        f.write("%s sent %d received %d same %s secs %.2f keyer_first %.3f first_note %.1f s flags %s\n"
                % (stamp, sent, len(got), same, secs, keyer_first, show.first_note, late))
    if scr:
        if any(late.values()):
            scr.w("done, late notes: %s" % late)
        else:
            scr.w("done")
    else:
        log("Done: %d bytes over the wire, GarageBand played them, the buzzer played live%s."
            % (len(got), "" if not any(late.values()) else " (late: %s)" % late))
    return 0 if not any(late.values()) else 1


# ---------------------------------------------------------------- calibrate

def onsets(path, windows, frame=0.001, frac=0.3):
    """In each (t0, t1) window: the first time the level reaches frac of
    the window's loudest frame (None if that is no louder than 6 times
    the quietest stretch, i.e. nothing sounded)."""
    import array
    with wave.open(path) as w:
        sr, n = w.getframerate(), w.getnframes()
        s = array.array("h", w.readframes(n))
    hop = int(sr * frame)
    env = [max(abs(x) for x in s[i:i + hop]) for i in range(0, len(s) - hop, hop)]
    out = []
    for t0, t1 in windows:
        seg = env[int(t0 / frame):int(t1 / frame)]
        if not seg:
            out.append(None)
            continue
        peak = max(seg)
        floor = sorted(seg)[len(seg) // 10] + 20
        if peak < 6 * floor:
            out.append(None)
            continue
        i = next(i for i, e in enumerate(seg) if e >= frac * peak)
        out.append(t0 + i * frame)
    return out


def calibrate(a):
    os.makedirs(OUT, exist_ok=True)
    if not trusted():
        check_permissions(True)
        return 2
    song.set_clock(CLK)
    plan = song.plan_file(a.song, octaves="auto", seconds=0.15)       # the buzzer's first note alone
    host = kh.KeyerHost(kh.open_serial(a.serial or port(), CLK), poll_limit=200000)
    gb_close_all()
    gb_open(a.song)
    pid = gb_pid()
    osa('tell application "GarageBand" to activate', check=False)
    play = gb_play_button(pid)
    gb_warm_up(play)
    diffs = []
    for i in range(a.tries):
        if not gb_prepare():
            print("  try %d: GarageBand would not stop and rewind" % (i + 1))
            continue
        wav = os.path.join(OUT, "cal_%d.wav" % i)
        rec = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "avfoundation",
                                "-i", ":0", "-t", "6", "-ac", "1", "-ar", "48000", wav])
        time.sleep(1.5)
        kh.run_sync(_cal_keyer(host, plan))           # load, then t_k at the CTRL write
        t_k = _cal_keyer.t
        while time.perf_counter() < t_k + 2.0:
            pass
        t_g = time.perf_counter()
        press(play)
        time.sleep(0.8)
        started = gb_playing()
        gb_stop()
        rec.wait()
        if not started:
            print("  try %d: GarageBand did not start on its Play button" % (i + 1))
            continue
        # the recording's own start is not known: only differences are used
        b = onsets(wav, [(1.5, 3.0)])[0]          # the buzzer: about 2.0 s in
        on = [b, None if b is None else onsets(wav, [(b + 0.8, 5.9)])[0]]   # GarageBand: 1.5 s later
        if None in on:
            print("  try %d: did not hear %s" % (i + 1, "the buzzer" if on[0] is None else "GarageBand"))
            continue
        d = (on[1] - on[0]) - (t_g - t_k)             # GarageBand's key-to-sound less the chip's start-to-sound
        diffs.append(d)
        print("  try %d: GarageBand sounds %.1f ms later after its key than the buzzer after its start" % (i + 1, d * 1e3))
    if len(diffs) < 2:
        print("calibration failed: too few tries heard")
        return 1
    # the buzzer's first note is LEAD after its start; GarageBand's first note is at 0 of the song
    keyer_first = -statistics.mean(diffs)
    spread = statistics.pstdev(diffs)
    with open(OFFSET, "w") as f:
        json.dump({"keyer_first_s": keyer_first, "spread_s": spread, "diffs_s": diffs,
                   "max_minus_min_s": max(diffs) - min(diffs), "when": time.strftime("%F %T")}, f, indent=1)
    print("offset: the chip starts %.1f ms %s GarageBand's key; spread %.1f ms (sd), %.1f ms max-min, %d tries"
          % (abs(keyer_first) * 1e3, "before" if keyer_first > 0 else "after", spread * 1e3,
             (max(diffs) - min(diffs)) * 1e3, len(diffs)))
    return 0


async def _cal_keyer(host, plan):
    await host.reset()
    feed = await song_tile(host, plan)
    _cal_keyer.t = time.perf_counter()
    await host.batch([sel(0b100), ("w", kh.R_CTRL, [3])])
    feed.started()
    while not feed.finished():
        await feed.step()
        if feed.gave_up():
            break
    await host.batch([sel(0b111), ("w", kh.R_CTRL, [0])])


def ready(a):
    """The display's idle screen (KEYER), drawn whole: after the board was
    powered or loaded, before the first run (a run then writes only the
    lines that change)."""
    host = kh.KeyerHost(kh.open_serial(a.serial or port(), CLK), poll_limit=200000)

    async def go():
        await host.reset()
        lane = OledLane(0)
        ok = await lane.start(host, [0b001] * kh.OWN_BYTES, oled_lines("idle"), flush=True)
        await host.batch([sel(0b001), ("w", kh.R_CTRL, [0])])
        return ok
    ok = kh.run_sync(go())
    print("display: KEYER" if ok else "display: no ACK (check SCL on J4-7, SDA on J4-8)")
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("run", "calibrate", "check", "ready"))
    ap.add_argument("--serial")
    ap.add_argument("--song", default=SONG)
    ap.add_argument("--tries", type=int, default=5)
    ap.add_argument("--take", default="", help="practice, film or not-filmed: kept in runs.log")
    a = ap.parse_args(argv)
    if a.cmd == "ready":
        return ready(a)
    if a.cmd == "check":
        return 0 if check_permissions(True) else 1
    if a.cmd == "calibrate":
        return calibrate(a)
    return run(a)


if __name__ == "__main__":
    sys.exit(main())
