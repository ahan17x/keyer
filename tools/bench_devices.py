"""The bench's real devices driven by the three-core build at once, each
judged by sigrok on an AD3 recording (docs/BENCH.md 8.11, F-019 item 2 b).

    python3 tools/bench_devices.py --serial PORT --build "BUILD" [--clock 50e6]
    python3 tools/bench_devices.py --judge bench_results/devices      (again, from the committed files)

Three tiles, three programs that are already in the repo, started in one
round trip of the bridge and running at once (no new firmware):

- tile 0: fw/i2c_master.s writes TEXT on the SSD1306 OLED (uio2 = SCL,
  uio3 = SDA, AD3 DIO 3 and 4), the start-up, the window and a full frame
  of tools/bench.py's oled_stream, fed from the Mac as it goes;
- tile 1: fw/ws2812.s sends one frame of 4 LEDs to the stick (uo2, AD3
  DIO 2): dim red, dim green, dim blue, dim white (FRAME_GRB), the whole
  frame in its inbox before the start (BENCH 6.3);
- tile 2: thread 1 of fw/melody.s plays one square tone of HZ for
  TONE_S seconds on the buzzer (uo4, AD3 DIO 1), tools/bench.py's
  tone_stream.

OWN gives uio2 and uio3 to tile 0, uo2 to tile 1, uo4 to tile 2 and every
other pin to tile 0. The run is made twice, because the AD3 records one
way at a time:

1. Record mode, 1 MS/s, the catalogue's workspace (all sixteen lines,
   tools/wf/keyer_catalogue.dwf3work): sigrok's `i2c` must read every
   transfer the firmware sent, every byte of it, each followed by the
   display's ACK (the ACK bit is driven by the real SSD1306: the firmware
   releases SDA for it, and with no display the pull-ups read NACK);
   sigrok's `pwm` on the buzzer line must read periods whose mean gives the
   tone's frequency (within 0.1 %; each period within two samples); and
   the three must run at once (the stick's frame and the tone each
   overlapping the I2C traffic in time).
2. The AD3's buffer, 25 MS/s, 32 Ki samples (1.31 ms), triggered by the
   stick line's first rise (tools/wf/keyer_stick.dwf3work, saved once from
   the GUI): sigrok's `rgb_led_ws281x` must read the four colours sent, in
   order, with no warning; the high times are measured as well (the
   datasheet's windows, tools/protomodels_ws2812.py).

Neither the stick nor the buzzer answers on a wire: the evidence of the
real stick is its colours on the video, and of the real buzzer the sound
on the video. The recordings show what Keyer sent them.

Everything committed goes to bench_results/devices/ (tools/bench_results.py):
terminal.log, verdict.json, i2c.sigrok.txt, pwm.sigrok.txt,
ws281x.sigrok.txt, devices_rec.vcd.gz (the Record CSV as an edge-only VCD,
lossless), devices_stick.csv.gz (the buffer CSV), and both .status files.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import datetime
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bench  # noqa: E402
import bench_catalogue as bc  # noqa: E402
import bench_results as br  # noqa: E402
import keyerhost as kh  # noqa: E402
import proto_judge as pj  # noqa: E402
import protomodels_ws2812 as pws  # noqa: E402

RUN = "devices"
CLOCK = 50_000_000
TEXT = "KEYER X3\nOLED TILE 0\nSTICK TILE 1\nBUZZER TILE 2"
FRAME_GRB = [(0, 8, 0), (8, 0, 0), (0, 0, 8), (4, 4, 4)]     # green, red, blue on the wire: red, green, blue, white
HZ = 440.0
TONE_S = 1.5
REC_NAME, STICK_NAME = "devices_rec", "devices_stick"
REC_RATE = 1_000_000
REC_SECONDS = 15              # the 8 s lead (WaveForms starting), the run (under 2 s on the board), margin
LEAD_S = 8.0
DIO_BUZ, DIO_STICK, DIO_SCL, DIO_SDA = 1, 2, 3, 4            # BENCH 8.1
OWN_UIO2, OWN_UIO3, OWN_UO2, OWN_UO4 = 2, 3, 8, 10           # OWN data bytes (keyerhost.OWN_BYTES)
REC_WORKSPACE = os.path.basename(bc.WORKSPACE)             # keyer_catalogue.dwf3work: all sixteen lines (8.6)
STICK_WORKSPACE = "keyer_stick.dwf3work"                  # in tools/wf/, saved once from the GUI (BENCH 8.11)
# What the GUI is told to save in each new workspace (BENCH 8.11, 8.12):
# the rate, the samples, the trigger line and edge, and how much of the
# buffer comes before the trigger. tools/test_bench_rehearsal.py's AD3
# stand-in records with these.
WORKSPACES = {"keyer_stick.dwf3work": dict(rate=25_000_000, samples=32 * 1024, trig_dio=DIO_STICK, edge="rise",
                                           pre_us=10.0)}
FREQ_TOL = 0.001              # the mean period's frequency, relative
PERIOD_SAMPLES = 2            # each period within this many samples of 1 / f
MIN_BUF_RATE = 10_000_000     # a 0.40 us high time needs at least 4 samples


class DevicesError(Exception):
    pass


def frame_bytes(grb=FRAME_GRB):
    data = [b for px in grb for b in px]
    return [len(data) & 0xFF, len(data) >> 8] + data


def rgb_texts(grb=FRAME_GRB):
    """sigrok's rgb_led_ws281x texts (GRB on the wire, RGB in the text)."""
    return ["#%02x%02x%02x" % (r, g, b) for g, r, b in grb]


