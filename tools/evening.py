#!/usr/bin/env python3
"""The bench evening's runs (BENCH.md section 8), one short command each.

    bench ready            load keyer.fs, check it (tiles 3), the display's KEYER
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
    bench 8.10             the overnight marathon, with a large running count

Each command checks what it needs first (the Dock, the build, the AD3's
workspaces), runs the steps of its section with their output, keeps all of
it in captures/bench_1225/RUN_TIME.log, and ends with one line: `8.4 pass`
or `8.4 fail: ...`. Paths are printed from the repo's top folder. 8.12 (the
USB keyboard) has no command yet: its cut cable is worked out with the
session first.
"""

import glob
import hashlib
import json
import os
import pty
import re
import subprocess
import sys
import time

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
}
WORKSPACES = {
    "catalogue": "keyer_catalogue.dwf3work",       # 8.1, after W15: DIO 0 to 15, Record
    "fast": "keyer_catalogue_fast.dwf3work",       # 8.6 step 2: 100 MHz, 32 Ki, DIO 6 falling, 5 us before
    "stick": "keyer_stick.dwf3work",               # 8.11 step 1: 25 MHz, DIO 2 rising, 10 us before
    "marathon10": "keyer_marathon_10m.dwf3work",   # 8.10: 10 MHz, DIO 6 falling, 100 us before
}


class Fail(Exception):
    pass


def shown(text):
    """Paths as the film shows them: from the repo's top folder."""
    return text.replace(ROOT + "/", "").replace(ROOT, ".").replace(HOME, "~")


class Run:
    def __init__(self, name):
        self.name = name
        os.makedirs(LOGS, exist_ok=True)
        self.path = os.path.join(LOGS, "%s_%s.log" % (name.replace(".", "_"), time.strftime("%Y%m%d_%H%M%S")))
        self.log = open(self.path, "w")
        self.notes = []

    def say(self, text=""):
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

        def read(fd):
            data = os.read(fd, 4096)
            text = shown(data.decode("utf-8", "replace"))
            out.append(text)
            self.log.write(text.replace("\r\n", "\n"))
            self.log.flush()
            return text.encode()
        old = dict(os.environ)
        os.environ.update(env or {})
        try:
            os.chdir(ROOT)
            status = pty.spawn(argv, read)
        finally:
            os.environ.clear()
            os.environ.update(old)
        code = os.waitstatus_to_exitcode(status)
        return code, "".join(out).replace("\r\n", "\n")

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
        self.say()
        self.say("%s %s%s" % (self.name, "pass" if ok else "fail", "" if ok or not why else ": " + why))
        self.say("log: %s" % shown(self.path))
        self.log.close()
        return 0 if ok else 1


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
    return True, ""


def run_8_4(r):
    build()
    waveforms_closed()
    board(r)
    r.step("step 1 of 4: tile 0 writes REPLAYED BY KEYER, tile 1 records every write")
    p = capture(r, "replay_rec", 40, 1000000)
    code, _ = r.sh("python", "tools/bench_replay.py", "--serial", port(), "--clock", "50e6", "record", "REPLAYED BY KEYER")
    finish_capture(r, p, "replay_rec")
    if code:
        return False, "record stopped"
    r.step("step 2 of 4: unplug the OLED's VCC wire at J4-1, count two, plug it back")
    r.wait_enter("the display is dark")
    r.step("step 3 of 4: every core stopped, tile 1 replays the recordings")
    p = capture(r, "replay_rep", 40, 1000000)
    code, out = r.sh("python", "tools/bench_replay.py", "--serial", port(), "--clock", "50e6", "replay")
    finish_capture(r, p, "replay_rep")
    if code or "no underrun" not in out:
        return False, "the replay stopped or underran"
    seen = r.ask("does the display show REPLAYED BY KEYER, as after step 1?")
    r.step("step 4 of 4: sigrok reads both recordings")
    code, out = r.sh("python", "tools/bench_replay.py", "compare", "captures/wf/replay_rec.csv", "captures/wf/replay_rep.csv")
    same = code == 0 and "the same" in out
    r.notes.append("display after the replay: %s" % ("as recorded" if seen else "NOT as recorded"))
    r.notes.append("sigrok: the two recordings are %s" % ("the same" if same else "DIFFERENT"))
    return seen and same, "" if seen and same else "see the lines above"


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


