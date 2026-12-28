#!/usr/bin/env python3
"""The bench evening's runs (BENCH.md section 8), one short command each.

    bench ready            load keyer.fs, check it (tiles 3), the display's KEYER
    bench lines            every AD3 wire on its pin (tools/bench_lines.py)
    bench validate         8.5-lin, 8.5-midi, 8.5-song, 8.5-delay, 8.8, 8.11 and 8.6,
                           back to back (a fail is kept, the next runs)
    bench sweep            the protocol sweep (8.10): 60 protocols, each against its prediction
    bench 8.2              the OLED's fastest I2C clock (you answer y/n)
    bench 8.3              the WS2812 stick's timing margin (you answer y/n)
    bench 8.4              capture and replay of the OLED's start-up
    bench 8.5-lin          fault injection, lin (predicted caught)
    bench 8.5-midi         fault injection, midi (predicted silent)
    bench 8.5-live         the lin run 20 times for the WaveForms window
    bench 8.5-led          the LED version, one clean and one flipped frame (wire L1 first)
    bench 8.5-led-film     the LED version, 12 frames for the film
    bench 8.5-song         the MIDI version: your melody, one note changed
    bench 8.5-delay        the MIDI version: the delay through the crossbar
    bench 8.6              ir_rc6, tdm_audio, wiegand, flexray, sle44xx
    bench 8.7              the GarageBand shot (tools/bench_garageband.py run)
    bench 8.8              three cores at once, with your melody
    bench 8.11             the OLED, the stick and the buzzer from three tiles
    bench 8.10             the same sweep under its section number

A second word marks the take: `bench 8.4 practice` or `bench 8.4 film`. It
goes into the log's name and first line, not on the screen.

The top of the screen shows what is being tested, the
date and time, the build, the result, and every result so far; the run's
own lines scroll below. Every log line carries its wall-clock time, and the
files a run writes under captures/ and bench_results/ are linked into a
folder of its own next to its log, so a run made again keeps both.

Each command checks what it needs first (the Dock, the build, the AD3's
workspaces), runs the steps of its section with their output, keeps all of
it in captures/bench_1225/RUN_TIME.log, and ends with one line: `8.4 pass`
or `8.4 fail: ...`. Paths are printed from the repo's top folder. `bench
8.12` (the USB keyboard) loads the USB build itself and asks for each step.
"""

import fcntl
import glob
import hashlib
import json
import os
import pty
import re
import select
import shutil
import struct
import subprocess
import sys
import termios
import time
import tty

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
PY = os.path.join(ROOT, ".venv", "bin", "python")
LOGS = os.path.join(ROOT, "captures", "bench_1225")
WF = os.path.join(ROOT, "tools", "wf")
SONG = "captures/song/final2_45.mid"          # Ahan's own melody, the first 45 s (final2.0.mid)
HOME = os.path.expanduser("~")

# the bitstreams these runs are recorded against (BENCH 8.0 and 8.9)
BUILDS = {
    "keyer.fs": ("0af7fb92ca1608f9d1bb54f789fb1ad9f2dd5843416ac12026be6fce256b2e6d", "keyer-s5-97-g24b0e02 N=3"),
    "keyer_usb.fs": ("829d8499d1779735f24c9cc4db7d573becf11b3a3243b7920901cf18bbcd7362", "328f8e0 N=3 USB=1"),
    # the core at 60 MHz from the FPGA's PLL (build.sh MHZ=60), built 2026-12-26 from keyer-s5-178-g271035c
    "keyer_60.fs": ("f32508ba462a40c40ce13c6623ee911f520b6401226022215d2c4867d79f05eb", "keyer-s5-178-g271035c N=3 MHZ=60"),
}
WORKSPACES = {
    "catalogue": "keyer_catalogue.dwf3work",       # 8.1, after W15: DIO 0 to 15, Record
    "fast": "keyer_catalogue_fast.dwf3work",       # 8.6 step 2: 100 MHz, 32 Ki, DIO 6 falling, 5 us before
    "stick": "keyer_stick.dwf3work",               # 8.11 step 1: 25 MHz, DIO 2 rising, 10 us before
    "marathon10": "keyer_marathon_10m.dwf3work",   # 8.10: 10 MHz, DIO 6 falling, 100 us before
    "rx": "keyer_rx.dwf3work",                     # 8.15: the catalogue's, and Patterns on DIO 9, 10, 13, 14, 15
}


TITLES = {
    "ready": "load and check the build",
    "lines": "every AD3 wire on its pin",
    "8.2": "OLED: fastest I2C clock",
    "8.3": "WS2812: timing margin",
    "8.4": "capture and replay",
    "8.5-lin": "fault injection: LIN",
    "8.5-midi": "fault injection: MIDI",
    "8.5-live": "fault injection: LIN, live",
    "8.5-led": "fault injection: WS2812",
    "8.5-led-film": "fault injection: WS2812",
    "8.5-song": "one MIDI note flipped",
    "8.5-delay": "delay through the crossbar",
    "8.6": "five protocols on the FPGA",
    "8.7": "song file over a wire",
    "8.8": "three cores at once",
    "8.11": "3 devices from 3 tiles",
    "8.10": "the protocol sweep", "sweep": "60 protocols, each against its prediction",
    "8.12": "USB keyboard on the Mac",
    "8.13": "60 MHz build: one 10BASE-T frame, recorded on TX+",
    "8.14": "the display at I2C Fast-mode, rate measured",
    "8.15": "receive sweep, the AD3 as the sender",
    "8.16": "10BASE-T into a real port: the dock's link and tcpdump on the Mac",
    "8.17": "10BASE-T link pulses: the interval, and the lines between two pulses",
}
SUITE1, SUITE2 = "hardware validation", "protocol sweep"     # what the screen and the display call the two runs
# the seven filmed on 2026-12-25. 8.2 and 8.3 (answered by eye) are not in it and were not run
VIDEO1 = ["8.5-lin", "8.5-midi", "8.5-song", "8.5-delay", "8.8", "8.11", "8.6"]
OLED = {   # the display's words for each run (bench.py's font: A-Z 0-9 . : / - +)
    "8.2": "OLED I2C CLOCK", "8.3": "WS2812 TIMING", "8.5-lin": "FAULT: LIN",
    "8.5-midi": "FAULT: MIDI", "8.5-song": "MIDI NOTE FLIP", "8.5-delay": "CROSSBAR DELAY",
    "8.8": "THREE CORES", "8.11": "3 DEVICES 3 TILES", "8.6": "FIVE PROTOCOLS",
}
KEEP = ["captures/wf", "captures/bench", "captures/song", "bench_results"]   # a run's files, linked next to its log


class Fail(Exception):
    pass


def stamp():
    return time.strftime("%H:%M:%S")


class TimedLog:
    """The log file: every line starts with its wall-clock time."""

    def __init__(self, path):
        self.f = open(path, "w")
        self.bol = True

    def write(self, text):
        for part in re.split(r"(\n)", text):
            if not part:
                continue
            if self.bol and part != "\n":
                self.f.write("[%s] " % stamp())
            self.f.write(part)
            self.bol = part == "\n"

    def flush(self):
        self.f.flush()

    def close(self):
        if not self.bol:
            self.f.write("\n")
        self.f.close()


