"""The bench evening (docs/BENCH.md section 8) rehearsed on the golden model:
the doc's own command lines, run in its order, with their files chaining
from one command to the next, so that the evening at the board has no
surprise the model could have shown.

What is rehearsed. The ```sh blocks of BENCH 8.0 to 8.10 are read from the
doc itself. Every command is either rehearsed (REHEARSED, by section and a
pattern) or listed in NOT_REHEARSED with the reason;
test_every_command_is_rehearsed_or_listed fails on a command that is
neither. A rehearsed line runs as the doc writes it, with PORT replaced by
`model:evening` (keyerhost.open_serial gives the registered model
transport for it), BUILD by a rehearsal label, YOURFILE.mid by a made-up
three-note file written here (never any other MIDI file: D-060) and
SECONDS by the plan's length plus 15, as 8.7 says. `.venv/bin/python
tools/X.py ARGS` calls X.main(ARGS) in this process (keyerhost: _pc_main);
`.venv/bin/python -c` and `sigrok-cli` run as real subprocesses;
`caffeinate -i` is dropped.

The chip. One keyersim_n.KeyerN(3) (every tile 512 words: the FPGA build's
MEM512 default) for the whole evening, as the board is one chip, wired as
BENCH 8.1 leaves it: the jumper copies uo5's pad to ui7 every cycle; the
OLED is an I2C target at 0x3C on uio2/uio3 (protomodels.I2cSlaveModel,
which ACKs) with a small SSD1306 on top (its commands, horizontal
addressing, 128x64 RAM, lost at a power cycle) that also checks the SCL
period against FACTS_PROTOCOLS B3 (tcycle at least 2.5 us); the stick is
protomodels_ws2812.Ws2812Chain on uo2 with the datasheet windows (on uio1
from L1 to L2 of 8.5's LED version, a fresh one at each move, the display
power-cycled with it: both cables come out); the
uio pads have pull-ups (the FPGA's weak pull-ups), the ui pads read 0. The
"eye" that answers 8.2's and 8.3's questions looks at those models: the
display shows a step when the RAM equals the step's frame and no SCL
period was short; the stick shows a colour when its last frame's first 4
LEDs are that colour (a high time between the windows is read as the
nearer one, a stick with its threshold half way).

The AD3. Where a tool starts `bash tools/wf_capture.sh NAME SECONDS RATE`
or `tools/wf_capture_buf.sh NAME SECONDS` (subprocess.Popen in
bench_catalogue, bench_faults and bench_sle44xx; 8.4, 8.7 and 8.8 from the
shell), a stand-in records the model's pads and writes captures/wf/NAME.csv
in WaveForms' layout (comment lines, a blank line, `Time (s),DIO  4,...`,
Record-mode times centred on 0, buffer times from the trigger), the
columns the workspace has: a workspace in the repo is read (its channels;
tools/wf/keyer_bench.dwf3work holds DIO 4 to 0), one the doc's section 8
tells Ahan to save before the command (`Save Workspace As` / `saved as`)
has all sixteen, and any other is refused as the real script refuses it.
DIO lines are BENCH 8.1's: 0 uo3 (MIDI), 1 uo4 (buzzer), 2 uo2 (stick), 3
and 4 uio2 and uio3 (OLED), 5 uio0, 6 uo5, 7 to 15 the bench set of 7.1.
Record mode samples at the asked rate from a phase of 370 ns; the buffered
mode is the workspace's (bench_marathon.BUFFERS: 100 MS/s with 5 us, or
10 MS/s with 100 us, before the first fall of DIO 6; bench_devices' and
bench_usb's WORKSPACES, 8.11 and 8.12: 25 MS/s with 10 us before the
first rise of DIO 2 or DIO 9), 32 Ki samples, and a buffered capture ends
by itself once its buffer is full, as the real script does.
Everything is written under a temporary "shadow repo" (symlinks to tools,
fw, docs and .venv; its own captures/ with song/ and wf/, as the bench
Mac's checkout has them); the tools' ROOT and output paths are pointed at
it, so nothing lands in the repo.

Time. The model runs about 35,000 cycles a second here (three tiles, one
running), so real time is scaled; every scaling:
- time.time and time.sleep in bench_catalogue, bench_faults, bench_sle44xx
  and bench_marathon, and the clock of song.play and bench_multi.run_n3/
  run_n2, are virtual: the model's cycles at 50 MHz plus the part of every
  sleep that is skipped. A sleep runs the model for at most 0.5 ms (25,000
  cycles; the chip is stopped or waiting in every such sleep) and skips the
  rest; `sleep 8` in a shell line is such a sleep. For `--live`, a sleep
  runs up to the case's length plus 0.4 ms, as its wait needs the run.
- A Record-mode capture lasts SECONDS of virtual time, but the model stops
  at the case's run plus 10 % and 20,000 cycles after the firmware starts
  (the tools' run_board are wrapped to tell the stand-in the case), so the
  CSV holds that much, not SECONDS x RATE samples. A capture started from
  the shell ends when the command after it ends.
- 8.2: bench_rates.I2C_QS is cut to (40, 30): 325 kHz (shown) and 403 kHz
  (124 cycles a period, under tcycle, so not shown); the full sweep's first
  steps take minutes each here.
- 8.4: `record` gets `--height 32` (a 128x32 frame: 46 writes, not 89).
- 8.5: `--live 20 --every 3` runs as `--live 2 --every 3`. The MIDI
  version: bench_faults.MIDI_LEAD_S is 30 ms, not 50 ms; the melody is
  8.7's; `--delay 4` runs as `--delay 1`.
- 8.6: tdm_audio and wiegand, which the doc names in prose after ir_rc6's
  line, run with ir_rc6's line and the id replaced.
- 8.7 and 8.8: song.plan_file's lead-in is 30 ms, not 0.5 s; the melody
  is three 32 ms notes and a program change.
- 8.11: `--height 32 --tone-seconds 0.02` (a 128x32 frame, a 20 ms
  tone).
- 8.12: the texts `ab `, `cd` and ` e` (`--text1`, `--text2`,
  `--text3`). The Mac is a stand-in (protomodels_usb_mac.MacHost, the
  usb_hid_keyboard judge's host): it enumerates when 8.12 says the
  breakout is plugged in, polls endpoint 1 every 0.25 ms (a Mac's
  interval is not in FACTS; the endpoint asks for 10 ms), types what the
  reports say and answers Caps Lock with SET_REPORT; `ioreg` is its
  imitation of the listing, and the "eye" that answers whether TextEdit
  shows the text reads what the stand-in typed. The pads are as U1 to
  U12 leave them (uio4 low with no pull-up, uio5 on the 1.5 kohm) and go
  back to the pull-ups after.
- 8.10: a sample of four plan rows (record, buffered, buffered10 and
  seven_segment, the predicted fail) through a copy of the plan holding
  only them; KEYER_REHEARSAL_ALL=1 runs the whole plan (docs/
  bench_marathon.json, 60 rows, more than an hour here), and
  KEYER_REHEARSAL_ROWS=ID,ID,... the rows named.

Not shown by the model: the bridge's speed (115,200 baud: the model's SPI
takes a few cycles a bit, so a song loop is a few hundred cycles, not 6 ms;
the table at the end gives each command's round trips and request bytes
and their time at 2 ms a round trip and 115,200 baud; a loop that polls
until something happens polls as often as the model lets it, so for 8.4,
8.7 and 8.8 that is the load of the model's run, not the board's), the
WaveForms app itself, the real display's and stick's
thresholds, the FPGA's pull-up rise times (8.6 item 3).

Without KEYER_REHEARSAL=1 only the quick checks run (the doc's commands
against the two lists, the pad vector, the stand-in's CSV), so the
`pytest tools/` suite stays short. The evening, about 26 minutes:

    KEYER_REHEARSAL=1 python3 -m pytest tools/test_bench_rehearsal.py -q -s   # the table at the end
    KEYER_REHEARSAL_ALL=1 python3 -m pytest tools/test_bench_rehearsal.py -q -s -k marathon

SPDX-License-Identifier: Apache-2.0
"""

