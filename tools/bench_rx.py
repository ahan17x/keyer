"""The receive sweep (docs/BENCH.md 8.15): the catalogue's cases in which
Keyer is the device that listens, with the AD3's pattern generator as the
sender.

    python3 tools/bench_rx.py survey [ID ...] [--out FILE]
    python3 tools/bench_rx.py run --serial PORT --build "BUILD" [--plan FILE] [--only ID,...] [--resume]
    python3 tools/bench_rx.py judge ID            (a kept recording, again)

A catalogue case with a model on the wire (tools/judges/, `models` in
rtl_case) could not be run on the bench: the model is Python
(bench_marathon.py lists such a row as "model"). Where the model is the
side that sends (the controller, the reader, the host) and never waits
for Keyer, what it puts on Keyer's input pads is a fixed waveform. This
tool takes that waveform from the golden model's run of the case and has
the AD3 play it into the same pads, while the AD3's logic analyzer
records every line and the board's outbox is read afterwards.

survey (the golden model only; no board), for each "model" row of
docs/bench_marathon.json:

1. The case is run as the judge runs it, and every change the model makes
   to the input pads (ext_uio, ext_ui) is recorded with its cycle.
2. The waveform is cut into at most SAMPLES samples of one length (a whole
   number of the AD3's 10 ns clock periods), the pattern generator's custom
   buffer on this device configuration. A line on a ui pad is played
   push-pull; a line on a uio pad open-drain (the AD3 pulls it low or lets
   it go), because Keyer drives those pads too.
3. The prediction: the case is run again on the golden model with no
   model on the wire, fed the samples as the AD3 would play them: late by
   an arbitrary time, at several phases against Keyer's clock, with the
   AD3's clock 100 ppm fast and slow, and with a released open-drain line
   rising RISE_NS late (measured on this bench: 1.6 us on uio4, which has
   only the FPGA's pull-up, 0.1 us on uio5, which has 1.5 kOhm to 3.3 V).
   Each replay must give the outbox bytes of the first run, and the case's
   own check() must pass on the replay's pads sampled at the recording's
   1 MS/s. A row that passes every replay is "play"; the others are listed
   with the reason and are not run (most are cases where Keyer is the
   controller and the model answers it: the answer's timing depends on
   Keyer, so a fixed waveform cannot stand in for the device).

run: the plan's "play" rows in order, unattended. For each: chip reset,
the firmware on tile 0, the inbox filled, WaveForms started with
tools/wf/keyer_rx.dwf3work (Logic: all sixteen lines; Patterns: DIO 9,
10, 13, 14, 15 = uio4, uio5, ui3, ui4, ui5) and a script that loads the
samples, starts a 1 MS/s recording, says "armed", waits for the firmware
to be started, plays the pattern once and exports the recording. A row
passes when the outbox bytes are the model's and the case's check()
passes on the recording (the same check the judge runs on the model; it
reads the lines the AD3 drove and the lines Keyer answered on). Every
result is appended to captures/bench_1225/rx/results.jsonl as it comes;
a failure is that row's fail and the run goes on.

What this shows and what it does not: Keyer's receive side on the FPGA
board, fed real 3.3 V edges from another instrument's clock. The sender is
a recording of the judge's model, not a device that reacts: a case in
which the sender would have to wait for Keyer is not in the sweep.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import datetime
import json
import math
import os
import subprocess
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
if os.path.join(HERE, "judges") not in sys.path:
    sys.path.insert(0, os.path.join(HERE, "judges"))

import bench_catalogue as bc  # noqa: E402
import bench_marathon as bm  # noqa: E402
import bench_results as br  # noqa: E402
import proto_judge as pj  # noqa: E402

CLK = bc.BENCH_CLOCK
WORKSPACE = os.path.join(ROOT, "tools", "wf", "keyer_rx.dwf3work")
WF = "/Applications/WaveForms.app/Contents/MacOS/WaveForms"
# pad -> (AD3 DIO, the Patterns channel's name in the workspace)
LINES = {4: (9, "DIO91"), 5: (10, "DIO92"), 11: (13, "DIO93"), 12: (14, "DIO94"), 13: (15, "DIO95")}
SAMPLES = 2048                 # the Patterns custom buffer on this configuration (set 3000, read back 2048)
AD3_NS = 10                    # the AD3's 100 MHz clock
LEAD = 8                       # samples of the starting level before the first change
RISE_NS = {4: 1700.0, 5: 100.0}     # a released line's rise, measured with the board idle (BENCH 8.15)
RECORD_RATE = 1_000_000
RECORD_S = 3.0
PLAN = os.path.join(ROOT, "docs", "bench_rx.json")
OUT_DIR = os.path.join(ROOT, "captures", "bench_1225", "rx")
LEDGER = os.path.join(OUT_DIR, "results.jsonl")
# (how late the pattern starts, ns; the AD3's clock against Keyer's, ppm): the replays of the prediction
REPLAYS = [(50_000.0, 0.0), (50_007.0, 0.0), (50_013.0, 0.0), (1_000_003.0, 100.0), (1_000_011.0, -100.0)]


class RxError(Exception):
    pass


def require_sigrok():
    """The rows' checks read the wire with sigrok-cli and the pinned
    decoders, and return early where those are missing
    (proto_judge.sigrok_ready): a survey, a sweep or a judging without them
    would pass a check that read nothing (FB-071)."""
    if not pj.sigrok_ready():
        raise RxError("sigrok-cli or the pinned decoders (%s) are missing: the rows' checks would "
                      "return without reading the wire" % pj.DECODERS)


# AD3 DIO of every pad the bench records: bench_marathon's, and uio0, uio2, uio3 (BENCH 8.1)
DIO = {**bm.DIO, 0: 5, 2: 3, 3: 4}
SPI_ROWS = ["spi_slave_mode%d" % m for m in range(4)]
SPI_HALF = 250                 # SCK half period in cycles: 100 kHz at 50 MHz, five samples of the recording
SPI_TX = [[0x9F, 0x01], [0x03, 0xA5, 0x5A], [0x12, 0x34]]
SPI_REPLIES = [0x81, 0x5A, 0x00, 0xFF, 0xC3, 0x7E, 0x99]


def spi_case(mode, clk_hz=CLK):
    """fw/spi_slave.s in one SPI mode with the judge's own master
    (tools/judges/test_fwjudge_spi_slave.py) at a rate the recording
    resolves: three frames of two, three and two bytes, a reply byte for
    each from the inbox. check(): sigrok's spi in that mode must read the
    MOSI and the MISO bytes of every frame."""
    import test_fwjudge_spi_slave as sj
    ms = sj.Master(mode, SPI_HALF, limits=dict(setup=2 * SPI_HALF, hold=2 * SPI_HALF, idle=8 * SPI_HALF,
                                               abort=8 * SPI_HALF), start=4 * SPI_HALF)
    for fr in SPI_TX:
        ms.frame(fr)
    miso = [SPI_REPLIES[0:2], SPI_REPLIES[2:5], SPI_REPLIES[5:7]]

    def check(rig):
        with tempfile.TemporaryDirectory() as d:
            f = sj.sigrok_faults(rig.vcd(os.path.join(d, "rx.vcd"), sj.PINS), mode, SPI_TX, miso, whole_only=True)
        assert not f, "\n".join(f)

    return dict(fw=sj.FW, clk_hz=clk_hz, symbols={"SPI_MODE": mode}, inbox=list(SPI_REPLIES), models=[ms],
                cycles=ms.end + 8 * SPI_HALF, pins=dict(sj.PINS), check=check)


def case_of(pid):
    if pid in SPI_ROWS:
        return spi_case(int(pid[-1]))
    return bm.case_of(pid)


# ---------------------------------------------------------------- the model

def _rig(case):
    rig = pj.Rig(pj.fw_path(case["fw"]), int(case["clk_hz"]), case.get("symbols"), host_gap=0,
                 max_words=case.get("max_words", 256))
    rig.send(case["inbox"])
    return rig


def record(case):
    """The judge's run: (rig, [(cycle, ext_uio, ext_ui)] on change, the uio
    pads Keyer drove at any time)."""
    rig = _rig(case)
    for f in case["models"]:
        rig.add(f)
    rec, last, oe = [], [None], [0]

    def watch(r):
        v = (r.m.ext_uio, r.m.ext_ui)
        if v != last[0]:
            rec.append((r.m.cycle, v[0], v[1]))
            last[0] = v
        oe[0] |= r.m.uio_oe
    rig.add(watch)
    rig.run(cycles=int(case["cycles"]))
    return rig, rec, oe[0]


def _level(word, pin):
    return (word[0] >> pin) & 1 if pin < 8 else (word[1] >> (pin - 8)) & 1


def stimulus(case, rec):
    """The pattern: dict(pins, t0_ns, step_ns, n, idle {pin: level},
    bits {pin: [0/1] * n}, final {pin: level}). Raises RxError with the
    reason when the AD3 cannot play it."""
    first = (rec[0][1], rec[0][2])
    pins = [p for p in range(16) if any(_level((a, b), p) != _level(first, p) for _, a, b in rec[1:])]
    if not pins:
        raise RxError("the model changes no input pad")
    out = [p for p in pins if p not in LINES]
    if out:
        raise RxError("the model drives pads %s, which have no pattern line (uio4, uio5, ui3 to ui5)" % out)
    ns = 1e9 / int(case["clk_hz"])
    c0, c1 = rec[1][0], rec[-1][0]
    span = (c1 - c0) * ns
    step = max(AD3_NS, int(math.ceil(span / (SAMPLES - LEAD - 2) / AD3_NS)) * AD3_NS)
    t0 = c0 * ns - LEAD * step
    n = int(math.ceil((c1 * ns - t0) / step)) + 2
    if n > SAMPLES:
        raise RxError("%d samples of %d ns; the buffer holds %d" % (n, step, SAMPLES))
    # Each change of the model's gets a sample of its own: two changes the model makes
    # at different times never share a sample, the later one moves to the next (FB-066:
    # an SDA change 0.3 us after SCL falls shared SCL's sample, and the board saw SDA first).
    at, k_last, cur, moved = [], -1, first, 0             # (sample, state)
    for c, a, b in rec[1:]:
        if all(_level((a, b), p) == _level(cur, p) for p in pins):
            continue
        k0 = int(math.ceil((c * ns - t0) / step))
        k = max(k0, k_last + 1)
        if k - k0 > 1:
            raise RxError("changes closer than the %d ns sample step for more than one sample" % step)
        moved += k != k0
        at.append((k, (a, b)))
        k_last, cur = k, (a, b)
    n = max(n, k_last + 2)
    if n > SAMPLES:
        raise RxError("%d samples of %d ns; the buffer holds %d" % (n, step, SAMPLES))
    bits = {p: [] for p in pins}
    i, cur = 0, first
    for k in range(n):
        while i < len(at) and at[i][0] <= k:
            cur = at[i][1]
            i += 1
        for p in pins:
            bits[p].append(_level(cur, p))
    return dict(pins=pins, t0_ns=t0, step_ns=step, n=n, idle={p: _level(first, p) for p in pins}, bits=bits, moved=moved,
                final={p: bits[p][-1] for p in pins}, first=first)


def replay(case, stim, late_ns, ppm, rise=RISE_NS):
    """The case on the golden model with the pattern on the pads as the AD3
    would play it. Returns the rig."""
    ns = 1e9 / int(case["clk_hz"])
    step = stim["step_ns"] * (1.0 + ppm * 1e-6)
    start = stim["t0_ns"] + late_ns
    ev = []                                   # (cycle, pin, level)
    for p in stim["pins"]:
        prev = stim["idle"][p]
        seq = stim["bits"][p] + [stim["idle"][p]]       # after the run the line goes back to its idle level
        for k, v in enumerate(seq):
            if v != prev:
                t = start + k * step + (rise.get(p, 0.0) if (v and p < 8) else 0.0)
                ev.append((int(math.ceil(t / ns)), p, v))
                prev = v
    ev.sort()
    rig = _rig(case)
    rig.m.ext_uio, rig.m.ext_ui = stim["first"]
    pos = [0]

    def play(r):
        while pos[0] < len(ev) and r.m.cycle >= ev[pos[0]][0]:
            _, p, v = ev[pos[0]]
            r.set_ext(p, v)
            pos[0] += 1
    rig.add(play)
    rig.run(cycles=int(case["cycles"]) + int(late_ns / ns) + int(stim["n"] * abs(ppm) * 1e-6 * step / ns) + 16)
    return rig


def judge_csv_with_outbox(case, path, out, rate=RECORD_RATE):
    """bench_catalogue.judge_csv on a recording, with Keyer's outboxes
    {0: [...], 1: [...]} given to the case's check as `rig.out`: a
    recording carries the pads only, and a check that reads the outbox
    (swd's) had none to read and stopped the survey with an AttributeError
    (FB-069). Raises AssertionError on a fail."""
    class WithOutbox(bc.CaptureRig):
        pass
    WithOutbox.out = {0: list(out[0]), 1: list(out[1])}
    old, bc.CaptureRig = bc.CaptureRig, WithOutbox
    try:
        return bc.judge_csv(case, path, int(case["clk_hz"]), dio=DIO, rate_hz=rate, model=False)
    finally:
        bc.CaptureRig = old


def check_sampled(case, rig, rate=RECORD_RATE):
    """The case's check on the rig's pads sampled as the AD3's recording
    would have them, with the rig's outbox. Raises AssertionError on a fail."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "pred.csv")
        edges = {p: rig.edges(p) for p in set(case["pins"].values())}
        old, bm.DIO = bm.DIO, DIO              # write_csv names the columns from bench_marathon's map
        try:
            bm.write_csv(path, edges, rig.cycle, rate, clk=int(case["clk_hz"]))
        finally:
            bm.DIO = old
        judge_csv_with_outbox(case, path, rig.out, rate)


def classify(pid):
    """One survey row."""
    row = dict(id=pid)
    t0 = time.time()
    try:
        case = case_of(pid)
        row.update(fw=case["fw"], cycles=int(case["cycles"]), inbox=len(case["inbox"]),
                   pins={n: p for n, p in case["pins"].items()})
        if not case["models"]:
            raise RxError("no model on the wire: a transmit row (bench_marathon.py)")
        if len(case["inbox"]) > 16:
            raise RxError("the message is longer than the 16-byte inbox")
        miss = [n for n, p in case["pins"].items() if p not in DIO]
        if miss:
            raise RxError("pins %s have no AD3 line" % miss)
        rig, rec, oe = record(case)
        if len(rig.out[0]) > 16 or rig.out[1]:
            raise RxError("more than 16 outbox bytes, or bytes in outbox 1")
        stim = stimulus(case, rec)
        row.update(lines=[LINES[p][0] for p in stim["pins"]], step_ns=stim["step_ns"], samples=stim["n"],
                   play_us=round(stim["n"] * stim["step_ns"] / 1e3, 1), out=list(rig.out[0]), moved=stim["moved"],
                   keyer_drives=[p for p in range(8) if oe >> p & 1])
        try:
            check_sampled(case, rig)
        except AssertionError as e:
            raise RxError("the check does not pass on the judge's own run sampled at 1 MS/s%s: %s" % (
                "" if stim["step_ns"] >= 1e9 / RECORD_RATE else
                " (the wire changes every %d ns, the recording samples every %d ns)" % (stim["step_ns"], 1e9 / RECORD_RATE),
                "the check read nothing from it" if str(e).strip() in ("", "[]") else str(e)[:160]))
        for late, ppm in REPLAYS:
            r2 = replay(case, stim, late, ppm)
            if r2.out[0] != rig.out[0] or r2.out[1] != rig.out[1]:
                raise RxError("replayed %.0f ns late, %+.0f ppm: outbox %s, the judge's run %s (the sender "
                              "waits for Keyer, or the samples are too coarse)"
                              % (late, ppm, [("%02X" % b) for b in r2.out[0]][:8],
                                 [("%02X" % b) for b in rig.out[0]][:8]))
            try:
                check_sampled(case, r2)
            except AssertionError as e:
                raise RxError("replayed %.0f ns late, %+.0f ppm: the check fails: %s" % (late, ppm, str(e)[:160]))
        row.update(mode="play", why="")
    except RxError as e:
        row.update(mode="no", why=str(e))
    except Exception as e:  # noqa: BLE001
        row.update(mode="error", why="%s: %s" % (type(e).__name__, str(e)[:200]))
    row["survey_s"] = round(time.time() - t0, 1)
    return row


def candidates():
    with open(os.path.join(ROOT, "docs", "bench_marathon.json")) as f:
        return [r["id"] for r in json.load(f)["rows"] if r["mode"] == "model"] + SPI_ROWS


def survey(ids, out):
    rows = []
    for pid in ids or candidates():
        r = classify(pid)
        rows.append(r)
        print("%-18s %-5s %s" % (pid, r["mode"], r["why"] or "%d samples of %d ns on DIO %s, %d outbox bytes"
                                 % (r["samples"], r["step_ns"], r["lines"], len(r["out"]))), flush=True)
    n = sum(1 for r in rows if r["mode"] == "play")
    print("%d rows: %d play, %d not" % (len(rows), n, len(rows) - n))
    if out:
        with open(out, "w") as f:
            json.dump(dict(samples=SAMPLES, rise_ns={str(k): v for k, v in RISE_NS.items()},
                           replays=REPLAYS, rows=rows), f, indent=1)
            f.write("\n")
    return rows


# ---------------------------------------------------------------- the board

def script(stim, name, seconds=RECORD_S):
    """The WaveForms script of one row."""
    d = os.path.join(ROOT, "captures", "wf")
    js = ["// written by tools/bench_rx.py",
          'var st = File("%s/%s.status");' % (d, name),
          'st.writeLine("device " + Device.name + " " + Device.SN + " connected " + Device.isConnected());',
          "try {"]
    for p, (dio, ch) in sorted(LINES.items()):
        c = "Patterns.Channels.%s" % ch
        if p in stim["pins"]:
            idle = stim["idle"][p]
            # An open-drain line idles released: at "1" the AD3 drives it high from the end of
            # the run, against Keyer if Keyer still holds the line low (FB-066, measured).
            if p < 8 and not idle:
                raise RxError("uio%d idles low; an open-drain line can only idle released" % p)
            js += ['  %s.Output.text = "%s"; %s.Idle.text = "%s"; %s.Type.text = "Custom";'
                   % (c, "OD" if p < 8 else "PP", c, "Z" if p < 8 else "%d" % idle, c),
                   "  %s.Frequency.value = %r; %s.Samples.value = %d;" % (c, 1e9 / stim["step_ns"], c, stim["n"]),
                   "  %s.custom = [%s];" % (c, ",".join(str(b) for b in stim["bits"][p])),
                   '  if (%s.Samples.value != %d) throw "%s holds " + %s.Samples.value + " samples";'
                   % (c, stim["n"], ch, c),
                   # the value read back is rounded to four digits (4167000 for 100 MHz / 24)
                   '  if (Math.abs(%s.Frequency.value - %r) > 1e-3 * %r) throw "%s plays at " + %s.Frequency.value;'
                   % (c, 1e9 / stim["step_ns"], 1e9 / stim["step_ns"], ch, c)]
        else:
            js.append('  %s.Output.text = "TS"; %s.Type.text = "Constant"; %s.Constant.text = "Z"; %s.Idle.text = "Z";'
                      % (c, c, c, c))
    js += ['  Patterns.States.Trigger.text = "None"; Patterns.States.Wait.value = 0;',
           "  Patterns.States.Run.value = %r; Patterns.States.Repeat.value = 1;" % (stim["n"] * stim["step_ns"] / 1e9),
           '  Logic.Time.Mode.text = "Record"; Logic.Time.Rate.value = %d; Logic.Time.Samples.value = %d;'
           % (RECORD_RATE, int(seconds * RECORD_RATE)),
           '  Logic.Trigger.Trigger.text = "None"; Logic.config();',
           "  Logic.single();",
           "  wait(0.2);",
           '  st.appendLine("armed");',
           '  var go = File("%s/%s.go"); var k = 0;' % (d, name),
           '  while (!go.exists()) { if (++k > 4000) throw "no go from the board side"; wait(0.005); }',
           "  Patterns.run();",
           '  st.appendLine("playing " + %d + " samples of " + %d + " ns");' % (stim["n"], stim["step_ns"]),
           '  if (!Logic.wait(%d)) throw "the capture did not complete (state " + Logic.State.text + ")";'
           % (int(seconds) + 30),
           '  st.appendLine("patterns " + Patterns.State.text);',
           "  Patterns.stop();",
           '  st.appendLine("captured " + Logic.Time.Samples.real + " samples at " + Logic.Time.Rate.real + " Hz");',
           '  Logic.Export("%s/%s.csv", "", true, true, true);' % (d, name),
           '  st.appendLine("done");',
           '} catch (e) { st.appendLine("error " + e); }']
    return "\n".join(js) + "\n"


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
    if waveforms_running():
        subprocess.run(["pkill", "-9", "-f", "WaveForms.app/Contents/MacOS/WaveForms"])
        time.sleep(2)


def _wait_status(status, words, limit_s):
    end = time.time() + limit_s
    while time.time() < end:
        if os.path.exists(status):
            text = open(status).read()
            for w in words:
                if ("\n" + w) in ("\n" + text):
                    return w, text
        time.sleep(0.05)
    return None, open(status).read() if os.path.exists(status) else ""


def run_row(pid, serial, clock=CLK):
    """One row on the board. Returns dict(out, csv, status); raises RxError."""
    import keyerasm
    import keyerhost as kh
    case = case_of(pid)
    rig, rec, _ = record(case)
    stim = stimulus(case, rec)
    name = "rx_%s" % pid
    d = os.path.join(ROOT, "captures", "wf")
    os.makedirs(d, exist_ok=True)
    status, go, csv, js = (os.path.join(d, name + e) for e in (".status", ".go", ".csv", ".js"))
    for p in (status, go, csv):
        if os.path.exists(p):
            os.remove(p)
    with open(js, "w") as f:
        f.write(script(stim, name))
    sym = dict(case.get("symbols") or {})
    sym["CLK_HZ"] = int(clock)
    with open(pj.fw_path(case["fw"])) as f:
        words, _, _ = keyerasm.assemble(f.read(), symbols=sym)
    image = keyerasm.to_list(words, size=max(words) + 1)
    t = kh.open_serial(serial, int(clock))
    try:
        host = kh.KeyerHost(t)

        async def prepare():
            await host.reset()
            n, _ = await host.mcid()
            h = host
            if n:
                await host.coresel(1)
                await host.own([1] * kh.OWN_BYTES)
                h = kh.KeyerHost(t, core=0)
            await h.stop()
            await h.load_program(image)
            await h.fifo_clear(0xF)
            await h.push(0, case["inbox"])
            return h
        h = kh.run_sync(prepare())
        close_waveforms()
        app = subprocess.Popen([WF, WORKSPACE, "-script", js], stdout=open(os.path.join(d, name + ".app.log"), "w"),
                               stderr=subprocess.STDOUT)
        try:
            w, text = _wait_status(status, ("armed", "error"), 90)
            if w != "armed":
                raise RxError("WaveForms did not arm: %s" % (text.strip().splitlines() or ["no status"])[-1])
            kh.run_sync(h.run(1))
            time.sleep(0.1)
            open(go, "w").close()
            w, text = _wait_status(status, ("done", "error"), RECORD_S + 90)
            if w != "done":
                raise RxError("the recording did not finish: %s" % (text.strip().splitlines() or ["no status"])[-1])
            out = kh.run_sync(h.pop(0))
            out1 = kh.run_sync(h.pop(1))
            kh.run_sync(h.stop())
        finally:
            close_waveforms()
            if app.poll() is None:
                app.kill()
    finally:
        t.close()
    return dict(case=case, want=list(rig.out[0]), out=list(out), out1=list(out1), csv=csv, status=text, stim=stim)


def judge_recording(case, csv, out=((), ())):
    """The row's check on a board recording, with the outboxes the board gave."""
    judge_csv_with_outbox(case, csv, out)


def hexs(b):
    return " ".join("%02X" % x for x in b) or "(none)"


def one(pid, serial, build, keep=True):
    """Run and judge a row; returns its result (a dict for the ledger)."""
    res = dict(id=pid, build=build, start=datetime.datetime.now().isoformat(timespec="seconds"))
    try:
        r = run_row(pid, serial)
        res.update(samples=r["stim"]["n"], step_ns=r["stim"]["step_ns"], lines=[LINES[p][0] for p in r["stim"]["pins"]],
                   outbox=hexs(r["out"]), outbox_model=hexs(r["want"]))
        bad = []
        if r["out"] != r["want"] or r["out1"]:
            bad.append("outbox %s, the model's %s" % (hexs(r["out"]), hexs(r["want"])))
        try:
            judge_recording(r["case"], r["csv"], (r["out"], r["out1"]))
            res["check"] = "pass"
        except AssertionError as e:
            res["check"] = "fail"
            bad.append("the check on the recording: %s" % " ".join(str(e).split())[:300])
        if keep:
            os.makedirs(OUT_DIR, exist_ok=True)
            br.csv_to_vcd_gz(r["csv"], os.path.join(OUT_DIR, "rx_%s.vcd.gz" % pid))
            with open(os.path.join(OUT_DIR, "rx_%s.status" % pid), "w") as f:
                f.write(r["status"])
            res["recording"] = br.rel(os.path.join(OUT_DIR, "rx_%s.vcd.gz" % pid), ROOT)
        res.update(result="fail" if bad else "pass", why="; ".join(bad))
    except (RxError, bc.BenchError, br.ResultsError, pj.SigrokError, OSError, ValueError) as e:
        res.update(result="fail", why="%s: %s" % (type(e).__name__, " ".join(str(e).split())[:300]))
    except Exception as e:  # noqa: BLE001
        res.update(result="fail", why="%s: %s" % (type(e).__name__, " ".join(str(e).split())[:300]),
                   trace=traceback.format_exc()[-1500:])
    res["end"] = datetime.datetime.now().isoformat(timespec="seconds")
    return res


def run(a):
    with open(a.plan) as f:
        rows = [r for r in json.load(f)["rows"] if r["mode"] == "play"]
    if a.only:
        want = a.only.split(",")
        rows = [r for r in rows if r["id"] in want]
    done = {}
    if a.resume and os.path.exists(LEDGER):
        with open(LEDGER) as f:
            for ln in f:
                r = json.loads(ln)
                done[r["id"]] = r
    os.makedirs(OUT_DIR, exist_ok=True)
    if not a.resume and os.path.exists(LEDGER) and os.path.getsize(LEDGER):
        # a new run starts from an empty results file; the run before stays beside it
        aside = os.path.join(OUT_DIR, "results_before_%s.jsonl" % time.strftime("%Y%m%d_%H%M%S"))
        os.replace(LEDGER, aside)
        print("earlier results moved aside: %s" % br.rel(aside, ROOT), flush=True)
    npass = nfail = 0
    print("receive sweep: %d protocols, the AD3 as the sender; BUILD %s" % (len(rows), a.build), flush=True)
    for i, row in enumerate(rows):
        pid = row["id"]
        if pid in done:
            res = done[pid]
            print("%2d/%d %-18s %s (from the run before)" % (i + 1, len(rows), pid, res["result"]), flush=True)
        else:
            res = one(pid, a.serial, a.build)
            with open(LEDGER, "a") as f:
                f.write(json.dumps(res) + "\n")
            print("%2d/%d %-18s %-4s %s" % (i + 1, len(rows), pid, res["result"],
                                           res["why"] or "outbox %s; check on the recording passes"
                                           % res.get("outbox", "")), flush=True)
        npass += res["result"] == "pass"
        nfail += res["result"] != "pass"
    print("receive sweep: %d of %d pass, %d fail" % (npass, len(rows), nfail), flush=True)
    return 0 if rows and not nfail else 1


# ---------------------------------------------------------------- the page

DOC = os.path.join(ROOT, "docs", "bench_rx.md")
SWEEPS = [   # (the ledger kept, when, what changed before it)
    ("sweep1_0141", "2026-12-27 01:41", "the first run"),
    ("sweep2_0202", "2026-12-27 02:02", "after the harness's two faults were fixed (FACTORY_LOG FB-066)"),
]
PAD = {**{k: "uio%d" % k for k in range(8)}, **{8 + k: "ui%d" % k for k in range(8)},
       **{16 + k: "uo%d" % k for k in range(8)}}


SPI_CROSS = {0: (0, 3), 1: (1,), 2: (1, 2), 3: (3,)}    # master's mode: the builds of the target that pass its row


def spi_cross(master, build):
    """On the model: does the row of SPI mode `master` pass with the target
    built for mode `build`? (outbox as the right build's, and the check)"""
    require_sigrok()
    want = list(record(spi_case(master))[0].out[0])
    case = dict(spi_case(master))
    case["symbols"] = {"SPI_MODE": build}
    rig = record(case)[0]
    if list(rig.out[0]) != want or rig.out[1]:
        return False
    try:
        check_sampled(case, rig)
    except AssertionError:
        return False
    return True


def page_text():
    with open(PLAN) as f:
        plan = json.load(f)
    rows = plan["rows"]
    bad = [r["id"] for r in rows if r["mode"] not in ("play", "no")]
    if bad:
        raise RxError("the plan has rows the survey did not finish: %s" % bad)
    runs = []
    for d, when, what in SWEEPS:
        path = os.path.join(OUT_DIR, d, "results.jsonl")
        got = {}
        if os.path.exists(path):
            with open(path) as f:
                for ln in f:
                    r = json.loads(ln)
                    got[r["id"]] = r
        runs.append((d, when, what, got))
    play = [r for r in rows if r["mode"] == "play"]
    L = ["# The receive sweep: the AD3's pattern generator as the sender (BENCH 8.15)", "",
         "Written by `tools/bench_rx.py page` from `docs/bench_rx.json` (the plan, made on the golden model before the "
         "board ran) and the results each sweep wrote (`captures/bench_1225/rx/`). Method, limits and the two "
         "harness faults: `docs/BENCH.md` 8.15.", "",
         "## Result", ""]
    for d, when, what, got in runs:
        n = sum(1 for r in play if got.get(r["id"], {}).get("result") == "pass")
        L.append("- %s, %s: **%d of %d pass**, %d fail (`captures/bench_1225/rx/%s/`)." % (
            when, what, n, len(play), sum(1 for r in play if r["id"] in got) - n, d))
    L += ["", "A row passes if the outbox bytes read from the board are the golden model's and the row's own check "
          "(its judge's hidden-test check, sigrok's decoder where the row has one) passes on the AD3's 1 MS/s "
          "recording of all sixteen lines. The pattern is fixed: the sender does not react to Keyer.", "",
          "| # | Row | Firmware | Played on (pad, AD3 line) | Samples x step | Keyer drives | Outbox on the board | "
          + " | ".join(when[11:] for _, when, _, _ in runs) + " |",
          "|---|---|---|---|---|---|---|" + "---|" * len(runs)]
    back = {dio: pad for pad, (dio, _) in LINES.items()}
    for i, r in enumerate(play):
        cells = []
        for d, when, what, got in runs:
            g = got.get(r["id"])
            cells.append("not run" if g is None else ("**pass**" if g["result"] == "pass"
                                                     else "**fail**: " + g["why"].replace("|", "/")[:400]))
        last = next((got[r["id"]] for _, _, _, got in reversed(runs) if r["id"] in got), {})
        L.append("| %d | `%s` | `fw/%s`%s | %s | %d x %d ns%s | %s | %s | %s |" % (
            i + 1, r["id"], r["fw"], "" if not r["id"].startswith("spi_slave_mode") else " `-D SPI_MODE=%s`" % r["id"][-1],
            ", ".join("%s (DIO %d, %s)" % (PAD[back[d]], d, "open drain" if back[d] < 8 else "push-pull")
                      for d in r["lines"]),
            r["samples"], r["step_ns"], "" if not r.get("moved") else "; from the second sweep, %d changes one sample later (FB-066)" % r["moved"],
            ", ".join(PAD[p] for p in sorted(set(r["keyer_drives"]) | {p for p in r["pins"].values() if p >= 16})) or "nothing",
            last.get("outbox", ""), " | ".join(cells)))
    L += ["", "\"Keyer drives\": the uio pads Keyer drove at any time in the model's run and the uo pads the row "
          "names; the check reads them on the recording.", "",
          "What the four SPI rows tell apart (on the model, `spi_cross`): the mode 1 row passes only with the "
          "target built for mode 1 and the mode 3 row only with the build for mode 3. The mode 0 row also passes "
          "with the build for mode 3, and the mode 2 row with the build for mode 1: those pairs read and change "
          "their data on the same clock edges and differ only in the clock's level between frames, which such a "
          "master and target work through. So the mode 0 and mode 2 rows show a target that works with a mode 0 "
          "and a mode 2 master, not which of the two builds was loaded.", "",
          "## Rows not played, and why", "",
          "%d of the %d rows with a model on the wire are not played. The AD3 plays a fixed pattern of at most %d "
          "samples that does not react to Keyer; each reason is the survey's, on the golden model."
          % (len(rows) - len(play), len(rows), plan["samples"]), "",
          "| Row | Why not |", "|---|---|"]
    for r in rows:
        if r["mode"] != "play":
            L.append("| `%s` | %s |" % (r["id"], " ".join(r["why"].split()).replace("|", "/")[:330]))
    L += ["", "The survey replays each pattern on the golden model at %d settings of (lateness ns, rate ppm): %s; "
          "a released uio line rises %s late (measured on this bench, board idle: uio4 has the FPGA's pull-up only, "
          "uio5 the 1.51 kohm of 8.12)." % (
              len(plan["replays"]), ", ".join("(%g, %+g)" % tuple(x) for x in plan["replays"]),
              ", ".join("%s %g ns" % (PAD[int(k)], v) for k, v in sorted(plan["rise_ns"].items()))), ""]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("survey")
    s.add_argument("ids", nargs="*")
    s.add_argument("--out")
    r = sub.add_parser("run")
    r.add_argument("--serial", required=True)
    r.add_argument("--build", default="")
    r.add_argument("--plan", default=PLAN)
    r.add_argument("--only")
    r.add_argument("--resume", action="store_true")
    j = sub.add_parser("judge")
    j.add_argument("id")
    sub.add_parser("page")
    a = ap.parse_args(argv)
    if a.cmd == "page":
        with open(DOC, "w") as f:
            f.write(page_text())
        print("wrote %s" % br.rel(DOC, ROOT))
        return 0
    require_sigrok()
    if a.cmd == "survey":
        survey(a.ids, a.out)
        return 0
    if a.cmd == "judge":
        t = br.read_any(os.path.join(OUT_DIR, "rx_%s.vcd.gz" % a.id))
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "x.csv")
            br.write_csv(t, path)
            out = []
            if os.path.exists(LEDGER):                      # the outbox the board gave in that run
                with open(LEDGER) as f:
                    rows = [json.loads(ln) for ln in f if ln.strip()]
                out = [bytes.fromhex(r["outbox"].replace("(none)", "")) for r in rows if r.get("id") == a.id][-1:]
            judge_recording(case_of(a.id), path, (list(out[0]) if out else [], []))
        print("%s: the check on the kept recording passes" % a.id)
        return 0
    return run(a)


if __name__ == "__main__":
    sys.exit(main())