def i2c_writes(stream):
    """[(addr, data)] of an i2c_master.s bytecode stream of WRITEs."""
    out, i = [], 0
    while i < len(stream):
        op = stream[i]
        if op == 0x03:
            n = stream[i + 1]
            body = stream[i + 2:i + 2 + n]
            out.append((body[0] >> 1, list(body[1:])))
            i += 2 + n
        else:
            i += 1
    return out


def plan(clock_hz=CLOCK, text=TEXT, hz=HZ, tone_s=TONE_S, height=64):
    oled, n_status = bench.oled_stream(text, height)
    tone, f = bench.tone_stream(hz, tone_s, clock_hz)
    return dict(clock_hz=clock_hz, text=text, height=height, oled=oled, oled_writes=n_status,
                writes=i2c_writes(oled), tone=tone, hz=hz, f=f, tone_s=tone_s,
                periods=int(round(hz * tone_s)), frame=frame_bytes(), colours=rgb_texts())


# ---------------------------------------------------------------- the board

def sel(mask):
    return ("w", kh.R_CORESEL, [mask])


async def prepare(t, p):
    """Chip reset, three tiles loaded and their inboxes filled, all stopped."""
    host = kh.KeyerHost(t, poll_limit=200000)
    await host.reset()
    n, ver = await host.mcid()
    if n != 3:
        raise DevicesError("MCID says %d tiles (front end version %d): load the three-core build (BENCH 8.0)"
                           % (n, ver))
    own = [0b001] * kh.OWN_BYTES
    own[OWN_UO2], own[OWN_UO4] = 0b010, 0b100
    await host.own(own)
    hs = [kh.KeyerHost(t, core=i, poll_limit=200000) for i in range(3)]
    progs = [bench._program(name, p["clock_hz"]) for name in ("i2c_master.s", "ws2812.s", "melody.s")]
    for h, (words, _) in zip(hs, progs):
        await h.stop()
        await h.load_program(words)
        await h.fifo_clear(0xF)
    await hs[2].set_pc(1, progs[2][1]["t1_init"])
    await hs[0].write(kh.R_INBOX0, p["oled"][:kh.FIFO_DEPTH])
    await hs[1].write(kh.R_INBOX0, p["frame"])
    await hs[2].write(kh.R_INBOX1, p["tone"])
    return host, hs


async def go(host, hs, p):
    """Start all three in one round trip, feed the OLED, read every status."""
    await host.batch([sel(0b011), ("w", kh.R_CTRL, [1]), sel(0b100), ("w", kh.R_CTRL, [2]), sel(0b001)])
    if len(p["oled"]) > kh.FIFO_DEPTH:
        await hs[0].push(0, p["oled"][kh.FIFO_DEPTH:])
    st0 = await hs[0].pop(0, p["oled_writes"], wait=True)
    st1 = await hs[1].pop(0, 1, wait=True)
    st2 = await hs[2].pop(1, 1, wait=True)
    await host.batch([sel(0b111), ("w", kh.R_CTRL, [0]), sel(0b001)])
    return dict(oled=list(st0), stick=list(st1), tone=list(st2))