def run_8_8(r):
    build()
    waveforms_closed()
    workspaces("catalogue")
    board(r)
    r.step("tiles 0 and 1: CAN on uio0; tile 2: your melody; all three start in one cycle")
    p = capture(r, "n3_mine", 45, 500000, "catalogue")
    code, _ = r.sh("python", "tools/bench_multi.py", "n3", "--serial", port(), "--clock", "50e6", SONG,
                   "--plan-out", "captures/song/n3_mine_plan.json", "--seconds", "30")
    finish_capture(r, p, "n3_mine")
    run_ok = code == 0
    r.step("CAN from the recording (sigrok, DIO 5)")
    code, _ = r.sh("python", "-c", "import sys; sys.path.insert(0,'tools'); import ad3_capture as a; "
                   "t,s=a.read_capture('captures/wf/n3_mine.csv'); a.write_vcd('captures/wf/n3_mine.vcd', t, {5: a.signal(s,'5')})")
    code, out = r.sh("sigrok-cli", "-i", "captures/wf/n3_mine.vcd", "-P",
                     "can:can_rx=dio5:nominal_bitrate=250000:sample_point=87.5", "-A", "can=id:data:ack-slot:warnings")
    ids = re.findall(r"Identifier: (\d+) \((0x[0-9a-f]+)\)", out)
    acks = out.count("ACK slot: ACK")
    warn = len(re.findall(r"(?i)warning", out))
    can_ok = code == 0 and acks > 0 and warn == 0
    r.step("the melody from the recording (song.py, MIDI on DIO 0, the buzzer on DIO 1)")
    code, out = r.sh("python", "tools/song.py", "check", "captures/wf/n3_mine.csv", "--plan", "captures/song/n3_mine_plan.json",
                     "--midi-ch", "0", "--buz-ch", "1")
    song_ok = code == 0 and "NOT OK" not in out
    r.notes.append("board run: %s" % ("n3 OK" if run_ok else "NOT OK"))
    r.notes.append("sigrok CAN: %d frames ACKed, identifiers %s, %d warnings" % (
        acks, " ".join(sorted({h for _, h in ids})) or "none", warn))
    r.notes.append("song.py: %s" % ("every message and edge as the plan" if song_ok else "NOT as the plan"))
    return run_ok and can_ok and song_ok, "see the lines above"


def run_8_11(r):
    b = build()
    waveforms_closed()
    workspaces("catalogue", "stick")
    r.say("AD3 DIO 2 must be on the stick's data line (J5-5's breadboard row)")
    r.wait_enter("DIO 2 is in")
    board(r)
    code, out = r.sh("python", "tools/bench_devices.py", "--serial", port(), "--build", b)
    return code == 0 and "devices OK" in out, "not as predicted: send me the lines"


def run_8_10(r):
    b = build()
    waveforms_closed()
    workspaces("catalogue", "fast", "marathon10")
    board(r)
    r.log.close()
    os.chdir(ROOT)
    os.execvp("caffeinate", ["caffeinate", "-i", PY, "tools/bench_marathon.py", "run", "--serial", port(),
                             "--build", b, "--resume", "--board"])


RUNS = {
    "ready": run_ready, "8.2": run_8_2, "8.3": run_8_3, "8.4": run_8_4,
    "8.5-lin": run_8_5_lin, "8.5-midi": run_8_5_midi, "8.5-live": run_8_5_live,
    "8.5-led": run_8_5_led, "8.5-led-film": run_8_5_led_film,
    "8.5-song": run_8_5_song, "8.5-delay": run_8_5_delay,
    "8.6": run_8_6, "8.7": None, "8.8": run_8_8, "8.11": run_8_11, "8.10": run_8_10,
}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1 or argv[0] not in RUNS:
        print(__doc__.split("\n\n")[1])
        return 2
    if argv[0] == "8.7":            # the GarageBand shot: its own screen, nothing around it
        os.chdir(ROOT)
        os.execv(PY, [PY, "tools/bench_garageband.py", "run"])
    r = Run(argv[0])
    r.say("%s (BENCH %s)" % (argv[0], argv[0].split("-")[0] if argv[0] != "ready" else "8.0"))
    try:
        ok, why = RUNS[argv[0]](r)
    except Fail as e:
        return r.end(False, str(e))
    except KeyboardInterrupt:
        return r.end(False, "stopped (Ctrl-C)")
    return r.end(ok, why)


if __name__ == "__main__":
    sys.exit(main())