class Panel:
    """The top rows of the terminal, plain text: what is tested and its
    state, the date, time and build, then every result so far. Rows below
    scroll with the run's output. Drawn again each second while a run
    prints nothing midway through an escape sequence."""

    TOP = 5

    def __init__(self, build, label="", out=sys.stdout):
        self.build, self.label, self.out = build, label, out
        self.results = []                # (run, "pass" or "fail")
        self.title, self.state, self.where = "", "", ""
        self.cols, self.rows = shutil.get_terminal_size((80, 24))
        self.last = 0
        out.write("\033[2J\033[%d;%dr\033[%d;1H" % (self.TOP + 1, self.rows, self.TOP + 1))
        out.flush()

    def begin(self, run, where=""):
        self.title = "%s  %s" % (run, TITLES.get(run, ""))
        self.state, self.where = "running", where
        self.draw()

    def end(self, run, ok):
        self.results.append((run, "pass" if ok else "FAIL"))
        self.state = "pass" if ok else "FAIL"
        self.draw()

    def draw(self):
        left = ("%s   %s" % (self.where, self.title) if self.where else self.title)
        left = left[:self.cols - len(self.state) - 2]
        head = left + " " * max(2, self.cols - len(left) - len(self.state)) + self.state
        when = ("%s   %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), self.build))[:self.cols]
        res = "  ".join("%s %s" % r for r in self.results)
        res1, res2 = res[:self.cols], res[self.cols:2 * self.cols]
        w = self.out.write
        w("\0337")
        for row, text in ((1, head), (2, when), (3, res1), (4, res2), (5, "-" * self.cols)):
            w("\033[%d;1H\033#5\033[2K%s" % (row, text))
        w("\0338")
        self.out.flush()
        self.last = time.time()

    def tick(self):
        if time.time() - self.last >= 1:
            self.draw()

    def close(self):
        """The rows below keep scrolling under the panel after the command
        ends (the shell's prompt too), so the last results stay on the
        film; the next command draws its own."""
        self.draw()
        self.out.write("\033[%d;1H" % self.rows)
        self.out.flush()


PANEL = [None]


def shown(text):
    """Paths as the film shows them: from the repo's top folder."""
    return text.replace(ROOT + "/", "").replace(ROOT, ".").replace(HOME, "~")


KEEP_COPY_BELOW = 64_000_000     # bytes: smaller files are copied, recordings linked


class Run:
    def __init__(self, name, take=""):
        self.name = name
        self.quiet = False                 # True: the screen is the run's own (8.7), this only logs
        self.take = take
        os.makedirs(LOGS, exist_ok=True)
        self.path = os.path.join(LOGS, "%s_%s%s.log" % (name.replace(".", "_"), time.strftime("%Y%m%d_%H%M%S"),
                                                        "_" + take if take else ""))
        self.log = TimedLog(self.path)
        self.log.write("take: %s\n" % (take or "not filmed"))
        self.log.write("build: %s\n" % BUILDS["keyer.fs"][1])
        self.t0 = time.time()
        self.video = ""
        self.notes = []
        self.build = ""                    # a run on another bitstream than keyer.fs names it here

    def say(self, text=""):
        if not self.quiet:
            print(text, flush=True)
        self.log.write(text + "\n")
        self.log.flush()

    def step(self, text):
        self.say()
        self.say(text)

    def sh(self, *argv, env=None):
        """Run a command on a pseudo-terminal (its prompts and progress
        lines work as in a plain terminal), its output shown and kept.
        Returns (exit status, output)."""
        argv = [PY if a == "python" else a for a in argv]
        self.log.write("$ %s\n" % shown(" ".join(argv)))
        out = []

        def read(data):
            text = shown(data.decode("utf-8", "replace"))
            out.append(text)
            self.log.write(text.replace("\r\n", "\n"))
            self.log.flush()
            return text.encode()
        old = dict(os.environ)
        os.environ.update(env or {})
        try:
            os.chdir(ROOT)
            status = spawn(argv, read)
        finally:
            os.environ.clear()
            os.environ.update(old)
        code = os.waitstatus_to_exitcode(status)
        return code, "".join(out).replace("\r\n", "\n")

    def keep(self):
        """Copy or link every file the run wrote under KEEP into a folder next to
        its log (a later run overwrites captures/wf/NAME.csv; this copy
        stays). Returns how many."""
        n = 0
        folder = self.path[:-4]
        for top in KEEP:
            for d, _, files in os.walk(os.path.join(ROOT, top)):
                for fn in files:
                    src = os.path.join(d, fn)
                    try:
                        if os.path.getmtime(src) < self.t0 - 1:
                            continue
                    except OSError:
                        continue
                    dst = os.path.join(folder, os.path.relpath(src, ROOT))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    # A small file is copied: tools rewrite theirs in place (same
                    # inode), so a hard link would change with the next run (FB-047).
                    # A recording is linked: WaveForms writes each export as a new file.
                    try:
                        if os.path.getsize(src) < KEEP_COPY_BELOW:
                            shutil.copy2(src, dst)
                        else:
                            os.link(src, dst)
                    except OSError:
                        shutil.copy2(src, dst)
                    n += 1
        return n

    def ask(self, question):
        while True:
            a = input(question + " [y/n] ").strip().lower()
            if a in ("y", "n"):
                self.log.write("%s [y/n] %s\n" % (question, a))
                return a == "y"

    def wait_enter(self, text):
        input(text + " (Enter) ")
        self.log.write(text + " (Enter)\n")

    def end(self, ok, why=""):
        for n in self.notes:
            self.say(n)
        kept = self.keep()
        if kept:
            self.say("kept: %d files in %s/" % (kept, shown(self.path[:-4])))
        self.say()
        self.say("%s %s%s" % (self.name, "pass" if ok else "fail", "" if ok or not why else ": " + why))
        self.say("log: %s" % shown(self.path))
        self.log.close()
        self.entry = dict(run=self.name, take=self.take, video=self.video,
                          start=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.t0)),
                          end=time.strftime("%Y-%m-%d %H:%M:%S"), result="pass" if ok else "fail",
                          why="" if ok else why, notes=list(self.notes),
                          log=os.path.relpath(self.path, ROOT))
        if self.build:
            self.entry["build"] = self.build
        try:
            import bench_record
            if LOGS == bench_record.LOGS:           # the tests write elsewhere
                bench_record.add(self.entry)
        except Exception:  # noqa: BLE001
            pass
        return 0 if ok else 1


