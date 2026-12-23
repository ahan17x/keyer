#!/usr/bin/env python3
"""Day one on the demo board, emulated: tools/keyerhost.py's board path run
under MicroPython against the chip model.

    python3 tools/dayone/run.py [--micropython PATH] [--op-cycles N]
                                [--transcript FILE] [--only STEP ...]

What runs where. A MicroPython process (the unix port) runs
tools/dayone/board/repl.py, which imports tools/keyerhost.py exactly as the
demo board's RP2350 does under `mpremote resume`; `machine`, `time` and the
SDK's `ttboard` there are stand-ins (tools/dayone/board/) whose GPIO
operations go over two named pipes to this process, where
tools/dayone/chip.py applies them to the three-tile chip model
(tools/keyersim_n.py) and runs it. So the code under test is keyerhost's
BoardTransport, its BitBangSPI, its command interpreter and setup(), in the
MicroPython interpreter; only the pads are emulated.

This process is also the judge's PC: each step is the command line a judge
types (`python3 tools/keyerhost.py ...`), run through keyerhost._pc_main()
with mpremote replaced by the MicroPython process (`call`), so the PC side
(assembling a .s file, `--core`, `capture decode` on the PC) is the real one
too; lines typed at the board's prompt go straight to the MicroPython
process. A protocol decoder from tools/protomodels.py watches the pads
during each demo (a logic analyser), and every step's output is compared
with what docs/DAY_ONE.md says the judge sees.

Steps: `boot` (id, mcid), `selftest`, `uart` (docs/info.md "How to test"
step 2: the board's UART1 talks to the chip's UART, both ways), `uartcap`
(step 3: the chip captures its own transmitter, the PC decodes it), `i2c`
(two tiles on one I2C bus, the RP2350's pull-ups: tile 0 the controller,
tile 1 a PCA9571 target, a write and a read back). `boot` always runs.

Exit status 0 when every check passes. --transcript writes what the judge
would see (the source of docs/DAY_ONE.md's expected outputs).

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import contextlib
import io
import os
import queue
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
ROOT = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)
sys.path.insert(0, HERE)

import chip as chipmod  # noqa: E402
import keyerhost  # noqa: E402
import protomodels as pm  # noqa: E402

STEPS = ["boot", "selftest", "uart", "uartcap", "i2c"]
DONE = "\x00done "


class BoardProcess:
    """The MicroPython side: one interpreter session, like the board's
    under `mpremote resume`."""

    def __init__(self, chip, micropython, timeout=900, heap=None):
        self.chip, self.timeout = chip, timeout
        self.dir = tempfile.mkdtemp(prefix="keyer-dayone-")
        up, down = os.path.join(self.dir, "up"), os.path.join(self.dir, "down")
        os.mkfifo(up)
        os.mkfifo(down)
        heap = ["-X", "heapsize=" + heap] if heap else []
        self.p = subprocess.Popen([micropython] + heap + [os.path.join(HERE, "board", "repl.py"), up, down],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  cwd=ROOT)
        self.lines = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()
        timer = threading.Timer(60, self._unblock, (up, down))
        timer.start()
        self.up = os.open(up, os.O_RDONLY)
        self.down = os.open(down, os.O_WRONLY)
        timer.cancel()
        if self.p.poll() is not None:
            raise RuntimeError("the MicroPython side did not start:\n" + self._drain())

    def _unblock(self, up, down):
        # the board side never opened the pipes: end the waits in __init__
        self.p.kill()
        for path, flags in ((up, os.O_WRONLY | os.O_NONBLOCK), (down, os.O_RDONLY | os.O_NONBLOCK)):
            try:
                os.close(os.open(path, flags))
            except OSError:
                pass

    def _pump(self):
        for raw in self.p.stdout:
            self.lines.put(raw.decode("utf-8", "replace"))
        self.lines.put(None)

    def _drain(self):
        out = []
        while True:
            try:
                ln = self.lines.get(timeout=1)
            except queue.Empty:
                break
            if ln is None:
                break
            out.append(ln)
        return "".join(out)

    def exec(self, src):
        """Run Python source on the board side; returns (status, output)."""
        timer = threading.Timer(self.timeout, self.p.kill)
        timer.start()
        try:
            self.p.stdin.write((repr(src) + "\n").encode())
            self.p.stdin.flush()
            status = self.chip.serve(self.up, self.down)
        except OSError as e:            # BrokenPipeError: the board side is gone
            try:
                rc = self.p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                rc = None
            raise RuntimeError("the MicroPython side ended (exit status %s, %s) while running %r; its output:\n%s"
                               % (rc, e, src[:200], self._drain())) from e
        finally:
            timer.cancel()
        out = []
        while True:
            ln = self.lines.get(timeout=60)
            if ln is None:
                raise RuntimeError("the MicroPython side ended:\n" + "".join(out))
            if ln.startswith(DONE):
                break
            out.append(ln)
        return status, "".join(out).rstrip("\n")

    def close(self):
        try:
            self.p.stdin.close()
            self.p.wait(timeout=10)
        except Exception:
            self.p.kill()
        for fd in (self.up, self.down):
            try:
                os.close(fd)
            except OSError:
                pass
        shutil.rmtree(self.dir, ignore_errors=True)


class Session:
    """The judge at the PC with the board on USB: `pc(...)` is a command
    line in a PC terminal, `board(...)` a line at the board's prompt."""

    def __init__(self, board, chip):
        self.board, self.chip = board, chip
        self.transcript = []
        self.failures = []

    def _call(self, av, capture=False):
        status, out = self.board.exec("import keyerhost; keyerhost.main(%r)" % (av,))
        if capture:
            return status, out + "\n"
        if out:
            print(out)
        return status, None

    def pc(self, line):
        """`python3 tools/keyerhost.py ARGS` on the PC, mpremote replaced."""
        argv = shlex.split(line)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            status = keyerhost._pc_main(argv, call=self._call)
        out = buf.getvalue().rstrip("\n")
        self.transcript.append(("$ python3 tools/keyerhost.py " + line, out))
        self._show("$ python3 tools/keyerhost.py " + line, out)
        if status:
            self.fail("%r exited %s" % (line, status))
        return out

    def repl(self, line):
        """A line at the board's MicroPython prompt; prints its value as
        the REPL does when it is an expression."""
        try:
            compile(line, "<repl>", "eval")
            src = "_ = (%s)\nif _ is not None: print(repr(_))" % line
        except SyntaxError:
            src = line
        status, out = self.board.exec(src)
        self.transcript.append((">>> " + line, out))
        self._show(">>> " + line, out)
        if status:
            self.fail("%r raised on the board" % line)
        return out

    def _show(self, cmd, out):
        print(cmd)
        if out:
            print("    " + out.replace("\n", "\n    "))
        sys.stdout.flush()

    def fail(self, msg):
        self.failures.append(msg)
        print("FAIL: " + msg)

    def expect(self, got, want, what):
        if got != want:
            self.fail("%s: got %r, want %r" % (what, got, want))

    def check(self, cond, what):
        if not cond:
            self.fail(what)