def record_run(t, p, a, name=REC_NAME):
    """Run 1: Record mode at 1 MS/s with the catalogue's workspace."""
    host, hs = kh.run_sync(prepare(t, p))
    env = dict(os.environ, KEYER_WF_WORKSPACE=os.path.join(ROOT, "tools", "wf", REC_WORKSPACE))
    cap = subprocess.Popen(["bash", os.path.join(HERE, "wf_capture.sh"), name, str(a.seconds), str(REC_RATE)],
                           cwd=ROOT, env=env)
    time.sleep(a.lead)
    st = kh.run_sync(go(host, hs, p))
    if cap.wait() != 0:
        raise DevicesError("the recording failed (captures/wf/%s.status)" % name)
    return os.path.join(ROOT, "captures", "wf", name + ".csv"), st


def stick_run(t, p, a, name=STICK_NAME):
    """Run 2: the AD3's buffer, triggered by the stick line's first rise."""
    host, hs = kh.run_sync(prepare(t, p))
    env = dict(os.environ, KEYER_WF_WORKSPACE=os.path.join(ROOT, "tools", "wf", STICK_WORKSPACE))
    status = os.path.join(ROOT, "captures", "wf", name + ".status")
    if os.path.exists(status):          # an earlier run's "armed" must not start this one early (FB-048)
        os.remove(status)
    cap = subprocess.Popen(["bash", os.path.join(HERE, "wf_capture_buf.sh"), name, "30"], cwd=ROOT, env=env)
    for _ in range(900):
        if os.path.exists(status) and "armed" in open(status).read():
            break
        if cap.poll() is not None:
            break
        time.sleep(0.1)
    time.sleep(0.5)
    st = kh.run_sync(go(host, hs, p))
    if cap.wait() != 0:
        raise DevicesError("the buffer capture failed (captures/wf/%s.status)" % name)
    return os.path.join(ROOT, "captures", "wf", name + ".csv"), st


def status_lines(st, p):
    ok0 = st["oled"] == [0] * p["oled_writes"]
    ok1 = st["stick"] == [0]
    ok2 = st["tone"] == [0]
    return ok0 and ok1 and ok2, [
        "tile 0 (OLED): %d writes, status %s%s" % (p["oled_writes"], " ".join("%02X" % b for b in st["oled"]),
                                                   "" if ok0 else "  NOT ALL ACKed (as the firmware saw it)"),
        "tile 1 (stick): one frame of %d LEDs, status %s%s" % (len(FRAME_GRB), " ".join("%02X" % b for b in st["stick"]),
                                                               "" if ok1 else "  NOT the whole frame"),
        "tile 2 (buzzer): %.3f Hz for %.2f s, status %s%s" % (p["f"], p["tone_s"],
                                                             " ".join("%02X" % b for b in st["tone"]),
                                                             "" if ok2 else "  LATE (the host fell behind)")]


# ---------------------------------------------------------------- the judges

def _decode(table, signals, stack, t0=None, t1=None):
    with tempfile.TemporaryDirectory() as d:
        vcd, off = br.sigrok_vcd(table, os.path.join(d, "x.vcd"), signals, t0, t1)
        anns = pj.decode(vcd, stack)
    return [pj.Ann(a.start + off, a.end + off, a.pd, a.row, a.text) for a in anns]


def span(table, dio):
    """(first change, last change) of a DIO line in ns, or None."""
    e = table.edges_ns(br.channel(table, dio))
    return (e[1][0], e[-1][0]) if len(e) > 1 else None