def spawn(argv, read):
    """pty.spawn (read(bytes) gives the bytes to show), but the panel is drawn again each second while the child
    runs (its time is the wall clock), and only between whole escape
    sequences of the child's output."""
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execvp(argv[0], argv)
        finally:
            os._exit(127)
    cols, rows = shutil.get_terminal_size((80, 24))
    if PANEL[0]:
        rows = max(5, rows - Panel.TOP)
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
    except OSError:
        pass
    raw = os.isatty(0)
    mode = termios.tcgetattr(0) if raw else None
    if raw:
        tty.setraw(0)
    fds, safe = [fd] + ([0] if raw else []), True
    try:
        while True:
            r, _, _ = select.select(fds, [], [], 0.5)
            if fd in r:
                try:
                    data = os.read(fd, 4096)
                except OSError:
                    data = b""
                if not data:
                    break
                data = read(data)
                os.write(1, data)
                tail = data[-24:]
                safe = b"\033" not in tail or re.search(rb"\033(\[[0-9;?]*[A-Za-z]|[78#][0-9]?|[()][A-Z0-9])[^\033]*$", tail) is not None
            if 0 in r:
                d = os.read(0, 1024)
                if d:
                    os.write(fd, d)
                else:
                    fds.remove(0)
            if PANEL[0] and safe:
                PANEL[0].tick()
    finally:
        if raw:
            termios.tcsetattr(0, termios.TCSAFLUSH, mode)
    _, status = os.waitpid(pid, 0)
    return status


def status(lines, color=None):
    """The OLED and the stick between runs (tools/bench_status.py); never
    stops a video."""
    try:
        import bench_status
        return bench_status.draw(port(), lines, color)
    except Exception as e:  # noqa: BLE001
        return "status: not shown (%s)" % e


# ---------------------------------------------------------------- what a run needs

def port():
    p = sorted(glob.glob("/dev/cu.usbserial-*1"))
    if not p:
        raise Fail("the Dock is not connected (no /dev/cu.usbserial-...1): plug in its USB-C cable")
    return p[0]


def build(fs="keyer.fs"):
    path = os.path.join(ROOT, "fpga", "tangprimer25k", "build", fs)
    want, name = BUILDS[fs]
    if not os.path.exists(path):
        raise Fail("no %s: build it first (BENCH 8.0)" % fs)
    with open(path, "rb") as f:
        if hashlib.sha256(f.read()).hexdigest() != want:
            raise Fail("%s is not the bitstream recorded in BENCH 8.9 (%s)" % (fs, name))
    return name


def workspaces(*keys):
    missing = [WORKSPACES[k] for k in keys if not os.path.exists(os.path.join(WF, WORKSPACES[k]))]
    if missing:
        raise Fail("WaveForms workspace missing: %s (save it first, BENCH 8.1 and 8.6)" % ", ".join(missing))


def waveforms_closed():
    if subprocess.run(["pgrep", "-x", "WaveForms"], capture_output=True).returncode == 0:
        raise Fail("WaveForms is open: quit it first (the recordings use the AD3 themselves)")


def board(r):
    """The Dock answers, with three tiles."""
    code, out = r.sh("python", "tools/keyerhost.py", "--serial", port(), "mcid")
    if code or "tiles 3" not in out:
        raise Fail("the board does not answer with 3 tiles: run `bench ready`")


def capture(r, name, seconds, rate, workspace=None):
    """The AD3 records in the background (tools/wf_capture.sh); returns
    the process. The run waits 8 s before starting the board."""
    env = dict(os.environ)
    if workspace:
        env["KEYER_WF_WORKSPACE"] = os.path.join(WF, WORKSPACES[workspace])
    logf = open(os.path.join(LOGS, "%s_capture.log" % name), "w")
    p = subprocess.Popen(["bash", "tools/wf_capture.sh", name, str(seconds), str(rate)], cwd=ROOT,
                         stdout=logf, stderr=subprocess.STDOUT, env=env)
    r.say("AD3: recording %s, %d s at %s" % (name, seconds, rate_text(rate)))
    time.sleep(8)
    return p


def rate_text(hz):
    hz = float(hz)
    return "%g MHz" % (hz / 1e6) if hz >= 1e6 else "%g kHz" % (hz / 1e3)


def finish_capture(r, p, name):
    code = p.wait()
    csv = os.path.join(ROOT, "captures", "wf", name + ".csv")
    if code or not os.path.exists(csv):
        raise Fail("the AD3 recording %s failed (captures/bench_1225/%s_capture.log)" % (name, name))
    r.say("AD3: %s saved" % shown(csv))


# ---------------------------------------------------------------- the runs

def run_ready(r):
    name = build()
    r.step("loading keyer.fs (%s)" % name)
    code, _ = r.sh("openFPGALoader", "-b", "tangprimer25k", "fpga/tangprimer25k/build/keyer.fs")
    if code:
        raise Fail("openFPGALoader could not load the board: reseat the Dock's USB-C cable")
    time.sleep(1)
    board(r)
    code, out = r.sh("python", "tools/bench_garageband.py", "ready")
    if code:
        raise Fail("the display did not ACK: check SCL (J4-7) and SDA (J4-8)")
    return True, ""


def run_lines(r):
    build()
    waveforms_closed()
    workspaces("catalogue")
    board(r)
    code, _ = r.sh("python", "tools/bench_lines.py", "--serial", port())
    return code == 0, "a wire is not on its pin: the FAIL lines say which"


def sweep_summary(path):
    with open(os.path.join(ROOT, "captures", "bench", path)) as f:
        res = json.load(f)["results"]
    rows = [x for x in res if "seen" in x]
    good = [x for x in rows if x["seen"]]
    bad = [x for x in rows if not x["seen"]]
    return good, bad


def run_8_2(r):
    b = build()
    board(r)
    code, _ = r.sh("python", "tools/bench_rates.py", "--serial", port(), "--clock", "50e6", "--build", b, "oled")
    if code:
        return False, "bench_rates stopped"
    good, bad = sweep_summary("oled_rate.json")
    r.notes.append("last step shown: %s" % ("%d kHz (step %d)" % (good[-1]["khz"], good[-1]["step"]) if good else "none"))
    r.notes.append("first step not shown: %s" % ("%d kHz (step %d)" % (bad[0]["khz"], bad[0]["step"]) if bad else "none, every step shown"))
    # QA F16: the slowest rate is the bench's own check; a display that shows nothing is a fail
    if not (good and good[0]["step"] == 0):
        return False, "the first step (the slowest rate) was not shown: the display or its wires, not a rate limit"
    return True, ""


def run_8_3(r):
    b = build()
    board(r)
    code, _ = r.sh("python", "tools/bench_rates.py", "--serial", port(), "--clock", "50e6", "--build", b, "ws")
    if code:
        return False, "bench_rates stopped"
    good, bad = sweep_summary("ws_margin.json")
    for sw in sorted({x["sweep"] for x in good + bad}):
        g = [x for x in good if x["sweep"] == sw]
        n = [x for x in bad if x["sweep"] == sw]
        r.notes.append("%s: last good T0H %s ns T1H %s ns; first wrong %s" % (
            sw, g[-1]["t0h_ns"] if g else "-", g[-1]["t1h_ns"] if g else "-",
            "T0H %s ns T1H %s ns" % (n[0]["t0h_ns"], n[0]["t1h_ns"]) if n else "none"))
    # QA F16: each sweep starts at the nominal timing; a stick that shows it wrong is a fail
    with open(os.path.join(ROOT, "captures", "bench", "ws_margin.json")) as f:
        rows = [x for x in json.load(f)["results"] if "seen" in x]
    first = {}
    for x in rows:                      # the file's own order: the first step of each sweep
        first.setdefault(x["sweep"], x)
    off = [sw for sw, x in sorted(first.items()) if not x["seen"]]
    if not first or off:
        return False, "the first step (nominal timing) was not seen right%s: the stick or its wires, not a margin" % (
            " in " + ", ".join(off) if off else "")
    return True, ""