# ---- the steps --------------------------------------------------------------

def step_boot(s):
    s.expect(s.pc("id"), "id 0x4B version 4", "id")
    c = s.chip
    s.check(c.clock_hz == 60000000, "the project clock is %r Hz, not 60 MHz" % c.clock_hz)
    s.check(c.reset_seen, "the chip never saw a clocked reset")
    s.expect(s.pc("mcid"), "tiles 3 front end version 2", "mcid")


def step_selftest(s):
    s.expect(s.pc("selftest"), "selftest passed, ISA version 4", "selftest")
    s.expect(s.pc("--core 1 selftest"), "selftest passed, ISA version 3", "selftest on tile 1")
    s.expect(s.pc("--core 2 selftest"), "selftest passed, ISA version 3", "selftest on tile 2")
    # --core K puts the tile select back afterwards (BUGS 142): this is tile 0 again
    s.expect(s.pc("id"), "id 0x4B version 4", "id after the --core commands")


def step_uart(s):
    """docs/info.md "How to test" step 2."""
    obs = pm.UartDecoder(pin=20, period=521)           # a logic analyser on uo[4]
    s.chip.observers.append(obs.on_cycle)
    s.expect(s.pc("load fw/uart.s -D TX=20"), "loaded 37 words", "load uart.s")
    s.expect(s.pc("pc 1 0F"), "pc1 = 0x0F", "pc 1")
    s.expect(s.pc("run 3"), "running [1, 1]", "run 3")
    s.repl("from machine import UART, Pin")
    s.repl("import keyerhost, time")
    s.repl("u = UART(1, baudrate=115200, tx=Pin(20), rx=Pin(37))")
    s.expect(s.repl('keyerhost.main(["push", "0", "48", "65", "6C", "6C", "6F"])'), "pushed 5", "push Hello")
    s.repl("time.sleep_ms(1)")
    s.expect(s.repl("u.read()"), "b'Hello'", "the board's UART receives")
    s.expect(s.repl('u.write(b"Keyer")'), "5", "u.write")
    s.repl("time.sleep_ms(1)")
    s.expect(s.repl('keyerhost.main(["pop", "1"])'), "4B 65 79 65 72", "the chip's UART receives")
    s.chip.observers.remove(obs.on_cycle)
    s.expect(bytes(obs.bytes), b"Hello", "the analyser on uo[4] (pin 20)")
    s.expect(obs.errors, [], "analyser errors on uo[4]")
    s.expect(s.chip.uart_errors(), [], "the board UART's errors")