def judge_i2c(table, p, margin_ns=100_000):
    """(ok, lines, annotations). Every write as sent, every byte ACKed."""
    sp = span(table, DIO_SCL)
    if sp is None:
        return False, ["i2c: SCL (DIO 3) never moved"], []
    anns = _decode(table, {"scl": DIO_SCL, "sda": DIO_SDA}, ["i2c:scl=scl:sda=sda"], max(0, sp[0] - margin_ns),
                   sp[1] + margin_ns)
    transfers, cur = [], None
    for a in anns:
        if a.row != "Address/data":
            continue
        if a.text == "Start":
            cur = []
        elif a.text == "Stop":
            if cur is not None:
                transfers.append(cur)
            cur = None
        elif cur is not None and a.text not in ("Write", "Read"):     # the R/W bit, also in the address
            cur.append(a.text)
    want = [["Address write: %02X" % addr, "ACK"] + [x for b in data for x in ("Data write: %02X" % b, "ACK")]
            for addr, data in p["writes"]]
    warn = [a for a in anns if a.row == "Warnings"]
    nbytes = sum(len(d) for _, d in p["writes"])
    acks = sum(t.count("ACK") for t in transfers)
    nacks = sum(t.count("NACK") for t in transfers)
    lines = []
    ok = transfers == want and not warn
    if ok:
        lines.append("i2c (sigrok on DIO 3, 4): %d transfers, %d data bytes to %02X, as sent; every address and "
                     "byte ACKed (%d ACKs, by the display), no NACK, no warning"
                     % (len(transfers), nbytes, p["writes"][0][0], acks))
    else:
        lines.append("i2c (sigrok on DIO 3, 4): NOT as sent: %d transfers read (%d sent), %d ACKs, %d NACKs, "
                     "%d warnings" % (len(transfers), len(want), acks, nacks, len(warn)))
        for i, (w, g) in enumerate(zip(want, transfers)):
            if w != g:
                j = next((k for k, (x, y) in enumerate(zip(w, g)) if x != y), min(len(w), len(g)))
                lines.append("  transfer %d, item %d: read %r, sent %r" % (i, j, g[j] if j < len(g) else None,
                                                                         w[j] if j < len(w) else None))
                break
        for a in warn[:3]:
            lines.append("  warning at %.1f us: %s" % (a.start / 1e3, a.text))
    return ok, lines, anns


def judge_buzzer(table, p):
    """(ok, lines, annotations): the tone's frequency from sigrok's pwm."""
    sp = span(table, DIO_BUZ)
    if sp is None:
        return False, ["buzzer: DIO 1 never moved"], [], None
    anns = _decode(table, {"buz": DIO_BUZ}, ["pwm:data=buz"], max(0, sp[0] - 10_000), sp[1] + 10_000)
    per = [a.end - a.start for a in anns if a.row == "Periods"]
    sample = 1e9 / table.rate
    want = 1e9 / p["f"]
    if not per:
        return False, ["buzzer (sigrok pwm on DIO 1): no period read"], anns, None
    mean = sum(per) / len(per)
    f = 1e9 / mean
    worst = max(abs(x - want) for x in per)
    n_ok = p["periods"] - 2 <= len(per) <= p["periods"]
    ok = abs(f / p["f"] - 1) <= FREQ_TOL and worst <= PERIOD_SAMPLES * sample + FREQ_TOL * want and n_ok
    lines = ["buzzer (sigrok pwm on DIO 1): %d periods (the tone has %d), mean %.2f us = %.3f Hz (sent %.3f Hz, "
             "%+.3f %%), each within %.1f us of %.2f us%s"
             % (len(per), p["periods"], mean / 1e3, f, p["f"], (f / p["f"] - 1) * 100, worst / 1e3, want / 1e3,
                "" if ok else "  NOT as sent")]
    return ok, lines, anns, f


def judge_together(table):
    """The three lines active at once in the Record recording: the stick's
    frame and the tone each overlap the I2C traffic (SCL's or SDA's first
    edge to the last). The frame (about 0.12 ms) ends before the tone's
    first edge, which comes half a period (1.14 ms at 440 Hz) after tile 2
    starts, so the frame and the tone do not overlap each other."""
    scl = span(table, DIO_SCL)
    try:
        sda = span(table, DIO_SDA)
    except br.ResultsError:
        sda = None
    buz, stick = span(table, DIO_BUZ), span(table, DIO_STICK)
    if not (scl and buz and stick):
        return False, ["at once: a line never moved (SCL %s, buzzer %s, stick %s)" % (scl, buz, stick)]
    i2c = (min(scl[0], sda[0]) if sda else scl[0], max(scl[1], sda[1]) if sda else scl[1])
    z = min(i2c[0], buz[0], stick[0])

    def ms(x):
        return (x - z) / 1e6

    def over(a, b):
        return a[0] <= b[1] and b[0] <= a[1]
    o_stick, o_buz = over(stick, i2c), over(buz, i2c)
    ok = o_stick and o_buz
    return ok, ["at once: I2C active %.3f to %.3f ms, the stick's frame %.3f to %.3f ms, the buzzer %.3f to %.3f ms "
                "(from the first edge of the three): %s"
                % (ms(i2c[0]), ms(i2c[1]), ms(stick[0]), ms(stick[1]), ms(buz[0]), ms(buz[1]),
                   "the frame and the tone each overlap the I2C traffic" if ok else
                   "NOT at once (frame overlapping I2C: %s, tone overlapping I2C: %s)" % (o_stick, o_buz))]