# 8.4's AD3 recordings are 70 s long (the record of 106 writes takes 35 s on the bench) and start up
# to 8 s before the board does: a step that takes longer than AD3_COVERS is not all in its recording,
# and is failed for that, not for what sigrok then reads.
AD3_SECONDS = 70
AD3_COVERS = AD3_SECONDS - 8


def loaded(r):
    """The Dock answers with three tiles; if it does not (it has just been
    plugged in, so the FPGA is empty), keyer.fs is loaded first, as
    `bench ready` does, with its check of the display."""
    code, out = r.sh("python", "tools/keyerhost.py", "--serial", port(), "mcid")
    if code or "tiles 3" not in out:
        r.step("the board does not answer yet: loading it first")
        run_ready(r)


def run_8_4(r):
    build()
    waveforms_closed()
    loaded(r)
    r.step("step 1 of 4: tile 0 writes REPLAYED BY KEYER, tile 1 records every write")
    p = capture(r, "replay_rec", AD3_SECONDS, 1000000)
    t = time.time()
    code, _ = r.sh("python", "tools/bench_replay.py", "--serial", port(), "--clock", "50e6", "record", "REPLAYED BY KEYER")
    took = time.time() - t
    finish_capture(r, p, "replay_rec")
    if code:
        return False, "record stopped"
    if took > AD3_COVERS:
        return False, "the record took %d s, longer than the AD3's recording covers (%d s)" % (took, AD3_COVERS)
    r.step("step 2 of 4: unplug the OLED's VCC wire at J4-1, count two, plug it back")
    r.wait_enter("the display is dark")
    r.step("step 3 of 4: every core stopped, tile 1 replays the recordings")
    p = capture(r, "replay_rep", AD3_SECONDS, 1000000)
    t = time.time()
    code, out = r.sh("python", "tools/bench_replay.py", "--serial", port(), "--clock", "50e6", "replay")
    took = time.time() - t
    finish_capture(r, p, "replay_rep")
    if code or "no underrun" not in out:
        return False, "the replay stopped or underran"
    if took > AD3_COVERS:
        return False, "the replay took %d s, longer than the AD3's recording covers (%d s)" % (took, AD3_COVERS)
    seen = r.ask("does the display show REPLAYED BY KEYER, as after step 1?")
    r.step("step 4 of 4: sigrok reads both recordings")
    code, out = r.sh("python", "tools/bench_replay.py", "compare", "captures/wf/replay_rec.csv", "captures/wf/replay_rep.csv")
    same = code == 0 and "the same, and the" in out         # QA F24: non-empty and the text written
    r.notes.append("display after the replay: %s" % ("as recorded" if seen else "NOT as recorded"))
    r.notes.append("sigrok: the two recordings are %s" % (
        "the same, and the writes of the text written" if same else "DIFFERENT, empty or not the text written"))
    return seen and same, "" if seen and same else "see the lines above"


def run_8_12(r):
    """Keyer as a USB keyboard on the Mac (tools/bench_usb.py asks for each
    step). The USB build has the FPGA's pull-ups off on J4-9 and J4-10."""
    name = build("keyer_usb.fs")
    waveforms_closed()
    env = {}
    if not os.path.exists(os.path.join(WF, "keyer_usb.dwf3work")):
        # no workspace with its trigger on DIO 9: the stick's (25 MHz, DIO 2 rising, 10 us before) is used,
        # with AD3 DIO 2 moved onto the D+ row next to DIO 9
        workspaces("stick")
        env["KEYER_USB_WORKSPACE"] = WORKSPACES["stick"]
        r.notes.append("AD3: the buffer is triggered by DIO 2 on the D+ row (the stick's workspace); D+ is read on DIO 9")
    r.build = name
    r.step("loading keyer_usb.fs (%s)" % name)
    code, _ = r.sh("openFPGALoader", "-b", "tangprimer25k", "fpga/tangprimer25k/build/keyer_usb.fs")
    if code:
        raise Fail("openFPGALoader could not load the board: reseat the Dock's USB-C cable")
    time.sleep(1)
    board(r)
    code, out = r.sh("python", "tools/bench_usb.py", "--serial", port(), "--build", name, "--clock", "50e6", env=env)
    for key, text in (("macOS lists Keyer", "listed by macOS"), ("TextEdit: as predicted", "TextEdit as predicted"),
                      ("PASS IN", "the AD3's recording holds IN, DATA and ACK")):
        r.notes.append("%s: %s" % (text, "yes" if key in out else "NO"))
    return code == 0, "" if code == 0 else "see the lines above"


def faults(r, *args, ws=("catalogue",)):
    b = build()
    waveforms_closed()
    workspaces(*ws)
    board(r)
    code, out = r.sh("python", "tools/bench_faults.py", *args, "--serial", port(), "--build", b)
    return code, out


def run_8_5_lin(r):
    code, out = faults(r, "lin")
    return code == 0, "not as the model's prediction (or a harness fault): send me the lines"


def run_8_5_midi(r):
    code, out = faults(r, "midi")
    return code == 0, "not as the model's prediction (or a harness fault): send me the lines"


def run_8_5_live(r):
    b = build()
    board(r)
    r.say("WaveForms must be open in Logic: DIO 3, 5, 6; Repeated, 10 MHz, 32 Ki; trigger DIO 6 falling, near the left")
    r.wait_enter("WaveForms is running")
    code, _ = r.sh("python", "tools/bench_faults.py", "lin", "--serial", port(), "--build", b, "--live", "20", "--every", "3")
    r.notes.append("quit WaveForms now: the next runs record with it themselves")
    return code == 0, "a run was not as the model's"


def run_8_5_led(r):
    r.say("wire L1 must be in: the stick's DIN on J4-6 (not J5-5)")
    r.wait_enter("L1 is in, both cables plugged in")
    run_ready(r)
    code, _ = faults(r, "--ws2812", ws=())
    seen = r.ask("did LED 2 (the third from the DIN end) turn red on the flipped frame, the others dim blue?")
    r.notes.append("the stick: %s" % ("as predicted" if seen else "NOT as predicted"))
    return code == 0 and seen, "see the lines above"


def run_8_5_led_film(r):
    code, _ = faults(r, "--ws2812", "--live", "12", "--every", "2", ws=())
    r.notes.append("then wire L2: both cables out, the stick's DIN back from J4-6 to J5-5, then `bench ready`")
    return code == 0, "a frame was not as the model's"