def step_uartcap(s):
    """docs/info.md "How to test" step 3 (after step 2's load)."""
    s.expect(s.pc("run 1"), "running [1, 0]", "run 1")
    s.expect(s.pc("capture 5 1 0 1 40 40"), "armed", "capture arm")
    s.expect(s.pc("push 0 4B"), "pushed 1", "push 4B")
    s.repl("time.sleep_ms(5)")       # a person is slower: the 64 entries fill (4.4 ms), as on the board
    s.expect(s.pc("capture disarm"), "disarmed", "capture disarm")
    s.expect(s.pc("stop"), "stopped", "stop")
    lst = s.pc("capture listing --clock 60000000 --names 0=TX")
    s.check(lst.startswith("capture: group 5"), "capture listing header")
    dec = s.pc("capture decode uart --bit 0 --period 521 --clock 60000000")
    s.check("4B" in dec and "0 errors" in dec, "capture decode shows 4B and no errors")


I2C_PUSH = "01 03 02 4A A5 02 01 03 01 4B 04 01 02 03 00"


def step_i2c(s):
    """Two tiles on one bus (SEMANTICS 16.3, wired-AND): tile 0
    fw/i2c_master.s, tile 1 fw/pca9571.s moved to SCL uio2 / SDA uio3; the
    RP2350's pull-ups on GP27 and GP28 hold the lines high."""
    dec = pm.I2cDecoder(scl=2, sda=3)
    s.chip.observers.append(dec.on_cycle)
    s.repl("from machine import Pin")
    s.repl("import time")
    s.repl("scl = Pin(27, Pin.IN, Pin.PULL_UP); sda = Pin(28, Pin.IN, Pin.PULL_UP)")
    s.expect(s.pc("--core 0 load fw/i2c_master.s"), "loaded 139 words", "load i2c_master.s")
    s.expect(s.pc("--core 1 load fw/pca9571.s -D SCL=2 -D SDA=3"), "loaded 56 words", "load pca9571.s")
    # no `pc 0 0`: load starts both threads' PCs at 0 (BUGS 141), although
    # the UART step left tile 0's thread 0 stopped inside uart.s
    s.expect(s.pc("own 01 01 03 03 01 01 01 01 01 01 01 01 01 01"),
             "own 01 01 03 03 01 01 01 01 01 01 01 01 01 01", "own")
    s.expect(s.pc("--core 1 run 1"), "running [1, 0]", "run tile 1")
    s.expect(s.pc("--core 0 capture 0 C 4 C 8B 75"), "armed", "capture arm on tile 0")
    s.expect(s.pc("--core 0 run 1"), "running [1, 0]", "run tile 0")
    s.expect(s.pc("--core 0 push 0 " + I2C_PUSH), "pushed 15", "push the bytecode")
    s.repl("time.sleep_ms(2)")
    s.expect(s.pc("--core 0 pop 0"), "00 00 A5 00", "the controller's statuses and the byte read")
    s.expect(s.pc("--core 1 pop 0"), "A5", "the target's register")
    s.expect(s.pc("--core 0 capture disarm"), "disarmed", "capture disarm")
    s.expect(s.pc("--core 0 stop"), "stopped", "stop tile 0")
    out = s.pc("--core 0 capture decode i2c --clock 60000000")
    s.check("0x25 W ACK : A5 ACK" in out and "0x25 R ACK : A5 NACK" in out and "0 errors" in out,
            "the chip's own capture decodes the write and the read")
    s.chip.observers.remove(dec.on_cycle)
    s.expect(s.pc("reset"), "reset", "hard reset")
    s.expect(s.pc("own"), "own " + " ".join(["01"] * 14), "own after the reset: tile 0 owns every pin")
    got = [(t[0], t[1], t[2], t[3], [b for b, _ in t[4]], t[5]) for t in dec.transfers]
    s.expect(got, [("start", 0x25, 0, 0, [0xA5], "stop"), ("start", 0x25, 1, 0, [0xA5], "stop")],
             "the analyser on uio2/uio3")
    s.expect(dec.errors, [], "analyser errors on the I2C bus")