def high_times(table, dio=DIO_STICK):
    e = table.edges_ns(br.channel(table, dio))
    return [t1 - t0 for (t0, v0), (t1, _) in zip(e, e[1:]) if v0 == 1]


def judge_stick(table, p):
    """(ok, lines, annotations): sigrok's colours equal the frame sent."""
    lines = []
    if table.rate < MIN_BUF_RATE:
        return False, ["stick: the buffer is %.0f S/s; a 0.40 us high time needs at least %.0f (the workspace's "
                       "rate)" % (table.rate, MIN_BUF_RATE)], []
    anns = _decode(table, {"din": DIO_STICK}, ["rgb_led_ws281x:din=din"])
    got = [a.text for a in anns if a.row == "RGB values"]
    warn = [a for a in anns if "arning" in a.row]
    highs = high_times(table)
    lo, hi = pws.WS2812B_NS["t0h"], pws.WS2812B_NS["t1h"]
    sample = 1e9 / table.rate
    zero = [h for h in highs if h < (lo[1] + hi[0]) / 2]
    one = [h for h in highs if h >= (lo[1] + hi[0]) / 2]
    in_win = all(lo[0] - sample <= h <= lo[1] + sample for h in zero) and \
        all(hi[0] - sample <= h <= hi[1] + sample for h in one)
    nbits = 24 * len(p["colours"])
    ok = got == p["colours"] and not warn and len(highs) == nbits
    lines.append("stick (sigrok rgb_led_ws281x on DIO 2, %.0f MS/s buffer): %s; sent %s: %s"
                 % (table.rate / 1e6, " ".join(got) or "nothing", " ".join(p["colours"]),
                    "as sent, no warning" if ok else "NOT as sent (%d warnings, %d bits)" % (len(warn), len(highs))))
    if zero and one:
        lines.append("  high times: a 0 %d to %d ns, a 1 %d to %d ns (one sample %d ns; the datasheet's windows "
                     "%d to %d and %d to %d ns: %s)" % (min(zero), max(zero), min(one), max(one), sample, lo[0],
                                                        lo[1], hi[0], hi[1], "inside" if in_win else "OUTSIDE"))
    others = {d: len(table.edges_ns(br.channel(table, d))) - 1 for d in (DIO_SCL, DIO_BUZ)
              if any(n.replace(" ", "").lower() == "dio%d" % d for n in table.names)}
    if others:
        lines.append("  in the same %.2f ms: SCL (DIO 3) %d edges, the buzzer (DIO 1) %d edges"
                     % (table.n / table.rate * 1e3, others.get(DIO_SCL, 0), others.get(DIO_BUZ, 0)))
    return ok, lines, anns


def judge_files(rec, stick, p, out_dir=None):
    """Both recordings judged; (ok, lines, results). With out_dir, the
    sigrok texts are written there."""
    t_rec = br.read_any(rec)
    t_stick = br.read_any(stick)
    ok1, l1, a1 = judge_i2c(t_rec, p)
    ok2, l2, a2, f = judge_buzzer(t_rec, p)
    ok3, l3 = judge_together(t_rec)
    ok4, l4, a4 = judge_stick(t_stick, p)
    if out_dir:
        br.write_annotations(os.path.join(out_dir, "i2c.sigrok.txt"), [a for a in a1 if a.row in
                                                                     ("Address/data", "Warnings")])
        br.write_annotations(os.path.join(out_dir, "pwm.sigrok.txt"), a2)
        br.write_annotations(os.path.join(out_dir, "ws281x.sigrok.txt"), [a for a in a4 if a.row != "Bits"])
    res = dict(i2c=ok1, buzzer=ok2, buzzer_hz=f, at_once=ok3, stick=ok4,
               record=dict(rate=t_rec.rate, samples=t_rec.n), buffer=dict(rate=t_stick.rate, samples=t_stick.n))
    return ok1 and ok2 and ok3 and ok4, l1 + l2 + l3 + l4, res


# ---------------------------------------------------------------- main