def run_8_5_song(r):
    code, out = faults(r, "--midi", SONG)
    if code:
        return False, "not as the model's prediction (or a harness fault): send me the lines"
    r.step("both copies read whole against the plan")
    c1, o1 = r.sh("python", "tools/song.py", "check", "captures/wf/flip_song.csv", "--plan", "captures/song/flip_plan.json",
                  "--midi-ch", "3", "-o", "captures/song/flip_clean.mid")
    c2, o2 = r.sh("python", "tools/song.py", "check", "captures/wf/flip_song.csv", "--plan", "captures/song/flip_plan.json",
                  "--midi-ch", "5", "-o", "captures/song/flip_changed.mid")
    clean_ok = c1 == 0 and "NOT OK" not in o1
    changed = "NOT OK" in o2 and "first mismatch" in o2
    r.notes.append("clean copy (DIO 3): %s" % ("as the plan" if clean_ok else "NOT as the plan"))
    r.notes.append("flipped copy (DIO 5): %s" % ("one message changed, as predicted" if changed else "not as predicted"))
    return clean_ok and changed, "see the lines above"


def run_8_5_delay(r):
    code, out = faults(r, "--midi", SONG, "--delay", "4", ws=("fast",))
    return code == 0 and "NOT as predicted" not in out, "the delay was not as predicted: send me the two uo5 lines"


def run_8_6(r):
    build()
    waveforms_closed()
    workspaces("catalogue", "fast")
    board(r)
    results = []
    for pid in ("ir_rc6", "tdm_audio", "wiegand"):
        r.step("%s (record, core 0)" % pid)
        code, out = r.sh("python", "tools/bench_catalogue.py", pid, "--serial", port())
        results.append((pid, code == 0 and "PASS" in out))
    r.step("flexray (the AD3's 100 MHz buffer)")
    code, out = r.sh("python", "tools/bench_catalogue.py", "flexray", "--serial", port(), "--buffered", "--seconds", "20")
    results.append(("flexray", code == 0 and "PASS" in out))
    r.step("sle44xx (the card on core 0, the reader on core 1)")
    code, out = r.sh("python", "tools/bench_sle44xx.py", "--serial", port())
    results.append(("sle44xx", code == 0 and "PASS" in out))
    for pid, ok in results:
        r.notes.append("%-10s %s" % (pid, "pass" if ok else "fail"))
    bad = [p for p, ok in results if not ok]
    return not bad, ", ".join(bad)


def song_note(out):
    """What song.py's check judged (QA F17): a plan with no buzzer tone
    leaves DIO 1 unjudged, and the note says so."""
    m = re.search(r"MIDI: (\d+) of (\d+) messages", out)
    z = re.search(r"buzzer: (\d+) of (\d+) edges", out)
    midi = "every MIDI message as the plan (%s of %s)" % m.groups() if m else "every MIDI message as the plan"
    if z and int(z.group(2)) == 0:
        return midi + "; the plan has no buzzer tone, so the buzzer line (DIO 1) is not judged"
    return midi + ("; every buzzer edge as the plan (%s of %s)" % z.groups() if z else "")


CAN_DECODE = ("can:can_rx=dio5:nominal_bitrate=250000:sample_point=87.5", "can=id:data:ack-slot:warnings")


def can_sent(run_out):
    """What bench_multi.py n3 says it sent: {identifier: frames sent}, from
    its lines "tile K: N frames of 0xID pushed, M sent"."""
    return {"0x%03x" % int(i, 16): int(m) for _, n, i, m in
            re.findall(r"tile (\d+): (\d+) frames of (0x[0-9A-Fa-f]+) pushed, (\d+) sent", run_out)}


def can_frames(sigrok_out):
    """sigrok's CAN lines as frames: [(identifier, [data bytes], ACKed)]."""
    frames = []
    for line in sigrok_out.splitlines():
        m = re.search(r"Identifier: \d+ \((0x[0-9a-f]+)\)", line)
        if m:
            frames.append([m.group(1), [], False])
            continue
        m = re.search(r"Data byte \d+: 0x([0-9A-Fa-f]{2})", line)
        if m and frames:
            frames[-1][1].append(int(m.group(1), 16))
        elif "ACK slot: ACK" in line and frames:
            frames[-1][2] = True
    return [tuple(f) for f in frames]


def can_verdict(sigrok_out, run_out):
    """QA F13: the recording's CAN against what the run sent. Every frame
    the tiles sent is on the wire, ACKed, with its own byte (frame n of a
    tile carries byte n, bench_multi.CanTraffic.frame), no other frame and
    no complaint from sigrok. (ok, note)."""
    sent = can_sent(run_out)
    frames = can_frames(sigrok_out)
    warn = len(re.findall(r"(?i)warning|must be|error", sigrok_out))
    acks = sum(1 for f in frames if f[2])
    seen = sorted({f[0] for f in frames})
    wrong = []
    if set(sent) != {"0x244", "0x245"}:
        wrong.append("the run's own count of frames sent was not found")
    for ident, n in sorted(sent.items()):
        got = [f for f in frames if f[0] == ident]
        if [f[1] for f in got] != [[k & 0xFF] for k in range(1, n + 1)]:
            wrong.append("%s: %d frames on the wire for %d sent, or not bytes 1 to %d in order" % (ident, len(got), n, n))
        elif not all(f[2] for f in got):
            wrong.append("%s: %d of %d frames not ACKed" % (ident, sum(1 for f in got if not f[2]), n))
    other = [f[0] for f in frames if f[0] not in sent]
    if other:
        wrong.append("%d frames with other identifiers (%s)" % (len(other), " ".join(sorted(set(other)))))
    if warn:
        wrong.append("%d warnings or errors" % warn)
    note = "sigrok CAN: %d frames ACKed of %d sent, identifiers %s (sent 0x244 and 0x245), %d warnings or errors%s" % (
        acks, sum(sent.values()), " ".join(seen) or "none", warn,
        "; every frame with its own byte" if not wrong else "; NOT as sent: " + "; ".join(wrong))
    return not wrong, note


def can_vcd(csv_path, vcd_path):
    """DIO 5 of the recording as a VCD for sigrok. An earlier run's file is
    removed first, and a recording without the line is an error (QA F13)."""
    import ad3_capture
    if os.path.exists(vcd_path):
        os.remove(vcd_path)
    t, sigs = ad3_capture.read_capture(csv_path)
    ad3_capture.write_vcd(vcd_path, t, {5: ad3_capture.signal(sigs, "5")})