# ---- docs/DAY_ONE.md against a transcript --------------------------------------

CHECKED = ("$ python3 tools/keyerhost.py ", ">>> ")


def parse_entries(lines):
    """[(command, [output lines])] from transcript lines: a command is a
    line starting with "$ " or ">>> ", its output the lines up to the next."""
    out = []
    for ln in lines:
        if ln.startswith("$ ") or ln.startswith(">>> "):
            out.append((ln.rstrip(), []))
        elif out:
            out[-1][1].append(ln.rstrip("\n"))
    return [(c, o) for c, o in out]


def doc_entries(text):
    """The entries in the doc's ```console blocks."""
    entries, block = [], None
    for ln in text.splitlines():
        if ln.startswith("```"):
            if block is None and ln.strip() == "```console":
                block = []
            elif block is not None:
                entries += parse_entries(block)
                block = None
            continue
        if block is not None:
            block.append(ln)
    return entries


def _output_matches(want, got):
    """Doc output lines against the run's; a doc line "..." stands for any
    number of lines."""
    if not want:
        return not got
    if want[0].strip() == "...":
        return any(_output_matches(want[1:], got[k:]) for k in range(len(got) + 1))
    return bool(got) and want[0].rstrip() == got[0].rstrip() and _output_matches(want[1:], got[1:])