import bisect
import builtins
import contextlib
import functools
import io
import json
import math
import os
import re
import shlex
import subprocess
import sys
import time as _time
import zlib

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
for _p in (HERE, os.path.join(HERE, "judges")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bench  # noqa: E402
import bench_catalogue as bc  # noqa: E402
import bench_devices as bdev  # noqa: E402
import bench_faults as bf  # noqa: E402
import bench_marathon as bmara  # noqa: E402
import bench_multi as bmulti  # noqa: E402
import bench_rates as brates  # noqa: E402
import bench_replay as brep  # noqa: E402
import bench_sle44xx as bs  # noqa: E402
import bench_usb as busb  # noqa: E402
import keyerhost as kh  # noqa: E402
import proto_judge as pj  # noqa: E402
import protomodels as pm  # noqa: E402
import protomodels_usb_mac as umac  # noqa: E402
import protomodels_ws2812 as ws  # noqa: E402
import song  # noqa: E402
import trace_svg  # noqa: E402
from keyersim_n import KeyerN, ModelTransport  # noqa: E402

BENCH_MD = os.path.join(REPO, "docs", "BENCH.md")
CLK = 50_000_000
PORT_NAME = "evening"
PORT = "model:" + PORT_NAME
BUILD = "rehearsal-model N=3"
ALL = bool(os.environ.get("KEYER_REHEARSAL_ALL"))
EVENING = ALL or bool(os.environ.get("KEYER_REHEARSAL"))

# BENCH 8.1 / 7.1: AD3 DIO -> bit of KeyerN.pad() (uio 0-7, ui 8-15, uo[7:2] 18-23)
DIO_PAD = {0: 19, 1: 20, 2: 18, 3: 2, 4: 3, 5: 0, 6: 21, 7: 22, 8: 23, 9: 4, 10: 5, 11: 6, 12: 7,
           13: 11, 14: 12, 15: 13}
REC_MASK = sum(1 << b for b in DIO_PAD.values())
SLEEP_CAP_S = 0.0005
SONG_LEAD_S = 0.03
PHASE_NS = 370.0
BUF_SAMPLES = 32 * 1024
SAMPLE_ROWS = ["tdm_audio", "flexray", "adf435x", "seven_segment"]    # record, buffered, buffered10, the fail
ROWS = [r for r in os.environ.get("KEYER_REHEARSAL_ROWS", "").split(",") if r]

# ---------------------------------------------------------------- the doc's commands

# (section, pattern on the command): rehearsed
REHEARSED = {
    "mcid": ("8.0", r"tools/keyerhost\.py --serial PORT mcid$"),
    "oled_rates": ("8.2", r"tools/bench_rates\.py .* oled$"),
    "ws_margin": ("8.3", r"tools/bench_rates\.py .* ws$"),
    "record": ("8.4", r"wf_capture\.sh replay_rec .*bench_replay\.py .* record "),
    "replay": ("8.4", r"wf_capture\.sh replay_rep .*bench_replay\.py .* replay$"),
    "compare": ("8.4", r"bench_replay\.py compare "),
    "fault_lin": ("8.5", r'bench_faults\.py lin --serial PORT --build "BUILD"$'),
    "fault_midi": ("8.5", r'bench_faults\.py midi --serial PORT --build "BUILD"$'),
    "trace": ("8.5", r"tools/trace_svg\.py captures/wf/fault_lin\.csv "),
    "live": ("8.5", r'bench_faults\.py lin .* --live \d+ --every \d+$'),
    "ws_led": ("8.5", r'bench_faults\.py --ws2812 --serial PORT --build "BUILD"$'),
    "ws_live": ("8.5", r'bench_faults\.py --ws2812 --serial PORT --build "BUILD" --live \d+ --every \d+$'),
    "midi_flip": ("8.5", r'bench_faults\.py --midi YOURFILE\.mid --serial PORT --build "BUILD"$'),
    "midi_clean": ("8.5", r"song\.py check captures/wf/flip_song\.csv .*--midi-ch 3 "),
    "midi_changed": ("8.5", r"song\.py check captures/wf/flip_song\.csv .*--midi-ch 5 "),
    "midi_delay": ("8.5", r'bench_faults\.py --midi YOURFILE\.mid --serial PORT --build "BUILD" --delay \d+$'),
    "catalogue": ("8.6", r"bench_catalogue\.py ir_rc6 --serial PORT$"),
    "flexray": ("8.6", r"bench_catalogue\.py flexray --serial PORT --buffered"),
    "sle44xx": ("8.6", r"bench_sle44xx\.py --serial PORT$"),
    "song_plan": ("8.7", r"song\.py plan YOURFILE\.mid"),
    "song_play": ("8.7", r"wf_capture\.sh mine .*song\.py play "),
    "song_check": ("8.7", r"song\.py check captures/wf/mine\.csv"),
    "n3": ("8.8", r"wf_capture\.sh n3_mine .*bench_multi\.py n3 "),
    "n3_vcd": ("8.8", r"-c .*write_vcd\('captures/wf/n3_mine\.vcd'"),
    "n3_can": ("8.8", r"^sigrok-cli -i captures/wf/n3_mine\.vcd"),
    "n3_check": ("8.8", r"song\.py check captures/wf/n3_mine\.csv"),
    "marathon": ("8.10", r"bench_marathon\.py run --serial PORT"),
    "devices": ("8.11", r'bench_devices\.py --serial PORT --build "BUILD"$'),
    "usb": ("8.12", r'bench_usb\.py --serial PORT --build "BUILD"$'),
}
NOT_REHEARSED = [
    ("8.0", r"^git describe", "names the commit the bitstream is built from; the rehearsal's BUILD is a label"),
    ("8.0", r"fpga/tangprimer25k/build\.sh", "the FPGA build (yosys, nextpnr, gowin_pack): no hardware question"),
    ("8.0", r"^openFPGALoader", "loads the Dock: hardware only"),
    ("8.5", r"^open captures/bench/fault_lin\.svg", "opens the picture in macOS's viewer; the rehearsal checks "
                                                     "the file trace_svg wrote"),
    ("8.7", r"^bench 8\.7$", "the GarageBand shot (tools/bench_garageband.py run, F-023): its transfer and the "
                              "W4-out refusal run on the model in tools/test_bench_garageband.py; GarageBand is the Mac's"),
    ("8.11", r"^git add bench_results$", "stages the run's files for the session's commit; the rehearsal "
                                         "checks the files under its shadow repo"),
    ("8.12", r"^openFPGALoader", "loads the Dock (keyer_usb.fs before, keyer.fs after): hardware only; the "
                                 "rehearsal sets the pads as U1 to U8 leave them"),
    ("8.12", r"^git add bench_results$", "stages the run's files for the session's commit"),
    ("8.13", r"^bench 8\.13$", "loads the 60 MHz bitstream and records TX+ through the WaveForms app: hardware only. "
                               "Its check runs on the model's frame in tools/test_bench_eth60.py"),
    ("8.14", r"^bench 8\.14$", "the AD3's triggered buffer through the WaveForms app; added after the rehearsal's "
                               "evening (2026-12-27). Its judges run on the model in tools/test_bench_i2c400.py"),
    ("8.15", r"^bench 8\.15$", "the AD3 plays the patterns through the WaveForms app: hardware only. The patterns, "
                               "the replays that predict each row and the script are in tools/test_bench_rx.py"),
    ("8.16", r"^bench 8\.16$", "the dock's Ethernet port, a cut cable and the AD3 through the WaveForms app: hardware only. "
                               "The run's checks, on the model's frame and link pulse and on capture files written here, "
                               "are in tools/test_bench_ethport.py"),
    ("8.16", r"^sudo tcpdump", "tcpdump on the dock's interface, typed by Ahan (it asks for his password); the file it "
                               "writes is judged in tools/test_bench_ethport.py"),
    ("8.17", r"^bench 8\.17$", "loads the 60 MHz bitstream and moves the AD3's buffer through the WaveForms app: hardware "
                               "only. Its checks run on the model's link pulses in tools/test_bench_ethport.py"),
]


def section8():
    with open(BENCH_MD) as f:
        text = f.read()
    start = text.index("## 8. The bench evening")
    end = text.find("\n## 9", start)
    return text[start:end if end > 0 else len(text)]


def doc_commands():
    """[(section, command, position in section 8)] for every line of every
    ```sh block of section 8."""
    sec = section8()
    heads = [(m.start(), m.group(1)) for m in re.finditer(r"^### (8\.\d+)", sec, re.M)]
    out = []
    for m in re.finditer(r"```sh\n(.*?)```", sec, re.S):
        name = [h for p, h in heads if p < m.start()]
        for ln in m.group(1).splitlines():
            if ln.strip():
                out.append((name[-1] if name else "8", ln.strip(), m.start()))
    return out


def _matches(table, sect, cmd):
    return [e for e in table if e[0] == sect and re.search(e[1], cmd)]


def _rehearsed(sect, cmd):
    return _matches(list(REHEARSED.values()), sect, cmd)


def doc_cmd(sect, pattern):
    """The one command of `sect` that REHEARSED's `pattern` matches, and its
    position in section 8."""
    got = [(c, p) for s, c, p in doc_commands() if s == sect and re.search(pattern, c)]
    assert len(got) == 1, "BENCH %s: %d commands match %r" % (sect, len(got), pattern)
    return got[0]


def doc_saves():
    """{workspace file name: position in section 8} for each workspace the
    section tells Ahan to save."""
    out = {}
    for m in re.finditer(r"(?:[Ss]ave\s+(?:the\s+)?[Ww]orkspace\s+[Aa]s|saved\s+as)\s+`tools/wf/([^`]+)`",
                         section8()):
        out.setdefault(m.group(1), m.start())
    return out


# ---------------------------------------------------------------- the bench's parts

class View:
    """What a protocol model reads of the chip: its pads (read once a
    cycle) and the evening's own cycle count (KeyerN.reset() sets the
    chip's to 0; a stick or display does not see that)."""
    __slots__ = ("m", "cycle", "_pad")

    def __init__(self, m):
        self.m, self.cycle, self._pad = m, 0, 0

    def pad(self):
        return self._pad

    @property
    def ext_uio(self):
        return self.m.ext_uio

    @ext_uio.setter
    def ext_uio(self, v):
        self.m.ext_uio = v


SSD_ARGS = {0x81: 1, 0xA8: 1, 0xD3: 1, 0xD5: 1, 0xD9: 1, 0xDA: 1, 0xDB: 1, 0x8D: 1, 0x20: 1, 0x21: 2, 0x22: 2}


class Oled:
    """The SSD1306 module at 0x3C on uio2 (SCL) and uio3 (SDA), as far as
    the rehearsal needs it (FACTS M11, M12 for the commands bench.py
    sends; FACTS_PROTOCOLS B3 for tcycle)."""

    def __init__(self, clk_hz):
        self.bus = pm.I2cSlaveModel(scl=2, sda=3, address=bench.OLED_ADDR, min_high=1, min_low=1)
        self.min_period = int(math.ceil(2.5e-6 * clk_hz))
        self.short = []                 # (cycle, SCL period) under tcycle
        self._scl, self._rise = 1, None
        self.done = 0
        self.power_cycle()

    def power_cycle(self):
        """VCC pulled and put back (8.4 step 2): settings and picture lost."""
        self.sync()
        self.ram = [0] * 1024
        self.on = self.pump = False
        self.mode, self.cols, self.pages = 2, (0, 127), (0, 7)
        self.col = self.page = 0

    def on_cycle(self, v):
        self.bus.on_cycle(v)
        scl = (v._pad >> 2) & 1
        if scl and not self._scl:
            if self._rise is not None and v.cycle - self._rise < self.min_period:
                self.short.append((v.cycle, v.cycle - self._rise))
            self._rise = v.cycle
        self._scl = scl

    def sync(self):
        """Apply the writes received since the last call. I2cSlaveModel
        stores a write's first byte (here the control byte) as its memory
        pointer and the rest in the transfer, each advancing the pointer by
        one; a transfer's own second field is the pointer before it. So the
        control byte of write i is the pointer after it (the next write's
        second field, or the pointer now) less its length."""
        tr = self.bus.transfers
        for i in range(self.done, len(tr)):
            kind, _, data = tr[i]
            if kind != "w":
                continue
            after = tr[i + 1][1] if i + 1 < len(tr) else self.bus.ptr
            ctrl = (after - len(data)) & 0xFF
            if ctrl == bench.CTRL_CMD:
                self._commands(list(data))
            elif ctrl == bench.CTRL_DATA:
                for b in data:
                    self._data(b)
        self.done = len(tr)

    def _commands(self, c):
        i = 0
        while i < len(c):
            op, n = c[i], SSD_ARGS.get(c[i], 0)
            a = c[i + 1:i + 1 + n]
            i += 1 + n
            if op == 0xAF:
                self.on = True
            elif op == 0xAE:
                self.on = False
            elif op == 0x8D and a:
                self.pump = bool(a[0] & 0x04)
            elif op == 0x20 and a:
                self.mode = a[0] & 3
            elif op == 0x21 and len(a) == 2:
                self.cols, self.col = (a[0] & 127, a[1] & 127), a[0] & 127
            elif op == 0x22 and len(a) == 2:
                self.pages, self.page = (a[0] & 7, a[1] & 7), a[0] & 7

    def _data(self, b):
        self.ram[self.page * 128 + self.col] = b
        if self.col < self.cols[1]:
            self.col += 1
            return
        self.col = self.cols[0]
        if self.mode == 0:
            self.page = self.page + 1 if self.page < self.pages[1] else self.pages[0]

    def shows(self, text):
        self.sync()
        return self.on and self.pump and self.ram == bench.oled_frame(text, 64)

    def dark(self):
        self.sync()
        return not (self.on and self.pump)


class VirtualTime:
    """`time` for the tools: the model's cycles plus what sleeps skipped."""

    def __init__(self, ev):
        self.ev, self.skipped, self.cap_s = ev, 0.0, SLEEP_CAP_S

    def time(self):
        return self.ev.cycles / CLK + self.skipped

    def sleep(self, s):
        n = int(min(max(0.0, s), self.cap_s) * CLK)
        self.ev.run(n)
        self.skipped += max(0.0, s - n / CLK)

    def __getattr__(self, name):
        return getattr(_time, name)


class ModelPort(ModelTransport):
    """The transport `open_serial("model:evening")` gives: the evening's
    chip, every cycle through the bench's parts."""

    def __init__(self, ev, clock_hz):
        ModelTransport.__init__(self, ev.m, on_cycle=ev.on_cycle)
        self.clock_hz = clock_hz
        self.ev = ev
        ev.opened += 1

    async def xfer(self, cmd, data):
        self.ev.link[0] += 1
        return (await self._batch([(cmd, data)]))[0]

    async def xfer_batch(self, ops):
        """As the bridge: several transactions in one round trip."""
        self.ev.link[0] += 1
        return await self._batch(ops)

    async def _batch(self, ops):
        out = []
        for cmd, data in ops:
            self.ev.link[1] += 4 + len(data)
            out.append(await ModelTransport.xfer(self, cmd, data))
        return out

    def close(self):
        pass


class Workspace:
    """The channels (and, buffered, the rate and trigger) of a WaveForms
    workspace, as the stand-in uses them."""

    def __init__(self, path, ev):
        self.path, self.name = path, os.path.basename(path)
        self.buffer = next(((r, pre) for _, (r, w, pre) in bmara.BUFFERS.items()
                            if os.path.basename(w) == self.name), None)
        self.trig = (DIO_PAD[6], "fall")             # 8.6's and 8.10's buffers: DIO 6 falling
        new = dict(bdev.WORKSPACES, **busb.WORKSPACES).get(self.name)
        if new:                                       # 8.11's and 8.12's: what the doc tells Ahan to set
            assert new["samples"] == BUF_SAMPLES, new
            self.buffer = (new["rate"], new["pre_us"])
            self.trig = (DIO_PAD[new["trig_dio"]], new["edge"])
        if os.path.exists(path):
            with open(path, "rb") as f:
                raw = f.read()
            ini = zlib.decompress(raw[raw.index(b"\x78\x9c"):]).decode("latin-1")
            self.channels = [int(v) for v in re.findall(r"^logic0\.channels\.\d+\.pin\.val=(\d+)$", ini, re.M)]
            self.source = "the repo's file"
        elif self.name in ev.saves and ev.saves[self.name] < ev.doc_pos:
            self.channels = list(range(16))
            self.source = "saved on the evening (BENCH 8, all sixteen channels)"
        else:
            raise FileNotFoundError("no workspace %s: save it once from the GUI (the real script stops here)"
                                    % os.path.relpath(path, ev.root))


class Capture:
    """One run of tools/wf_capture.sh or wf_capture_buf.sh, on the model's
    pads. As a Popen object: wait() and poll()."""

    def __init__(self, ev, script, name, seconds, rate, env, log=None):
        self.ev, self.name, self.seconds, self.log = ev, name, float(seconds), log
        self.buffered = script.endswith("wf_capture_buf.sh")
        default = "keyer_catalogue_fast.dwf3work" if self.buffered else "keyer_bench.dwf3work"
        ws_path = env.get("KEYER_WF_WORKSPACE") or os.path.join(ev.root, "tools", "wf", default)
        self.out = os.path.join(ev.root, "captures", "wf")
        os.makedirs(self.out, exist_ok=True)
        self.status = os.path.join(self.out, name + ".status")
        self.csv = os.path.join(self.out, name + ".csv")
        for p in (self.status, self.csv):
            if os.path.exists(p):
                os.remove(p)
        self.returncode = None
        self.lines = ["device Discovery3 (rehearsal stand-in) connected true"]
        try:
            self.ws = Workspace(ws_path, ev)
        except FileNotFoundError as e:
            self.lines = [str(e)]
            self.returncode = 1
            self._flush()
            return
        if self.buffered:
            if self.ws.buffer is None:
                raise AssertionError("the rehearsal knows no buffer setting for %s" % self.ws.name)
            self.rate, self.pre_us = self.ws.buffer
            dio = next(d for d, b in DIO_PAD.items() if b == self.ws.trig[0])
            self.lines.append("mode Repeated, %d samples at %d Hz, trigger DIO %d %s (%s)"
                              % (BUF_SAMPLES, self.rate, dio, self.ws.trig[1], self.ws.source))
            self.lines.append("armed")
        else:
            self.rate = float(rate)
            self.lines.append("recording %d samples at %d Hz (%s)" % (round(self.seconds * self.rate), self.rate,
                                                                         self.ws.source))
        self.c0 = ev.cycles
        self.v0 = ev.vt.time()
        self._scan = 1
        ev.start_recording()
        self.tail = ev.ad3_tail
        ev.ad3_tail = None
        ev.capture_log.append(self)
        self._flush()

    def _flush(self):
        with open(self.status, "w") as f:
            f.write("\n".join(self.lines) + "\n")
        if self.log:
            with open(self.log, "w") as f:
                f.write("\n".join(self.lines) + "\n")

    def _trigger(self):
        """The cycle of the workspace's trigger edge after the start, or None."""
        bit, edge = self.ws.trig
        want = 1 if edge == "rise" else 0
        rec = self.ev.rec
        for i in range(max(1, self._scan), len(rec)):
            c, p = rec[i]
            if c >= self.c0 and (rec[i - 1][1] >> bit) & 1 != want and (p >> bit) & 1 == want:
                return c
        self._scan = len(rec)
        return None

    def _window(self, trig):
        t0 = trig - int(round(self.pre_us * 1e-6 * CLK))
        return t0, t0 + int(math.ceil(BUF_SAMPLES * CLK / self.rate))

    def poll(self):
        """A buffered capture ends by itself once its buffer is full (the
        trigger and the samples after it) or its SECONDS are over, as the
        real script does."""
        if self.returncode is None and self.buffered:
            trig = self._trigger()
            if trig is not None and self.ev.cycles >= self._window(trig)[1]:
                self.finish()
            elif trig is None and self.ev.vt.time() - self.v0 > self.seconds:
                self.finish()
        return self.returncode

    def wait(self):
        """Record to the end (the case's run, or SECONDS of virtual time if
        that comes first), export, close."""
        if self.returncode is not None:
            return self.returncode
        ev = self.ev
        left = self.seconds - (ev.vt.time() - self.v0)
        end = ev.cycles + max(0, int(left * CLK))
        if self.tail is not None:
            end = min(end, ev.cycles + self.tail)
        ev.run(end - ev.cycles)
        return self.finish()

    def finish(self):
        """The export, the recording up to now (the shell's capture ends
        with the command after it); SECONDS of virtual time at most."""
        ev = self.ev
        if self.returncode is not None:
            return self.returncode
        c1 = ev.cycles
        over = (ev.vt.time() - self.v0) - self.seconds
        if over > 0:
            c1 = max(self.c0, c1 - int(over * CLK))
            self.lines.append("note: SECONDS ran out %.3f s (virtual) before the command ended" % over)
        if self.buffered:
            trig = self._trigger()
            if trig is None:
                self.lines.append("error no trigger within %g s" % self.seconds)
                self.returncode = 1
                ev.stop_recording()
                self._flush()
                return 1
            t0, t1 = self._window(trig)
            if ev.cycles < t1:
                ev.run(t1 - ev.cycles)
            n = write_csv(self.csv, ev.rec, t0, self.rate, self.ws.channels, BUF_SAMPLES, -self.pre_us * 1e-6,
                          0.0)
        else:
            n = int((c1 - self.c0) * self.rate / CLK)
            write_csv(self.csv, ev.rec, self.c0, self.rate, self.ws.channels, n, None, PHASE_NS)
        ev.stop_recording()
        self.lines += ["captured %d samples at %d Hz" % (n, self.rate), "exported %s" % self.csv, "done"]
        self.returncode = 0
        self._flush()
        return 0


def write_csv(path, rec, c0, rate, chans, n, t_first, phase_ns):
    """A WaveForms Logic CSV of `n` samples of the pads from cycle c0 (plus
    the phase) at `rate`. Times: Record mode centred on 0 (t_first None),
    else from t_first in steps."""
    cyc = [c for c, _ in rec]
    step = CLK / rate
    i = max(0, bisect.bisect_right(cyc, c0) - 1)
    cache = {}
    lines = ["#Digilent WaveForms Logic Analyzer Acquisition", "#Device Name: Discovery3 (rehearsal stand-in, "
             "golden model)", "#Sample rate: %gHz" % rate, "#Samples: %d" % n, "",
             "Time (s)," + ",".join("DIO %2d" % ch for ch in chans)]
    bits = [DIO_PAD[ch] for ch in chans]
    for k in range(n):
        c = c0 + (phase_ns * CLK / 1e9 + k * step)
        while i + 1 < len(rec) and rec[i + 1][0] <= c:
            i += 1
        p = rec[i][1]
        s = cache.get(p)
        if s is None:
            s = cache[p] = ",".join("1" if (p >> b) & 1 else "0" for b in bits)
        t = (k + 1) / rate - n / (2 * rate) if t_first is None else t_first + k / rate
        lines.append("%.10g,%s" % (t, s))
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    return n


class FakeSubprocess:
    """`subprocess` for bench_catalogue, bench_faults and bench_sle44xx:
    Popen of the WaveForms scripts gives the stand-in."""

    def __init__(self, ev):
        self.ev = ev

    def Popen(self, args, cwd=None, env=None, **kw):     # noqa: N802 (subprocess's name)
        script = os.path.basename(args[1])
        assert args[0] == "bash" and script in ("wf_capture.sh", "wf_capture_buf.sh"), args
        return Capture(self.ev, script, args[2], args[3], args[4] if len(args) > 4 else 500000, env or {})

    def __getattr__(self, name):
        return getattr(subprocess, name)


class Evening:
    """The bench of BENCH 8.1 around one KeyerN(3), and the command runner."""

    def __init__(self, root):
        self.root = root
        self.m = KeyerN(3)
        self.m.ext_uio = 0xFF
        self.view = View(self.m)
        self.oled = Oled(CLK)
        self.stick = ws.Ws2812Chain(pin=18, **ws.cycles_from_ns(1e9 / CLK))
        self.cycles = 0
        self.rec, self.recording, self.rec_last = [], 0, None
        self.vt = VirtualTime(self)
        self.ad3_tail = None
        self.capture_log = []
        self.saves = doc_saves()
        self.doc_pos = 0
        self.opened = 0
        self.report = []
        self.link = [0, 0]                 # round trips and request bytes, as the bridge would carry them
        self.eye_log = []
        self.eye = None
        self.extras = []                   # more parts on the bench: f(evening) every cycle (8.12's Mac)
        self.mac = None
        self._port = ModelPort(self, CLK)

    # -- the chip, every cycle
    def on_cycle(self, m):
        # m.pad() from the pads the model computed at the end of its last
        # step (KeyerN._last_pads, "the pads during the coming cycle"): the
        # crossbar is not evaluated again (test_pad_is_the_models checks it)
        uo, out, oe = m._last_pads
        hi = ((m.ext_ui & 0xFF) << 8) | ((uo & 0xFC) << 16)
        v = self.view
        v.cycle = self.cycles
        v._pad = ((out & oe) | (m.ext_uio & ~oe)) & 0xFF | hi
        self.oled.on_cycle(v)
        self.stick.on_cycle(v)
        for x in self.extras:
            x(self)
        pad = ((out & oe) | (m.ext_uio & ~oe)) & 0xFF | hi            # with the devices' drive
        b = (pad >> 21) & 1                                   # the jumper: uo5 into ui7 (W4)
        if (m.ext_ui >> 7) & 1 != b:
            m.ext_ui = (m.ext_ui & 0x7F) | (b << 7)
        if self.recording:
            p = pad & REC_MASK
            if p != self.rec_last:
                self.rec.append((self.cycles, p))
                self.rec_last = p
        self.cycles += 1
        if not self.cycles & 0xFFFFF:
            m.pad_events.clear()                              # the model's own pad log, unused here

    def run(self, n):
        self._port._steps(max(0, int(n)))

    def start_recording(self):
        if not self.recording:
            p = self.m.pad() & REC_MASK
            self.rec = [(self.cycles, p)]
            self.rec_last = p
        self.recording += 1

    def stop_recording(self):
        self.recording -= 1
        if not self.recording:
            self.rec, self.rec_last = [], None

    def port(self, clock_hz):
        return ModelPort(self, clock_hz)

    # -- the eye (8.2, 8.3)
    def answer(self, prompt=""):
        assert self.eye is not None, "a tool asked %r with no eye set" % prompt
        yes = self.eye(prompt)
        self.eye_log.append((prompt.strip(), yes))
        print("%s %s" % (prompt, "y" if yes else "n"))
        return "y" if yes else "n"

    # -- commands
    def subst(self, line, extra=None):
        for k, v in dict({"PORT": PORT, "BUILD": BUILD}, **(extra or {})).items():
            line = re.sub(r"\b%s\b" % re.escape(k), v, line)
        return line

    def run_line(self, line, pos, extra=None, argv_edit=None, scaling=""):
        """One doc line. Returns (exit status, output)."""
        self.doc_pos = pos
        doc = line
        line = self.subst(line, extra)
        self.link = [0, 0]
        t = _time.time()
        out = io.StringIO()
        m = re.match(r"^\((.*)&\);\s*sleep (\d+);\s*(.*)$", line)
        with contextlib.redirect_stdout(Tee(out)):
            if m:
                cap = self._shell_capture(m.group(1))
                self.vt.sleep(float(m.group(2)))
                rc = self._simple(m.group(3), argv_edit)
                if cap.returncode is None:
                    cap.finish()
                elif cap.returncode:
                    print("the capture failed: %s" % " / ".join(cap.lines))
                    rc = rc or 1
            else:
                rc = self._simple(line, argv_edit)
        rt, nb = self.link
        self.report.append((doc, rc, _time.time() - t, scaling, rt, nb))
        return rc, out.getvalue()

    def _shell_capture(self, text):
        toks = shlex.split(text)
        env, log = {}, None
        while "=" in toks[0] and not toks[0].startswith("bash"):
            k, _, v = toks.pop(0).partition("=")
            env[k] = v.replace("$PWD", self.root)
        if ">" in toks:
            k = toks.index(">")
            log = os.path.join(self.root, toks[k + 1])
            toks = toks[:k]
        assert toks[0] == "bash" and toks[1] in ("tools/wf_capture.sh", "tools/wf_capture_buf.sh"), toks
        if log and not os.path.isdir(os.path.dirname(log)):
            raise AssertionError("the shell cannot write %s: no such directory" % os.path.relpath(log, self.root))
        return Capture(self, toks[1], toks[2], toks[3], toks[4] if len(toks) > 4 else 500000, env, log)

    def _simple(self, line, argv_edit):
        toks = shlex.split(line)
        if toks[:2] == ["caffeinate", "-i"]:
            toks = toks[2:]
        if toks[0] == "sigrok-cli" or toks[:2] == [".venv/bin/python", "-c"]:
            p = subprocess.run(toks, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               universal_newlines=True, timeout=600)
            print(p.stdout, end="")
            return p.returncode
        assert toks[0] == ".venv/bin/python" and toks[1].startswith("tools/"), toks
        mod = os.path.basename(toks[1])[:-3]
        argv = toks[2:]
        if argv_edit:
            argv = argv_edit(argv)
        print("$ %s %s" % (toks[1], " ".join(argv)))
        module = sys.modules.get(mod) or __import__(mod)
        main = module._pc_main if mod == "keyerhost" else module.main
        try:
            rc = main(argv)
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
        return rc or 0


class Tee(io.TextIOBase):
    def __init__(self, buf):
        self.buf, self.real = buf, sys.__stdout__

    def write(self, s):
        self.buf.write(s)
        self.real.write(s)
        return len(s)

    def flush(self):
        self.real.flush()


# ---------------------------------------------------------------- the fixture

def _tail_board(fn, cycles):
    @functools.wraps(fn)
    def w(*a, **k):
        EV[0].ad3_tail = int(cycles(*a) * 1.1) + 20_000
        return fn(*a, **k)
    return w


EV = []


@pytest.fixture(scope="module")
def ev(tmp_path_factory):
    if not EVENING:
        pytest.skip("the evening runs with KEYER_REHEARSAL=1 (about 26 minutes)")
    root = str(tmp_path_factory.mktemp("bench_evening"))
    for d in ("tools", "fw", "docs", ".venv"):
        if os.path.exists(os.path.join(REPO, d)):
            os.symlink(os.path.join(REPO, d), os.path.join(root, d))
    for d in ("song", "wf"):                       # as the bench Mac's checkout has them
        os.makedirs(os.path.join(root, "captures", d))
    e = Evening(root)
    EV[:] = [e]
    mp = pytest.MonkeyPatch()
    kh.register_model_port(PORT_NAME, e.port)
    cap = os.path.join(root, "captures")
    mp.setattr(brates, "OUT_DIR", os.path.join(cap, "bench"))
    mp.setattr(brep, "DEFAULT_OUT", os.path.join(cap, "replay", "oled.json"))
    for mod in (bc, bf, bs, bmara, bdev, busb):
        mp.setattr(mod, "ROOT", root)
    mp.setattr(bf, "OUT", os.path.join(cap, "bench"))
    mp.setattr(bmara, "RESULTS", os.path.join(cap, "bench", "marathon.jsonl"))
    fake = FakeSubprocess(e)
    for mod in (bc, bf, bs, bdev, busb):
        mp.setattr(mod, "subprocess", fake)
    for mod in (bc, bf, bs, bmara, bdev, busb):
        mp.setattr(mod, "time", e.vt)
    mp.setattr(busb, "ioreg_text", lambda: e.mac.ioreg() if e.mac else "")
    for fn in ("record_run", "stick_run"):
        mp.setattr(bdev, fn, _tail_board(getattr(bdev, fn), lambda *a, **k: 0))
    mp.setattr(song, "play", functools.partial(song.play, clock=e.vt.time))
    mp.setattr(song, "plan_file", functools.partial(song.plan_file, lead_s=SONG_LEAD_S))
    mp.setattr(bmulti, "run_n3", functools.partial(bmulti.run_n3, clock=e.vt.time))
    mp.setattr(bmulti, "run_n2", functools.partial(bmulti.run_n2, clock=e.vt.time))
    mp.setattr(bc, "run_board", _tail_board(bc.run_board, lambda case, args, name:
                                            case["cycles"] * args.clock / case["clk_hz"]))
    mp.setattr(bf, "run_board", _tail_board(bf.run_board, lambda case, p, args, name:
                                            case["cycles"] * p["clk_hz"] / case["clk_hz"]))
    mp.setattr(bs, "run_board", _tail_board(bs.run_board, lambda case, args: case["cycles"]))
    mp.setattr(bf, "MIDI_LEAD_S", SONG_LEAD_S)
    mp.setattr(bf, "midi_board", _tail_board(bf.midi_board, lambda t, p, plan, a, *r: 0))
    mp.setattr(bf, "midi_delay_once", _tail_board(bf.midi_delay_once, lambda t, plan, a, name:
                                                  plan["midi"][0]["cycle"] + 20_000))
    mp.setattr(builtins, "input", e.answer)
    mp.delenv("KEYER_WF_WORKSPACE", raising=False)
    mp.chdir(root)
    yield e
    mp.undo()
    kh.register_model_port(PORT_NAME, None)
    _print_report(e)


def _print_report(e):
    lines = ["", "BENCH 8 on the model: [exit status] wall seconds, the bridge's load (round trips, request "
             "bytes, and the time they would take at 2 ms a round trip and 115,200 baud), command {scaling}"]
    for doc, rc, secs, scaling, rt, nb in e.report:
        lines.append("  [%s] %6.1f s  %6d rt %7d B ~%5.1f s  %s%s" % (rc, secs, rt, nb, rt * 0.002 + nb * 10 / 115200,
                                                                   doc[:100], ("  {%s}" % scaling) if scaling else ""))
    sys.__stdout__.write("\n".join(lines) + "\n")


def run(ev, name, extra=None, argv_edit=None, scaling="", expect=0):
    sect, pattern = REHEARSED[name]
    cmd, pos = doc_cmd(sect, pattern)
    rc, out = ev.run_line(cmd, pos, extra, argv_edit, scaling)
    assert expect is None or rc == expect, "BENCH %s `%s` exited %s:\n%s" % (sect, cmd, rc, out[-3000:])
    return out


def has(out, *needles):
    for n in needles:
        assert n in out, "expected %r in the output:\n%s" % (n, out[-3000:])


# ---------------------------------------------------------------- the evening, in order

def test_every_command_is_rehearsed_or_listed():
    cmds = doc_commands()
    assert cmds, "no ```sh blocks found in BENCH section 8"
    bad = []
    for sect, cmd, _ in cmds:
        n = len(_rehearsed(sect, cmd)) + len(_matches(NOT_REHEARSED, sect, cmd))
        if n != 1:
            bad.append("%s `%s`: %s" % (sect, cmd, "neither rehearsed nor listed" if not n else "matched twice"))
    assert not bad, "\n".join(bad)
    for sect, pat in REHEARSED.values():            # and every rehearsal still has its command
        doc_cmd(sect, pat)


def test_pad_is_the_models():
    """Evening.on_cycle's pad vector equals KeyerN.pad() in every cycle of a
    program load and a short run."""
    e = Evening("/nonexistent")
    seen = []

    def check(m):
        uo, out, oe = m._last_pads
        seen.append(((out & oe) | (m.ext_uio & ~oe)) & 0xFF | ((m.ext_ui & 0xFF) << 8) | ((uo & 0xFC) << 16)
                    == m.pad())
    e._port.on_cycle = check
    h = kh.KeyerHost(e._port)
    words, _ = bench._program("i2c_master.s", CLK)
    kh.run_sync(h.load_program(words))
    kh.run_sync(h.push(0, bench.i2c_write(bench.OLED_ADDR, [0, 0xAF])))
    kh.run_sync(h.run(1))
    e.run(20_000)
    assert seen and all(seen)


def test_stand_in_writes_what_the_tools_read(tmp_path):
    """The bench workspace in the repo holds DIO 4 to 0 (BENCH 3.1); a CSV
    the stand-in writes reads back through ad3_capture with each pad's
    edges on its DIO line, in WaveForms' layout."""
    e = Evening(str(tmp_path))
    w = Workspace(os.path.join(REPO, "tools", "wf", "keyer_bench.dwf3work"), e)
    assert w.channels == [4, 3, 2, 1, 0]
    rec = [(100, 0), (150, 1 << DIO_PAD[6]), (400, (1 << DIO_PAD[6]) | (1 << DIO_PAD[0])), (600, 0)]
    path = str(tmp_path / "x.csv")
    write_csv(path, rec, 100, 1e6, [6, 0], 12, None, 0.0)       # 50 cycles a sample
    with open(path) as f:
        head = f.read().split("\n")
    assert head[0].startswith("#Digilent") and head[4] == "" and head[5] == "Time (s),DIO  6,DIO  0"
    import ad3_capture
    t_end, sigs = ad3_capture.read_capture(path)
    assert ad3_capture.signal(sigs, "6") == [(0, 0), (1000, 1), (10000, 0)]
    assert ad3_capture.signal(sigs, "0") == [(0, 0), (6000, 1), (10000, 0)]


def test_8_0_mcid(ev):
    out = run(ev, "mcid")
    has(out, "tiles 3")


@pytest.mark.timeout(600)
@pj.need_sigrok()
def test_8_2_oled_fastest_clock(ev, monkeypatch):
    monkeypatch.setattr(brates, "I2C_QS", (40, 30))
    oled = ev.oled

    def eye(q):
        mm = re.search(r"RATE (\d+) KHZ / STEP (\d+)", q)
        ev.vt.sleep(0.0001)
        ok = oled.shows("RATE %s KHZ\nSTEP %s" % mm.groups()) and not oled.short
        oled.short.clear()
        return ok
    ev.eye = eye
    oled.short.clear()
    out = run(ev, "oled_rates", scaling="I2C_QS (40, 30)")
    ev.eye = None
    has(out, "oled_rate.json")
    with open(os.path.join(ev.root, "captures", "bench", "oled_rate.json")) as f:
        res = json.load(f)["results"]
    assert [r["seen"] for r in res] == [True, False], res
    assert [x["ok"] for x in res[-1]["repeat"]] == [True, False]
    assert res[-1]["khz"] == 403 and all(r["acked"] for r in res)


def test_8_3_stick_margin(ev):
    patterns = {"dim blue": (0, 0, 8), "dim white": (0x0F, 0x0F, 0x0F)}
    chain = ev.stick

    def eye(q):
        ev.vt.sleep(0.0004)                           # the latch: the line low past the reset time
        want = patterns[re.search(r"(dim blue|dim white)", q).group(1)]
        return bool(chain.pixels) and list(chain.pixels[-1][:4]) == [want] * 4
    ev.eye = eye
    out = run(ev, "ws_margin")
    ev.eye = None
    has(out, "saved ")
    with open(os.path.join(ev.root, "captures", "bench", "ws_margin.json")) as f:
        res = json.load(f)["results"]
    t0 = [r for r in res if r["sweep"] == "t0h"]
    t1 = [r for r in res if r["sweep"] == "t1h"]
    assert t0 and t1 and not t0[-1]["seen"] and not t1[-1]["seen"], res
    assert all(r["status"] == 0 for r in res)


@pytest.mark.timeout(1500)
@pj.need_sigrok()
def test_8_4_capture_and_replay(ev):
    out = run(ev, "record", argv_edit=lambda a: a[:-1] + ["--height", "32", a[-1]],
              scaling="record --height 32")
    has(out, "write  0:", "record: ", "saved to")
    text = shlex.split(doc_cmd(*REHEARSED["record"])[0])[-1]
    frame32 = bench.oled_frame(text, 32)
    ev.oled.sync()
    assert ev.oled.on and ev.oled.ram[:512] == frame32, "the display does not show %r after record" % text
    ev.oled.power_cycle()                                         # step 2: VCC out and back
    assert ev.oled.dark()
    out = run(ev, "replay")
    has(out, "replayed ", "no underrun")
    ev.oled.sync()
    assert ev.oled.on and ev.oled.ram[:512] == frame32, "the display does not show %r after replay" % text
    out = run(ev, "compare")
    has(out, "the same")


@pytest.mark.timeout(1200)
@pj.need_sigrok()
def test_8_5_fault_injection(ev):
    out = run(ev, "fault_lin")
    has(out, "tile 2's capture: the copies differ once, for 2604 cycles", "equal to the model's, entry for entry",
        "AD3: the copies differ once, for 52", "board: caught (lin-1 Errors: Checksum invalid",
        "as the model's prediction", "saved captures/bench/faults_lin.json")
    out = run(ev, "fault_midi")
    has(out, "board: silent (decoded differently, no error annotation", "as the model's prediction")
    out = run(ev, "trace")
    has(out, "1 differing span(s) at 2137")
    assert os.path.exists(os.path.join(ev.root, "captures", "bench", "fault_lin.svg"))
    import faults
    ev.vt.cap_s = faults.case_of("lin", clk_hz=CLK)["cycles"] / CLK + 0.0004
    try:
        out = run(ev, "live", argv_edit=lambda a: [("2" if x == "20" else x) for x in a],
                  scaling="--live 2")
    finally:
        ev.vt.cap_s = SLEEP_CAP_S
    assert out.count("equal to the model's, entry for entry") == 2, out


def _move_stick(ev, pin):
    """L1 and L2 of BENCH 8.5's LED version: both USB cables out, the
    stick's DIN wire to `pin`'s hole, cables back in. The stick and the
    OLED lose power (a fresh chain; the display dark)."""
    ev.stick = ws.Ws2812Chain(pin=pin, **ws.cycles_from_ns(1e9 / CLK))
    ev.oled.power_cycle()


@pytest.mark.timeout(900)
def test_8_5_led_version(ev):
    """The stick's DIN on uio1 (J4-6): a clean frame and a flipped one, then
    the film's twelve; the stick shows LED 2 red on every flipped frame and
    nothing else changes. Then the wire goes back to uo2 (J5-5)."""
    clean = [(0, 0, 8)] * 4
    flipped = [(0, 0, 8), (0, 0, 8), (0, 0x80, 8), (0, 0, 8)]
    _move_stick(ev, 1)                                          # L1: J5-5 -> J4-6
    try:
        out = run(ev, "ws_led")
        has(out, "ws2812: model, the stick's timing errors: none",
            "frame 1 of 2, clean: tile 2's capture: the copies are equal; equal to the model's, entry for entry",
            "frame 2 of 2, flipped: tile 2's capture: the copies differ once, for 20 cycles, in frame bit 56",
            "that bit is high 40 cycles (0.80 us), then low 22 (0.44 us)",
            "LED 2 changes from #000008 dim blue to #800008 red", "board: every frame as the model's",
            "saved captures/bench/ws_flip.json")
        assert [[tuple(x) for x in f] for f in ev.stick.pixels if f] == [clean, flipped]
        n = len(ev.stick.pixels)
        out = run(ev, "ws_live")
        assert out.count("equal to the model's, entry for entry") == 12, out
        frames = [[tuple(x) for x in f] for f in ev.stick.pixels[n:] if f]
        assert frames == [clean, flipped] * 6, frames
        # the stick's errors: one pair a command, from its chip reset (the
        # line on the pull-up until the crossbar drives it: one long high, one bit)
        assert [e[0] for e in ev.stick.errors] == ["high time", "partial pixel"] * 2, ev.stick.errors
    finally:
        _move_stick(ev, 18)                                     # L2: back to J5-5


@pytest.mark.timeout(1500)
@pj.need_sigrok()
def test_8_5_midi_version(ev):
    """The MIDI version: the made-up melody, its first Note-On's key (72)
    flipped in flight to 73 and nothing else; both copies read whole by
    song.py's check; then the delay, 2 cycles at every edge. No wire moves
    (the stick is back on uo2 after L2)."""
    _melody(os.path.join(ev.root, "mine.mid"))
    sc = "MIDI_LEAD_S %g s, a 0.096 s melody" % SONG_LEAD_S
    out = run(ev, "midi_flip", extra={"YOURFILE.mid": "mine.mid"}, scaling=sc)
    has(out, "model: the copies differ once, for 1600 cycles, exactly that bit's cell",
        "song flags: none (all on time)",
        "tile 2's capture: the copies differ once, for 1600 cycles (32.0 us)",
        "equal to the model's, entry for entry (64 entries)", "AD3: the copies differ once, for 32",
        "DIO 3 as the plan (7 of 7 messages); DIO 5 differs once: message 1, 90 49 5A in place of 90 48 5A",
        "they differ in message 1 and no other",
        "clean copy:   Channel 1: note on (note = 72 'C5', velocity = 90)",
        "flipped copy: Channel 1: note on (note = 73 'C#5', velocity = 90)",
        "board: one note changed (message 1, key 72 became 73), nothing else; as the model's",
        "saved captures/bench/midi_flip.json")
    out = run(ev, "midi_clean")
    assert out.rstrip().endswith("OK") and "NOT OK" not in out, out
    out = run(ev, "midi_changed", expect=1)
    has(out, "'index': 1, 'want': [144, 72, 90], 'got': [144, 73, 90]")
    assert out.rstrip().endswith("NOT OK"), out
    for f in ("flip_clean.mid", "flip_changed.mid"):
        assert os.path.exists(os.path.join(ev.root, "captures", "song", f))
    out = run(ev, "midi_delay", extra={"YOURFILE.mid": "mine.mid"},
              argv_edit=lambda a: [("1" if x == "4" else x) for x in a], scaling="--delay 1; " + sc)
    has(out, "uo5 -> uio2 (DIO 3, clean): ", "uo5 -> uio0 (DIO 5): ", "mean 40.0 ns (2.00 clocks)",
        "as predicted: 2 cycles (40 ns), within one sample", "saved captures/bench/midi_delay.json")


@pytest.mark.timeout(600)
@pj.need_sigrok()
@pytest.mark.parametrize("pid", ["ir_rc6", "tdm_audio", "wiegand"])
def test_8_6_first_five_record(ev, pid):
    out = run(ev, "catalogue", extra={"ir_rc6": pid},
              scaling="" if pid == "ir_rc6" else "ir_rc6's line, id %s" % pid)
    has(out, "%s PASS: " % pid, "decoded by sigrok, as on the RTL")


@pj.need_sigrok()
def test_8_6_flexray_buffered(ev):
    out = run(ev, "flexray")
    has(out, "flexray PASS: ")


@pj.need_sigrok()
def test_8_6_sle44xx_reader(ev):
    out = run(ev, "sle44xx")
    has(out, "outbox tile 0: 30 fc 00", "outbox tile 1: a2 13 10 91 4b 79 72 5a 00", "sle44xx_loop PASS: ",
        "the outboxes are right")


def _melody(path):
    """YOURFILE.mid: a made-up melody, a program change and three notes."""
    msgs = [(0.0, [0xC0, 0]), (0.0, [0x90, 72, 90]), (0.032, [0x80, 72, 0]), (0.032, [0x90, 76, 90]),
            (0.064, [0x80, 76, 0]), (0.064, [0x90, 79, 90]), (0.096, [0x80, 79, 0])]
    song.write_mid(path, msgs, 480, 500000)


@pytest.mark.timeout(900)
@pj.need_sigrok()
def test_8_7_your_melody(ev):
    _melody(os.path.join(ev.root, "mine.mid"))
    sc = "lead-in %g s, a 0.096 s melody" % SONG_LEAD_S
    out = run(ev, "song_plan", extra={"YOURFILE.mid": "mine.mid"}, scaling=sc)
    with open(os.path.join(ev.root, "captures", "song", "mine_plan.json")) as f:
        plan = json.load(f)
    secs = str(int(math.ceil(plan["end"] / plan["clock_hz"])) + 15)
    out = run(ev, "song_play", extra={"YOURFILE.mid": "mine.mid", "SECONDS": secs}, scaling=sc)
    has(out, "flags: none (all on time)")
    out = run(ev, "song_check")
    n = len(plan["midi"])
    has(out, "MIDI: %d of %d messages, framing errors 0" % (n, n))
    assert out.rstrip().endswith("OK") and "NOT OK" not in out, out
    for f in ("mine_chip.mid", "mine_buzzer.wav"):
        assert os.path.exists(os.path.join(ev.root, "captures", "song", f))


@pytest.mark.timeout(1500)
@pj.need_sigrok()
def test_8_8_three_cores(ev):
    _melody(os.path.join(ev.root, "mine.mid"))
    out = run(ev, "n3", extra={"YOURFILE.mid": "mine.mid"},
              scaling="lead-in %g s, a 0.096 s melody" % SONG_LEAD_S)
    has(out, "song flags: none (all on time)", "n3 OK")
    assert ev.oled.shows(bmulti.OLED_N3), "the display does not show the n3 text"
    run(ev, "n3_vcd")
    out = run(ev, "n3_can")
    has(out, "0x244", "0x245", "ACK slot: ACK")
    assert "arning" not in out, out
    out = run(ev, "n3_check")
    assert out.rstrip().endswith("OK") and "NOT OK" not in out, out


DEVICES_ARGS = ["--height", "32", "--tone-seconds", "0.02"]
USB_TEXTS = ["--text1", "ab ", "--text2", "cd", "--text3", " e"]


@pytest.mark.timeout(1500)
@pj.need_sigrok()
def test_8_11_real_devices(ev):
    """The OLED, the stick and the buzzer from three tiles at once, nothing
    rewired from 8.1: the display shows the text, the stick the frame, the
    recordings judged by sigrok, the committed files written. The display
    (the rehearsal's SSD1306 on I2cSlaveModel) ACKs as the real one should;
    the stick and the buzzer answer nothing on a wire, as on the bench."""
    n = len(ev.stick.pixels)
    out = run(ev, "devices", argv_edit=lambda a: a + DEVICES_ARGS, scaling=" ".join(DEVICES_ARGS))
    has(out, "run 1 of 2: Record mode", "tile 0 (OLED): 6 writes, status 00 00 00 00 00 00",
        "tile 1 (stick): one frame of 4 LEDs, status 00", "tile 2 (buzzer): 440.001 Hz for 0.02 s, status 00",
        "every address and byte ACKed", "buzzer (sigrok pwm on DIO 1): ",
        "the frame and the tone each overlap the I2C traffic",
        "stick (sigrok rgb_led_ws281x on DIO 2, 25 MS/s buffer): #080000 #000800 #000008 #040404; sent "
        "#080000 #000800 #000008 #040404: as sent, no warning", "devices OK", "saved bench_results/devices/")
    text = bdev.TEXT
    frame = bench.oled_frame(text, 32)
    ev.oled.sync()
    assert ev.oled.on and ev.oled.ram[:512] == frame, "the display does not show the 8.11 text"
    frames = [[tuple(x) for x in f] for f in ev.stick.pixels[n:] if f]
    want = [(g, r, b) for g, r, b in bdev.FRAME_GRB]
    assert frames and all(f[:4] == want for f in frames), frames
    d = os.path.join(ev.root, "bench_results", "devices")
    for f in ("terminal.log", "verdict.json", "i2c.sigrok.txt", "pwm.sigrok.txt", "ws281x.sigrok.txt",
              "devices_rec.vcd.gz", "devices_stick.csv.gz", "devices_rec.status", "devices_stick.status"):
        assert os.path.exists(os.path.join(d, f)), f
    with open(os.path.join(d, "verdict.json")) as f:
        assert json.load(f)["ok"] is True
    rc = bdev.main(["--judge", d] + DEVICES_ARGS)                     # again, from the committed files
    assert rc == 0


@pytest.mark.timeout(1800)
@pj.need_sigrok()
def test_8_12_usb_keyboard(ev):
    """Keyer as a low-speed keyboard, the Mac a stand-in (protomodels_usb_mac:
    the usb_hid_keyboard judge's host, enumerating, polling endpoint 1,
    typing, answering Caps Lock with SET_REPORT), wired as U1 to U8 leave
    the pads: the FPGA's pull-ups off on uio4 and uio5 (keyer_usb.fs), the
    1.5 kohm to 3.3 V on D- (uio5 reads 1 when nobody drives), D+ pulled
    down by the host. Then V1 to V8 and keyer.fs: the pull-ups back."""
    mac = umac.MacHost(CLK)
    view = umac.PadView(ev)
    ev.m.ext_uio = (ev.m.ext_uio & ~0x30) | 0x20
    ev.mac = mac
    hook = lambda e: mac.on_cycle(view)                                  # noqa: E731
    ev.extras.append(hook)
    want = "ab CD e\n"

    def eye(q):
        if "plug keyer's usb-a plug into the hub" in q.lower():
            mac.attach()
        if "Does the TextEdit window show exactly" in q:
            return mac.typed() == want
        return True
    ev.eye = eye
    try:
        out = run(ev, "usb", argv_edit=lambda a: a + USB_TEXTS, scaling=" ".join(USB_TEXTS))
    finally:
        ev.eye = None
        ev.extras.remove(hook)
        ev.mac = None
        ev.m.ext_uio |= 0x30
    has(out, "BITP 33 cycles = 1.5152 Mbit/s (+1.01 %", "macOS lists Keyer after ", "USB Address 42",
        "Caps Lock 1: outbox 02: bit 1 set, as predicted", "Caps Lock 2: outbox 00: bit 1 clear, as predicted",
        "TextEdit: as predicted", "try 1: PASS IN ADDR 42 EP 1 (CRC5: ",
        "[ 02 00 00 00 00 00 00 00 ] (CRC16: ", "the Mac's ACK", "usb OK", "saved bench_results/usb_keyboard/")
    assert mac.typed() == want and [x for x, _ in mac.set_reports] == [0x02, 0x00]
    assert not [x for x in mac.errors if x[0] in ("toggle", "handshake", "control", "contention")], mac.errors[:5]
    d = os.path.join(ev.root, "bench_results", "usb_keyboard")
    for f in ("terminal.log", "verdict.json", "ioreg.txt", "usb_try01.csv.gz", "usb_try01.status",
              "usb_try01.sigrok.txt"):
        assert os.path.exists(os.path.join(d, f)), f
    with open(os.path.join(d, "ioreg.txt")) as f:
        block = f.read()
    assert '"idVendor" = 4617' in block and "OtherDevice" not in block
    assert busb.main(["--judge", d]) == 0


@pj.need_sigrok()
@pytest.mark.timeout(7200 if ALL or ROWS else 900)
def test_8_10_marathon(ev):
    with open(bmara.PLAN) as f:
        plan = json.load(f)
    rows = [r for r in plan["rows"] if r["mode"] == "record" or r["mode"] in bmara.BUFFERS]
    if not ALL:
        rows = [r for r in rows if r["id"] in (ROWS or SAMPLE_ROWS)]
        assert ROWS or {r["mode"] for r in rows} == {"record", "buffered", "buffered10"}
        path = os.path.join(ev.root, "plan_sample.json")
        with open(path, "w") as f:
            json.dump(dict(plan, rows=rows), f)
    else:
        path = bmara.PLAN
    mp = pytest.MonkeyPatch()
    mp.setattr(bmara, "PLAN", path)
    try:
        run(ev, "marathon", expect=None,
            scaling="all %d rows" % len(rows) if ALL else "%d rows: %s" % (len(rows), ", ".join(r["id"] for r in rows)))
    finally:
        mp.undo()
    with open(bmara.RESULTS) as f:
        got = [json.loads(ln) for ln in f]
    ev.marathon = got
    miss = [(g["id"], g["result"], g["prediction"], g.get("why", "")[:150]) for g in got
            if g["result"] != g["prediction"]]
    sys.__stdout__.write("\nmarathon: %d rows, %d pass, %d fail; not as predicted: %s\n"
                         % (len(got), sum(g["result"] == "pass" for g in got),
                            sum(g["result"] != "pass" for g in got), miss))
    assert len(got) == len(rows)
    assert not miss, miss