def run_8_8(r):
    build()
    waveforms_closed()
    workspaces("catalogue")
    board(r)
    r.step("tiles 0 and 1: CAN on uio0; tile 2: your melody; all three start in one cycle")
    p = capture(r, "n3_mine", 45, 500000, "catalogue")
    code, run_out = r.sh("python", "tools/bench_multi.py", "n3", "--serial", port(), "--clock", "50e6", SONG,
                         "--plan-out", "captures/song/n3_mine_plan.json", "--seconds", "30")
    finish_capture(r, p, "n3_mine")
    run_ok = code == 0
    r.step("CAN from the recording (sigrok, DIO 5)")
    vcd = os.path.join(ROOT, "captures", "wf", "n3_mine.vcd")
    if os.path.exists(vcd):             # an earlier run's: sigrok must not read it for this one (QA F13)
        os.remove(vcd)
    code, _ = r.sh("python", "-c", "import sys; sys.path.insert(0,'tools'); import evening as e; "
                   "e.can_vcd('captures/wf/n3_mine.csv', 'captures/wf/n3_mine.vcd')")
    if code or not os.path.exists(vcd):
        can_ok, can_note = False, "sigrok CAN: NOT read: this run's recording could not be made into a VCD (no DIO 5?)"
    else:
        code, out = r.sh("sigrok-cli", "-i", "captures/wf/n3_mine.vcd", "-P", CAN_DECODE[0], "-A", CAN_DECODE[1])
        # sigrok's complaints: "warning" lines and the frame errors ("... must be
        # a recessive bit"); a flat DIO 5 decodes as dominant frames full of them
        can_ok, can_note = can_verdict(out, run_out)
        can_ok = can_ok and code == 0
    r.step("the melody from the recording (song.py, MIDI on DIO 0)")
    code, out = r.sh("python", "tools/song.py", "check", "captures/wf/n3_mine.csv", "--plan", "captures/song/n3_mine_plan.json",
                     "--midi-ch", "0", "--buz-ch", "1")
    song_ok = code == 0 and "NOT OK" not in out
    r.notes.append("board run: %s" % ("n3 OK" if run_ok else "NOT OK"))
    r.notes.append(can_note)
    r.notes.append("song.py: %s" % (song_note(out) if song_ok else "NOT as the plan"))
    return run_ok and can_ok and song_ok, "see the lines above"


def run_8_11(r):
    b = build()
    waveforms_closed()
    workspaces("catalogue", "stick")
    board(r)                       # DIO 2 on the stick's line: `bench lines` checked it
    code, out = r.sh("python", "tools/bench_devices.py", "--serial", port(), "--build", b)
    return code == 0 and "devices OK" in out, "not as predicted: send me the lines"


def run_8_14(r):
    """The display written at I2C Fast-mode, the rate measured in the AD3's
    buffer (tools/bench_i2c400.py)."""
    b = build()
    waveforms_closed()
    workspaces("stick")
    board(r)
    code, out = r.sh("python", "tools/bench_i2c400.py", "--serial", port(), "--build", b)
    for ln in out.splitlines():
        if ln.startswith(("SCL measured", "the golden model", "sigrok (i2c", "the display's", "display:")):
            r.notes.append(ln.strip())
    return code == 0 and "i2c400 OK" in out, "" if code == 0 else "see the lines above"


def run_8_13(r):
    """The 60 MHz board build and Keyer's 10BASE-T transmitter on it, TX+
    recorded by the AD3 (tools/bench_eth60.py). No new wire; not a network
    card. keyer.fs is loaded again afterwards, whatever happened."""
    build()
    b = build("keyer_60.fs")
    if subprocess.run(["pgrep", "-x", "WaveForms"], capture_output=True).returncode == 0:
        subprocess.run(["pkill", "-x", "WaveForms"])        # unattended, as 8.15
        time.sleep(4)
        r.say("WaveForms was open: closed")
    waveforms_closed()
    workspaces("fast")
    code, _ = r.sh("openFPGALoader", "-b", "tangprimer25k", "fpga/tangprimer25k/build/keyer_60.fs")
    if code:
        raise Fail("openFPGALoader could not load the board: reseat the Dock's USB-C cable")
    r.build = b
    r.say("build for this run: %s" % b)
    r.notes.append("build loaded for this run: %s (sha256 %s...)" % (b, BUILDS["keyer_60.fs"][0][:12]))
    try:
        time.sleep(1.0)
        code, out = r.sh("python", "tools/bench_eth60.py", "run", "--serial", port(), "--build", b)
        for ln in out.splitlines():
            if ln.startswith(("the bridge answers", "frame:", "bytes as sent", "bit time", "largest deviation",
                              "start of idle", "TShark", "outbox", "NOT OK")):
                r.notes.append(ln.strip())
    finally:
        back, _ = r.sh("openFPGALoader", "-b", "tangprimer25k", "fpga/tangprimer25k/build/keyer.fs")
        time.sleep(1.0)
        code2, out2 = r.sh("python", "tools/keyerhost.py", "--serial", port(), "mcid")
        ok_back = back == 0 and code2 == 0 and "tiles 3" in out2
        r.notes.append("keyer.fs loaded again afterwards: %s" % ("MCID reads tiles 3" if ok_back else "NOT CONFIRMED"))
    if not ok_back:
        return False, "the 50 MHz build did not come back: run `bench ready`"
    return code == 0 and "eth60 OK" in out, "" if code == 0 else "see the lines above"


def run_8_16(r):
    """Keyer's 10BASE-T transmitter into the dock's Ethernet port
    (tools/bench_ethport.py asks for each step). The cable's plug is in the
    dock only while tile 0 drives the pair: it is out while a bitstream
    loads, and keyer.fs comes back only after it is out again."""
    import bench_ethport as bp
    build()
    b = build("keyer_60.fs")
    if subprocess.run(["pgrep", "-x", "WaveForms"], capture_output=True).returncode == 0:
        subprocess.run(["pkill", "-x", "WaveForms"])
        time.sleep(4)
        r.say("WaveForms was open: closed")
    waveforms_closed()
    workspaces("fast")
    present, active, media = bp.link_state()
    if not present:
        raise Fail("the Mac has no %s: the dock's Ethernet port is not there" % bp.PORT_IF)
    if active or not r.ask("Is the Ethernet cable's plug OUT of the dock (in nothing at all)?"):
        raise Fail("the cable's plug must be out of the dock before the build is loaded: pull it out and run again")
    code, _ = r.sh("openFPGALoader", "-b", "tangprimer25k", "fpga/tangprimer25k/build/keyer_60.fs")
    if code:
        raise Fail("openFPGALoader could not load the board: reseat the Dock's USB-C cable")
    r.build = b
    r.say("build for this run: %s" % b)
    r.notes.append("build loaded for this run: %s (sha256 %s...)" % (b, BUILDS["keyer_60.fs"][0][:12]))
    code, out = 1, ""
    try:
        time.sleep(1.0)
        code, out = r.sh("python", "tools/bench_ethport.py", "run", "--serial", port(), "--build", b)
        for ln in out.splitlines():
            if ln.startswith(("en10 ", "the bridge answers", "link pulse", "TX- low", "%d frames sent" % bp.FRAMES,
                              "AD3, frame 1:", "tcpdump", "NOT OK")):
                r.notes.append(ln.strip())
    finally:
        if bp.link_state()[1]:
            r.wait_enter("Pull the cable's plug OUT of the dock now")
        back, _ = r.sh("openFPGALoader", "-b", "tangprimer25k", "fpga/tangprimer25k/build/keyer.fs")
        time.sleep(1.0)
        code2, out2 = r.sh("python", "tools/keyerhost.py", "--serial", port(), "mcid")
        ok_back = back == 0 and code2 == 0 and "tiles 3" in out2
        r.notes.append("keyer.fs loaded again afterwards: %s" % ("MCID reads tiles 3" if ok_back else "NOT CONFIRMED"))
    if not ok_back:
        return False, "the 50 MHz build did not come back: run `bench ready`"
    return code == 0 and "ethport OK" in out, "" if code == 0 else "see the lines above"