def check_doc(doc_text, transcript_lines):
    """Every keyerhost command and board prompt line in the doc's console
    blocks must appear in the transcript, in the same order, with the same
    output. Returns a list of problems."""
    run = parse_entries(transcript_lines)
    problems, i = [], 0
    for cmd, want in doc_entries(doc_text):
        if not cmd.startswith(CHECKED):
            continue                              # mpremote, pip: not emulated
        while want and not want[-1].strip():
            want = want[:-1]
        j = i
        while j < len(run) and not (run[j][0] == cmd and _output_matches(want, run[j][1])):
            j += 1
        if j == len(run):
            seen = [o for c, o in run if c == cmd]
            problems.append("%s: not in the transcript after entry %d with this output %r%s"
                            % (cmd, i, want, " (ran with %r)" % seen[:3] if seen else " (never ran)"))
            continue
        i = j + 1
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--micropython", default=os.environ.get("MICROPY", "micropython"))
    ap.add_argument("--op-cycles", type=int, default=4,
                    help="project clock cycles per GPIO operation (default 4: SCK halves of 8 cycles)")
    ap.add_argument("--heap", help="MicroPython heap size (its -X heapsize=, e.g. 320k); default the port's")
    ap.add_argument("--transcript", help="write what the judge sees to this file")
    ap.add_argument("--check-doc", metavar="DOC", help="check DOC's console blocks against the run's transcript")
    ap.add_argument("--transcript-in", metavar="FILE",
                    help="with --check-doc: check against this saved transcript instead of running")
    ap.add_argument("--only", nargs="*", choices=STEPS, help="steps to run (boot always runs)")
    a = ap.parse_args(argv)
    if a.check_doc and a.transcript_in:
        with open(a.check_doc) as f, open(a.transcript_in) as g:
            problems = check_doc(f.read(), g.readlines())
        for p in problems:
            print("DOC: " + p)
        print("%s: %s" % (a.check_doc, "matches the transcript" if not problems else "%d problems" % len(problems)))
        return 1 if problems else 0
    mp = shutil.which(a.micropython) or a.micropython
    if not os.path.exists(mp):
        print("MicroPython not found (%s): brew install micropython, or build the unix port "
              "(.github/workflows/dayone.yaml)" % a.micropython)
        return 2
    os.chdir(ROOT)
    steps = ["boot"] + [x for x in (a.only or STEPS) if x != "boot"]
    chip = chipmod.DemoBoardChip(op_cycles=a.op_cycles)
    board = BoardProcess(chip, mp, heap=a.heap)
    s = Session(board, chip)
    t0 = time.time()
    try:
        _, ver = board.exec("import sys; print(sys.implementation.name, sys.version)")
        print("board side: " + ver)
        s.check(ver.startswith("micropython") or a.micropython != "micropython", "the board side is not MicroPython")
        for name in steps:
            print("\n== %s" % name)
            c0, ops0 = chip.cycles, chip.ops
            globals()["step_" + name](s)
            print("   (%d chip cycles, %d GPIO operations)" % (chip.cycles - c0, chip.ops - ops0))
        # the board runs only the board half of the driver; listings and
        # decoders run on the PC (tools/keyerhost.py docstring, FACTS T50)
        _, pcs = board.exec("import sys; print('keyerhost_pc' in sys.modules)")
        s.check(pcs == "False", "the board imported tools/keyerhost_pc.py")
        _, mem = board.exec("import gc; gc.collect(); print(gc.mem_alloc(), gc.mem_free())")
        alloc, free = [int(x) for x in mem.split()]
        print("\nboard side heap after the steps: %d bytes in use, %d free" % (alloc, free))
    finally:
        board.close()
    for e in chip.errors + chip.uart_errors():
        s.fail("emulated board: " + e)
    lines = []
    for cmd, out in s.transcript:
        lines += [cmd + "\n"] + [x + "\n" for x in (out.split("\n") if out else [])]
    if a.transcript:
        with open(a.transcript, "w") as f:
            f.writelines(lines)
    if a.check_doc:
        with open(os.path.join(ROOT, a.check_doc) if not os.path.isabs(a.check_doc) else a.check_doc) as f:
            for p in check_doc(f.read(), lines):
                s.fail("DOC " + p)
    print("\n%d steps, %.0f s, %s" % (len(steps), time.time() - t0,
                                      "PASS" if not s.failures else "%d FAILURES" % len(s.failures)))
    for f in s.failures:
        print("  " + f)
    return 0 if not s.failures else 1


if __name__ == "__main__":
    sys.exit(main())