def board(a, p, out):
    t = kh.open_serial(a.serial, int(p["clock_hz"]))
    try:
        print("run 1 of 2: Record mode, %d MS/s, the catalogue's workspace; WaveForms starts (%.0f s)"
              % (REC_RATE // 1_000_000, a.lead))
        rec, st_a = record_run(t, p, a)
        ok_a, lines = status_lines(st_a, p)
        for ln in lines:
            print("  " + ln)
        print("run 2 of 2: the buffer, triggered by the stick's first rise (tools/wf/keyer_stick.dwf3work)")
        stick, st_b = stick_run(t, p, a)
        ok_b, lines = status_lines(st_b, p)
        for ln in lines:
            print("  " + ln)
    finally:
        t.close()
    wf = os.path.join(ROOT, "captures", "wf")
    for nm in (REC_NAME, STICK_NAME):
        br.copy_if(os.path.join(wf, nm + ".status"), os.path.join(out, nm + ".status"))
    br.csv_to_vcd_gz(rec, os.path.join(out, REC_NAME + ".vcd.gz"))
    br.gzip_file(stick, os.path.join(out, STICK_NAME + ".csv.gz"))
    return rec, stick, ok_a and ok_b, dict(run1=st_a, run2=st_b)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--serial", help="the Dock's serial port")
    src.add_argument("--judge", metavar="DIR", help="judge the committed files in DIR again (no board)")
    ap.add_argument("--build", default="", help="git describe of the bitstream's commit, with N=3")
    ap.add_argument("--clock", type=float, default=CLOCK)
    ap.add_argument("--text", default=TEXT, help="the OLED text (lines split at \\n)")
    ap.add_argument("--hz", type=float, default=HZ)
    ap.add_argument("--tone-seconds", type=float, default=TONE_S)
    ap.add_argument("--height", type=int, choices=(32, 64), default=64)
    ap.add_argument("--seconds", type=float, default=REC_SECONDS)
    ap.add_argument("--lead", type=float, default=LEAD_S)
    a = ap.parse_args(argv)
    p = plan(int(a.clock), a.text.replace("\\n", "\n"), a.hz, a.tone_seconds, a.height)
    if a.judge:
        ok, lines, _ = judge_files(os.path.join(a.judge, REC_NAME + ".vcd.gz"),
                                   os.path.join(a.judge, STICK_NAME + ".csv.gz"), p)
        for ln in lines:
            print(ln)
        print("devices %s" % ("OK" if ok else "NOT OK"))
        return 0 if ok else 1
    out = br.run_dir(RUN, ROOT)
    with br.terminal_log(os.path.join(out, "terminal.log")):
        print("bench_devices: BUILD %s, %s, %.0f MHz" % (a.build or "(not given)",
                                                         datetime.datetime.now().isoformat(timespec="seconds"),
                                                         p["clock_hz"] / 1e6))
        print("prediction: tile 0 writes %r on the OLED (%d writes, every byte ACKed by the display); tile 1 "
              "one frame %s on the stick; tile 2 %.3f Hz for %.2f s on the buzzer; all three at once"
              % (p["text"].replace("\n", " / "), p["oled_writes"], " ".join(p["colours"]), p["f"], p["tone_s"]))
        verdict = dict(run=RUN, section="BENCH 8.11", build=a.build, clock_hz=p["clock_hz"],
                       date=datetime.datetime.now().isoformat(timespec="seconds"),
                       prediction=dict(text=p["text"], oled_writes=p["oled_writes"], colours=p["colours"],
                                       hz=p["f"], tone_s=p["tone_s"]))
        try:
            rec, stick, st_ok, st = board(a, p, out)
            ok, lines, res = judge_files(rec, stick, p, out)
        except (DevicesError, kh.KeyerError, br.ResultsError, pj.SigrokError, OSError) as e:
            print("devices: %s" % e)
            verdict.update(ok=False, error=str(e))
            br.save_json(os.path.join(out, "verdict.json"), verdict)
            return 2
        for ln in lines:
            print(ln)
        ok = ok and st_ok
        verdict.update(ok=ok, statuses=st, statuses_ok=st_ok, results=res, lines=lines)
        print("devices %s" % ("OK" if ok else "NOT OK"))
        br.save_json(os.path.join(out, "verdict.json"), verdict)
        print("saved %s/ (commit it: git add %s)" % (br.rel(out, ROOT), br.RESULTS))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