def run_8_17(r):
    """The link pulses of Keyer's 10BASE-T transmitter on the 60 MHz build,
    by the AD3 alone (tools/bench_ethport.py spacing): no cable, no port,
    unattended. The Ethernet cable's plug is out: this run stops the thread
    and loads keyer.fs again at its end."""
    import bench_ethport as bp
    build()
    b = build("keyer_60.fs")
    if subprocess.run(["pgrep", "-x", "WaveForms"], capture_output=True).returncode == 0:
        subprocess.run(["pkill", "-x", "WaveForms"])        # unattended, as 8.15
        time.sleep(4)
        r.say("WaveForms was open: closed")
    waveforms_closed()
    workspaces("fast")
    if bp.link_state()[1]:
        raise Fail("%s reports a link: the Ethernet cable's plug must be out of the dock for this run" % bp.PORT_IF)
    code, _ = r.sh("openFPGALoader", "-b", "tangprimer25k", "fpga/tangprimer25k/build/keyer_60.fs")
    if code:
        raise Fail("openFPGALoader could not load the board: reseat the Dock's USB-C cable")
    r.build = b
    r.say("build for this run: %s" % b)
    r.notes.append("build loaded for this run: %s (sha256 %s...)" % (b, BUILDS["keyer_60.fs"][0][:12]))
    code, out = 1, ""
    try:
        time.sleep(1.0)
        code, out = r.sh("python", "tools/bench_ethport.py", "spacing", "--serial", port(), "--build", b)
        for ln in out.splitlines():
            if ln.startswith(("en10 ", "the bridge answers", "the pulse ", "link pulse to link pulse", "between two pulses",
                              "NOT OK")):
                r.notes.append(ln.strip())
    finally:
        back, _ = r.sh("openFPGALoader", "-b", "tangprimer25k", "fpga/tangprimer25k/build/keyer.fs")
        time.sleep(1.0)
        code2, out2 = r.sh("python", "tools/keyerhost.py", "--serial", port(), "mcid")
        ok_back = back == 0 and code2 == 0 and "tiles 3" in out2
        r.notes.append("keyer.fs loaded again afterwards: %s" % ("MCID reads tiles 3" if ok_back else "NOT CONFIRMED"))
    if not ok_back:
        return False, "the 50 MHz build did not come back: run `bench ready`"
    return code == 0 and "ethspacing OK" in out, "" if code == 0 else "see the lines above"


def run_8_15(r):
    """The receive sweep: the AD3's pattern generator as the sender
    (tools/bench_rx.py), unattended."""
    b = build()
    if subprocess.run(["pgrep", "-x", "WaveForms"], capture_output=True).returncode == 0:
        subprocess.run(["pkill", "-x", "WaveForms"])        # unattended: close it, do not stop over it (FB-052)
        time.sleep(4)
        r.say("WaveForms was open: closed")
    waveforms_closed()
    workspaces("rx")
    board(r)
    code, out = r.sh("caffeinate", "-i", "python", "tools/bench_rx.py", "run", "--serial", port(), "--build", b)
    m = re.search(r"receive sweep: (\d+) of (\d+) pass, (\d+) fail", out)
    if m:
        r.notes.append("%s of %s pass, %s fail" % m.groups())
    for ln in out.splitlines():
        if re.match(r"\s*\d+/\d+ \S+\s+fail", ln):
            r.notes.append(" ".join(ln.split())[:300])
    return code == 0, "" if code == 0 else "see the rows above"


def run_8_7(r):
    """The GarageBand shot: its screen is its own (nothing printed around
    it); everything it prints is kept in the log as well."""
    r.quiet = True
    code, out = r.sh("python", "tools/bench_garageband.py", "run", "--take", r.take or "not-filmed")
    done = code == 0 and "\ndone" in "\n" + out
    return done, "" if done else (out.strip().splitlines() or ["no output"])[-1]


def run_8_10(r):
    """The protocol sweep (the "marathon" of BENCH 8.10 and tools/bench_marathon.py) under caffeinate, its own running count on the screen
    and its status on the OLED and stick after each protocol."""
    b = build()
    if subprocess.run(["pgrep", "-x", "WaveForms"], capture_output=True).returncode == 0:
        subprocess.run(["pkill", "-x", "WaveForms"])        # unattended: close it, do not stop over it (FB-052)
        time.sleep(4)
        r.say("WaveForms was open: closed")
    waveforms_closed()
    workspaces("catalogue", "fast", "marathon10")
    board(r)
    extra = []                          # practice only: BENCH_MARATHON_ONLY=a,b and a results file of its own
    if os.environ.get("BENCH_MARATHON_ONLY"):
        extra = ["--only", os.environ["BENCH_MARATHON_ONLY"],
                 "--results", os.path.join(LOGS, "marathon_practice.jsonl")]
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    if getattr(r, "take", "") == "film" and not extra:
        # QA F23: a film take starts from an empty results file; an earlier run's rows are moved aside
        import bench_record
        res = bench_record.MARATHON_RESULTS
        if os.path.exists(res) and os.path.getsize(res):
            aside = os.path.join(LOGS, "sweep_results_before_%s.jsonl" % time.strftime("%Y%m%d_%H%M%S"))
            os.makedirs(LOGS, exist_ok=True)
            os.replace(res, aside)
            r.say("earlier results moved aside: %s" % shown(aside))
    code, out = r.sh("caffeinate", "-i", "python", "tools/bench_marathon.py", "run", "--serial", port(),
                     "--build", b, "--resume", "--board", "--status", *extra)
    m = re.search(r"sweep: (\d+) pass, (\d+) fail", out)
    if m:
        r.notes.append("this run: %s pass, %s fail" % m.groups())
    try:
        import bench_record
        c = bench_record.marathon_counts()
        if c:
            r.notes.append("all rows: %d of %d run, %d pass, %d fail; %d as predicted" % (
                c["done"], c["listed"], c["pass"], c["fail"], c["as_predicted"]))
    except Exception:  # noqa: BLE001
        pass
    if not m:
        return False, "stopped before the last protocol"
    # the verdict: every row of this run as its registered prediction
    with open(os.path.join(ROOT, "docs", "bench_marathon.json")) as f:
        # "expected" (bench_marathon.md 4.4) is what a row is to do after a change to how it is
        # recorded; the prediction registered on 2026-12-21 stays beside it
        pred = {x["id"]: x.get("expected") or x.get("prediction") for x in json.load(f)["rows"]}
    rows = re.findall(r"\[\d+/\d+\] (\S+)\s+(pass|fail)", out)
    if not rows:                        # FB-050: a run that skipped every row is not a pass
        return False, "nothing run: every protocol already has a result"
    off = ["%s %s (expected %s)" % (i, res, pred.get(i)) for i, res in rows if res != pred.get(i)]
    r.notes.append("%d rows, %d as expected%s" % (len(rows), len(rows) - len(off),
                                                  ": not as expected: " + "; ".join(off) if off else ""))
    if off:
        return False, "not as expected: " + "; ".join(off)
    if extra:
        return True, ""
    # QA F23: the verdict is on one run. Every listed row has a result of this build, dated since this run began
    old = stale_rows(b, started)
    if old:
        r.notes.append("NOT one run: %d listed rows have no result of this run (build %s, since %s): %s" % (
            len(old), b, started, " ".join(old[:8]) + (" ..." if len(old) > 8 else "")))
        return False, "%d rows are not this run's: %s" % (len(old), " ".join(old[:8]))
    return True, ""


def stale_rows(build_name, started):
    """The sweep's listed rows whose last result is not of `build_name` or
    is dated before `started` (or missing)."""
    import bench_record
    c = bench_record.marathon_counts()
    if not c:
        return ["no results"]
    listed = [i for i, x in c["rows"].items() if x.get("mode") in ("record", "buffered", "buffered10")]
    return [i for i in listed if i not in c["last"] or c["last"][i].get("build") != build_name
            or str(c["last"][i].get("date", "")) < started]


RUNS = {
    "ready": run_ready, "lines": run_lines, "8.2": run_8_2, "8.3": run_8_3, "8.4": run_8_4,
    "8.5-lin": run_8_5_lin, "8.5-midi": run_8_5_midi, "8.5-live": run_8_5_live,
    "8.5-led": run_8_5_led, "8.5-led-film": run_8_5_led_film,
    "8.5-song": run_8_5_song, "8.5-delay": run_8_5_delay,
    "8.6": run_8_6, "8.7": run_8_7, "8.8": run_8_8, "8.11": run_8_11, "8.10": run_8_10, "sweep": run_8_10,
    "8.12": run_8_12,
    "8.13": run_8_13,
    "8.14": run_8_14,
    "8.15": run_8_15,
    "8.16": run_8_16,
    "8.17": run_8_17,
}


def one(name, take, panel=None, where=""):
    """One run: (ok, log path, why, stopped by Ctrl-C)."""
    r = Run(name, take)
    r.video = where.split(":")[0] if where else ""
    r.quiet = name == "8.7"
    if panel:
        panel.begin(name, where)
    r.say("%s (BENCH %s)%s" % (name, {"ready": "8.0", "lines": "8.1", "sweep": "8.10"}.get(name, name.split("-")[0]),
                               "  %s" % where if where else ""))
    stopped = False
    try:
        ok, why = RUNS[name](r)
    except Fail as e:
        ok, why = False, str(e)
    except KeyboardInterrupt:
        ok, why, stopped = False, "stopped (Ctrl-C)", True
    r.end(ok, why)
    if panel:
        panel.end(name, ok)
    one.last = r.entry
    return ok, r.path, why, stopped


def video1(take):
    """VIDEO1 back to back: a fail is kept and the next run goes on; only
    Ctrl-C stops the rest. The OLED and the stick show each result between
    runs. At the end the results are written, committed and pushed."""
    panel = PANEL[0]
    runs = [n for n in VIDEO1 if n not in os.environ.get("BENCH_SKIP", "").split(",")]
    summary = os.path.join(LOGS, "validation_%s%s.log" % (time.strftime("%Y%m%d_%H%M%S"), "_" + take if take else ""))
    if not preflight(take, panel, SUITE1):
        return 1
    print(status(["KEYER", "", "HARDWARE VALIDATION", "%d TESTS" % len(runs), "", time.strftime("%d %b %Y %H:%M")], "blue"))
    done, entries = [], [getattr(preflight, "last", None)]
    for i, name in enumerate(runs):
        ok, path, why, stopped = one(name, take, panel, "%s: %d of %d" % (SUITE1, i + 1, len(runs)))
        done.append((name, ok, path, why))
        entries.append(one.last)
        if stopped:
            break
        np = sum(d[1] for d in done)
        print(status(["TEST %d OF %d" % (i + 1, len(runs)), "", OLED.get(name, name), "",
                      "PASS" if ok else "FAIL", "", "%d PASS  %d FAIL" % (np, len(done) - np),
                      time.strftime("%H:%M")], "green" if ok else "red"))
        time.sleep(3)
    np = sum(d[1] for d in done)
    if panel:
        panel.title, panel.where, panel.state = "%s finished" % SUITE1, "", "%d pass %d fail" % (np, len(done) - np)
        panel.draw()
    print(status(["VALIDATION DONE", "", "%d PASS" % np, "%d FAIL" % (len(done) - np), "",
                  time.strftime("%H:%M")], "green" if np == len(done) == len(runs) else "red"))
    with open(summary, "w") as f:
        f.write("hardware validation (video 1), take: %s, build %s\n" % (take or "not filmed", BUILDS["keyer.fs"][1]))
        for name, ok, path, why in done:
            f.write("%-10s %s  %s%s\n" % (name, "pass" if ok else "FAIL", os.path.basename(path),
                                         "  (%s)" % why if why and not ok else ""))
        for name in runs[len(done):]:
            f.write("%-10s not run (stopped)\n" % name)
    print()
    for name, ok, path, why in done:
        print("%-10s %s" % (name, "pass" if ok else "FAIL"))
    print("summary: %s" % shown(summary))
    publish("video 1", entries)
    return 0 if np == len(done) == len(runs) else 1


def preflight(take, panel, video):
    """Before a video: every AD3 wire on its pin (bench lines). A loose wire
    stops the video before it starts, and says which; the check's own
    result is kept like any run's."""
    ok, path, why, stopped = one("lines", take, panel, "%s: wire check" % video)
    preflight.last = one.last              # its row and log go out with the video's
    if ok:
        return True
    print(status(["%s" % video.upper(), "", "WIRE CHECK FAILED", "", "SEE THE TERMINAL"], "red"))
    print()
    print("wire check failed, %s not started" % video)
    return False


def publish(video, entries):
    if LOGS != os.path.join(ROOT, "captures", "bench_1225") or os.environ.get("BENCH_NO_PUSH"):
        return
    try:
        import bench_record
        bench_record.finish(video, [e for e in entries if e], say=lambda t: print(shown(t), flush=True))
    except Exception as e:  # noqa: BLE001
        print("results not written: %s" % e)
    print("done")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    alias = {"validate": "video1", "video2": "sweep", "marathon": "sweep"}    # the screen shows: validate, sweep
    argv = [alias.get(argv[0], argv[0])] + argv[1:] if argv else argv
    names = list(RUNS) + ["video1"]
    if not 1 <= len(argv) <= 2 or argv[0] not in names or argv[1:] not in ([], ["practice"], ["film"]):
        print(__doc__.split("\n\n")[1])
        print("add `practice` or `film` to mark a take: bench 8.4 film")
        return 2
    name, take = argv[0], argv[1] if len(argv) == 2 else ""
    panel = None
    if name not in ("8.7", "8.10", "sweep") and os.isatty(1):
        panel = PANEL[0] = Panel(BUILDS["keyer.fs"][1])
    try:
        if name == "video1":
            return video1(take)
        if name == "sweep" and not os.environ.get("BENCH_NO_PREFLIGHT"):
            if not preflight(take, None, SUITE2):
                return 1
        ok, path, why, stopped = one(name, take, panel, SUITE2 if name == "sweep" else "")
        if name == "sweep":
            publish("video 2", [getattr(preflight, "last", None), one.last])
        return 0 if ok else 1
    finally:
        if panel:
            panel.close()
            PANEL[0] = None


if __name__ == "__main__":
    sys.exit(main())
