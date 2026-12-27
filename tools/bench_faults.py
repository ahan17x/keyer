"""The fault matrix on the FPGA board (docs/BENCH.md 8.5, docs/faults.md,
FACTORY_LOG F-011 b and F-012 3): one core sends, one flips a bit, one
captures, and the AD3 records both copies of the line for sigrok.

    python3 tools/bench_faults.py ID --model [--clock 50e6]
    python3 tools/bench_faults.py ID --serial PORT --build "BUILD" [--clock 50e6]
    python3 tools/bench_faults.py ID --csv captures/wf/fault_ID.csv [--clock 50e6]

ID is a row of docs/faults.md with a line (one pin). The three tiles are set
up exactly as tools/faults.py does on the golden model (docs/faults.md
section 1): tile 0 runs the protocol's firmware with its judge's
rtl_case() message; the crossbar passes the line to uio0 with XOR (owned by
tile 1, the flipped copy) and to uio2 without (the clean copy); tile 1 runs
fw/fault_at.s to invert uio0 for one unit interval; tile 2 runs it to arm
its capture engine on uio0 to uio3. A line on a `uo` pin reaches the
crossbar through a jumper from its pad to the `ui` pin the model names.

--model: the golden model at the board's clock (50 MHz), rule 3 applied to
that run: where the flip falls, its width, the outcome from sigrok, and
tile 2's capture. It writes `captures/bench/faults_ID_model.json`, the
prediction the board run is compared with. The board's clock differs from
the matrix's (60 MHz or the judge's RTL_CLK_HZ), so this outcome is the
bench's own prediction, not docs/faults.md's row.

--serial: the model first (as --model), then the board: chip reset, the
same host writes in the same order, an AD3 recording (Record mode, 1 MS/s,
the catalogue's workspace, DIO 3 = uio2 the clean copy, DIO 5 = uio0 the
flipped copy), tile 0 started once the recording runs. Then:
1. tile 2's capture is read through the host: the two copies must differ
   in exactly one span, the flip's width (rule 7); it is also compared with
   the model's capture, entry for entry (the board's goes on with idle
   entries until it is read);
2. the recording: the judge's check() must pass with the line taken from
   DIO 3 (rule 5), and every sigrok call it makes is repeated with the line
   taken from DIO 5, from the judge compiled without its asserts (rule 6);
   the outcome is named by tools/faults.py's classify(), from sigrok alone.
It writes `captures/bench/faults_ID.json` with BUILD and both outcomes.

--csv: step 2 again on an existing recording (no board).

--live N (with --serial): the film shot of docs/VIDEO.md. No recording
here: the WaveForms app holds the AD3 and shows the two copies live
(Repeated mode, trigger on DIO 6). The board run of --serial, without the
AD3, N times, one every --every seconds; each prints tile 2's verdict
(rule 7). The outcome from sigrok is the recorded run's (--serial alone).

    python3 tools/bench_faults.py --ws2812 --model [--led 2]
    python3 tools/bench_faults.py --ws2812 --serial PORT --build "BUILD" [--live N --every S]

--ws2812: the LED version (F-016 3, BENCH 8.5, the first shot of
docs/VIDEO.md's edit), where the flipped bit is a colour on the WS2812
stick. Tile 0 runs fw/ws2812.s with DOUT = uo5 (a symbol override; the
file is unchanged), whose jumper takes the line to ui7; the crossbar passes
ui7 to uio0 (AD3 DIO 5) and uio1 (the stick's DIN, moved to J4-6 for this
run) with XOR, both owned by tile 1, and to uio2 without. Each frame is 4
LEDs of dim blue (#000008), the whole frame in tile 0's inbox before it
starts (the bridge brings a byte every 87 us, the stick takes one every
10 us). On a flipped frame tile 1 (fault_at.s, restarted, no chip reset)
inverts uio0 and uio1 from the clean copy's fall of frame bit 56 (LED 2's
red top bit, a 0) to where a 1 falls: the stick reads a 1, LED 2 turns
#800008. Tile 2's capture engine, armed by the host to start at the clean
copy's first rise, records the three copies; each is read by
tools/protomodels_ws2812.py's WS2812B model (the datasheet's windows).
--model plans it: tile 1's delay and width found as tools/faults.py's
run_one finds them, then a clean and a flipped frame with the stick
modelled on uio1; it prints the LED colours before and after and writes
captures/bench/ws_flip_model.json. --serial: the plan, then on the board a
clean and a flipped frame (--every apart), or with --live N, N frames,
clean and flipped in turn (the film shot); each frame's capture must equal
the plan's, entry for entry. The AD3 records nothing here: 1 MS/s cannot
see a 0.4 us pulse. Writes captures/bench/ws_flip.json.

    python3 tools/bench_faults.py --midi SONG.mid --model [--note N] [--bit B]
    python3 tools/bench_faults.py --midi SONG.mid --serial PORT --build "BUILD"
    python3 tools/bench_faults.py --midi SONG.mid --serial PORT --build "BUILD" --delay 4
    python3 tools/bench_faults.py --midi SONG.mid --csv captures/wf/flip_song.csv

--midi: the MIDI version (F-018 2, BENCH 8.5). Tile 0 plays SONG.mid with
fw/song.s, its MIDI on uo5 (-D MIDI=21; the file has uo3), so the jumper of
W2 and W4 takes it to ui7; the buzzer (uo4) and the stick (uo2) play as in
BENCH 8.7. The crossbar passes ui7 to uio0 (AD3 DIO 5) with tile 1's XOR
and to uio2 (DIO 3) without. Tile 1 (fault_at.s) inverts uio0 for exactly
one bit time, the cell of bit B (default 0) of the key byte of Note-On N
(default 0, the melody's first): that note's key changes by 2**B and no
other byte changes. Tile 2 (fault_at.s) starts its capture engine four bit
times before that message and records both copies (64 entries). Both are
timed from the line's first edge (song.s raising the MIDI pin), so the
note must start within fault_at.s's reach, 15.3 M cycles (0.306 s at 50
MHz): the plan starts the melody at its first message (the file's leading
silence left out) after a lead-in of MIDI_LEAD_S. The song plan is
tools/song.py's (setup messages in the lead-in, the top line on the
buzzer); it is written to captures/song/flip_plan.json for `song.py check`.
--model: two runs of the golden model: a short one that measures
fault_at.s's overheads, then the run itself, up to tile 2's capture being
full; it checks that the copies differ in exactly the planned bit cell and
in nothing else, reads both copies with sigrok (uart at 31,250 baud, then
midi) and writes captures/bench/midi_flip_model.json, which --serial
reuses when the file, the clock, N, B and the programs are the same.
--serial: the board, the whole melody, recorded by the AD3 (Record mode,
250 kHz, the catalogue's workspace); then tile 2's capture must equal the
model's entry for entry, the recording must show the copies differing once
for one bit time where the model put it, sigrok must read the same
messages on both copies but the chosen one, and tools/song.py's decoder
must read the whole melody as the plan on DIO 3 and as the plan with that
one key changed on DIO 5. Writes captures/bench/midi_flip.json. --csv
judges such a recording again. --delay N (with --serial): the input to
output delay through the crossbar, N times: no flip, tile 0 starts the
melody, the AD3 fills its buffer (100 MS/s, 32 Ki samples, the workspace of
BENCH 8.6 step 2) from the first start bit, and every edge of uo5 (DIO 6)
is paired with the next edge of uio2 (DIO 3) and of uio0 (DIO 5). SEMANTICS
18.2 predicts 2 cycles (40 ns at 50 MHz) at every edge. Writes
captures/bench/midi_delay.json.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (HERE, os.path.join(HERE, "judges")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import ad3_capture  # noqa: E402
import bench_catalogue as bc  # noqa: E402
import faults  # noqa: E402
import keyerhost as kh  # noqa: E402
import proto_judge as pj  # noqa: E402
import song  # noqa: E402

CLEAN_DIO = 3        # uio2 = J4-7 (the OLED's SCL wire, section 1): the clean copy
FLIP_DIO = 5         # uio0 = J4-5 (DIO 5 moved off the heartbeat, BENCH 8.1, W1): the flipped copy
OUT = os.path.join(ROOT, "captures", "bench")
WIRE_HOLE = {15: "J6-9 (ui7)", 14: "J6-8 (ui6)", 13: "J6-7 (ui5)", 12: "J6-6 (ui4)", 11: "J6-5 (ui3)"}


class BenchError(Exception):
    pass


def plan(pid, clk_hz):
    """The golden model's run of row `pid` at `clk_hz`: everything the board
    run repeats, and the prediction. Returns a JSON-able dict."""
    row = faults.table().get(pid)
    if row is None or not row.lines:
        raise BenchError("%s: no line in docs/faults.md section 4 (not applicable there)" % pid)
    if len(row.lines) != 1:
        raise BenchError("%s: a pair of lines; the bench run takes one line" % pid)
    case = faults.case_of(pid, clk_hz=clk_hz)
    if case["models"]:
        raise BenchError("%s: the case needs the judge's model of the other side on the wire; "
                         "the bench has none (BENCH.md 7.3)" % pid)
    missing = [n for n, p in case["pins"].items() if p not in bc.BENCH_DIO]
    if missing:
        raise BenchError("%s: pins %s are outside the bench set (F-007)" % (pid, missing))
    r = faults.run_one(pid, clk_hz=clk_hz)
    if r.rig is None:
        raise BenchError("%s at %d Hz: not applicable on the model: %s" % (pid, clk_hz, r.detail))
    rig = r.rig
    line = case["pins"][row.lines[0]]
    return dict(id=pid, clk_hz=clk_hz, line=row.lines[0], pin=line, src=rig.src[0],
                wire={str(p): w for p, w in rig.wire.items()},
                flip_arg=list(rig.flip_arg), cap_arg=list(rig.cap_arg), flipmask=rig.flipmask,
                mask=rig.mask, first_edge=rig.first_edge, flip=list(r.flip), ui=r.ui,
                outcome=r.outcome, detail=r.detail, capture=[list(e) for e in rig.cap_entries])


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1)
    return path


# ---------------------------------------------------------------- the board

async def setup(t, case, p):
    """The host writes of tools/faults.py's FaultRig, in its order, after a
    chip reset. Leaves tiles 1 and 2 running (waiting for the line's first
    change) and tile 0 loaded with its inbox, stopped. Returns the three
    tile hosts."""
    host = kh.KeyerHost(t)
    await host.reset()
    n, ver = await host.mcid()
    if n != 3:
        raise BenchError("MCID says %d tiles (front end version %d): load the three-core build (BENCH 8.0)"
                         % (n, ver))
    hs = [kh.KeyerHost(t, core=i) for i in range(3)]
    words, _, _ = pj.assemble(pj.fw_path(case["fw"]), int(case["clk_hz"]), case.get("symbols"),
                              case.get("max_words", 256))
    used = max(i for i, w in enumerate(words) if w) + 1
    await hs[0].load_program(words[:used])
    fa = faults.fault_words(p["src"])
    for i in (1, 2):
        await hs[i].load_program(fa)
    own = [0x01] * kh.OWN_BYTES
    cfg = [0] * kh.PASS_BYTES
    own[faults.FLIP[0]] = own[faults.CLEAN[0]] = 0x02
    cfg[faults.FLIP[0]] = kh.pass_byte(p["src"], xor=True)
    cfg[faults.CLEAN[0]] = kh.pass_byte(p["src"])
    await host.own(own)
    await host.passthru(cfg)
    await hs[2].capture_config(0, p["mask"], base=faults.CAP_BASE, length=faults.CAP_LEN)
    await hs[2].push(0, faults.fault_inbox(1, 0, p["cap_arg"][0], p["cap_arg"][1]))
    await hs[2].run(1)
    await hs[1].push(0, faults.fault_inbox(0, p["flipmask"], p["flip_arg"][0], p["flip_arg"][1]))
    await hs[1].run(1)
    await hs[0].push(0, case["inbox"])
    return hs


async def read_capture(hs):
    await hs[2].stop()
    await hs[2].capture_disarm()
    return await hs[2].capture_read()


def capture_verdict(ent, p):
    """Rule 7 on the board's capture, and the comparison with the model's.
    Returns (ok, line)."""
    if not ent:
        return False, "tile 2's capture is empty"
    per = kh.expand_capture(ent, 0)
    diff = [i for i, v in enumerate(per) if ((v >> faults.FLIP[0]) ^ (v >> faults.CLEAN[0])) & 1]
    if not diff:
        return False, "tile 2's capture shows no flip (%d entries)" % len(ent)
    if diff != list(range(diff[0], diff[0] + len(diff))):
        return False, "tile 2's capture shows the copies differing in more than one span"
    # the model drains its capture when its run ends; the board's is read
    # seconds later, so it goes on with idle entries (the last level, 4095
    # cycles each): the model's entries but its last (cut short there) must
    # start it, and nothing but the last level may follow
    m = p["capture"]
    got = [list(e) for e in ent]
    rest = got[len(m) - 1:]
    same = got[:len(m) - 1] == m[:-1] and bool(rest) and all(e[1] == m[-1][1] for e in rest)
    ok = abs(len(diff) - p["ui"]) <= 1
    # QA F12: a capture that is not the model's is a fail, not a remark
    return ok and same, ("tile 2's capture: the copies differ once, for %d cycles (the flip asked for %d), "
                "%d entries; %s" % (len(diff), p["ui"], len(ent),
                                    "equal to the model's, entry for entry (its %d, then idle to the read)"
                                    % len(m) if same else
                                    "NOT equal to the model's capture (%d entries)" % len(m)))


def run_board(case, p, args, name):
    t = kh.open_serial(args.serial, int(p["clk_hz"]))
    hs = kh.run_sync(setup(t, case, p))
    env = dict(os.environ, KEYER_WF_WORKSPACE=os.environ.get("KEYER_WF_WORKSPACE", bc.WORKSPACE))
    cap = subprocess.Popen(["bash", os.path.join(HERE, "wf_capture.sh"), name, str(args.seconds),
                            str(int(args.rate))], cwd=ROOT, env=env)
    time.sleep(args.lead)
    kh.run_sync(hs[0].run(1))
    if cap.wait() != 0:
        raise BenchError("the capture failed (captures/wf/%s.status)" % name)
    ent = kh.run_sync(read_capture(hs))
    t.close()
    return os.path.join(ROOT, "captures", "wf", name + ".csv"), ent


# ---------------------------------------------------------------- the recording

def rigs(path, case, p, clk_hz):
    """Two CaptureRigs of one recording: the line taken from DIO 3 (clean)
    and from DIO 5 (flipped), every other pin from its F-007 channel."""
    t_end, sigs = ad3_capture.read_capture(path)
    out = {}
    for which, ch in (("clean", CLEAN_DIO), ("flip", FLIP_DIO)):
        dio = dict(bc.BENCH_DIO)
        dio[p["pin"]] = ch
        out[which] = bc.CaptureRig(sigs, t_end, clk_hz, dio)
    return out


def recorded_span(r, p):
    """Where the two copies differ in the recording: [(start, end)] in
    cycles, and the clean line's first edge."""
    c, f = r["clean"].edges(p["pin"]), r["flip"].edges(p["pin"])
    ts = sorted({x for x, _ in c} | {x for x, _ in f})

    def at(e, x):
        v = e[0][1]
        for t, b in e:
            if t > x:
                break
            v = b
        return v
    spans, cur = [], None
    for x in ts:
        d = at(c, x) != at(f, x)
        if d and cur is None:
            cur = x
        elif not d and cur is not None:
            spans.append((cur, x))
            cur = None
    first = c[1][0] if len(c) > 1 else None
    return spans, first


def judge_recording(pid, path, p, clk_hz):
    """Rules 5 and 6 on a bench recording: (outcome, detail, verdict on the
    flipped copy, spans, first edge)."""
    case = faults.case_of(pid, clk_hz=clk_hz)
    r = rigs(path, case, p, clk_hz)
    spans, first = recorded_span(r, p)
    try:
        case["check"](r["clean"])
    except AssertionError as e:
        return "n/a", "the clean copy does not pass the judge: %s" % str(e)[:300], None, spans, first
    try:
        case["check"](r["flip"])
        verdict = "pass"
    except AssertionError as e:
        verdict = "fail " + str(e)[:200]
    case2 = faults.case_of(pid, asserts=False, clk_hz=clk_hz)
    calls = {}
    for which in ("clean", "flip"):
        got = calls[which] = []
        try:
            with faults.hook_sigrok(case2.get("_module"), lambda stack, res, got=got: got.append((stack, res))):
                case2["check"](r[which])
        except Exception:               # noqa: BLE001: past a stripped assert anything may fail
            pass
    if len(calls["flip"]) < len(calls["clean"]):
        raise BenchError("the check made %d sigrok calls on the clean copy and %d on the flipped one"
                         % (len(calls["clean"]), len(calls["flip"])))
    pairs = [(a[0], a[1], b[1]) for a, b in zip(calls["clean"], calls["flip"])]
    outcome, detail = faults.classify(pairs)
    return outcome, detail, verdict, spans, first


def us(cycles, clk):
    return cycles * 1e6 / clk


def live(case, p, a, t=None, wait=None):
    """--live: the board run N times with no AD3 recording; True if every
    capture shows the one flip. `t` and `wait` (the run's wait) for a test
    on the model."""
    own = t is None
    if own:
        t = kh.open_serial(a.serial, int(p["clk_hz"]))
    if wait is None:
        def wait():
            time.sleep(max(0.2, int(case["cycles"]) / p["clk_hz"] + 0.1))
    ok = True
    try:
        for i in range(a.live):
            t0 = time.time()
            hs = kh.run_sync(setup(t, case, p))
            kh.run_sync(hs[0].run(1))
            wait()
            cok, line = capture_verdict(kh.run_sync(read_capture(hs)), p)
            ok &= cok
            print("%s: live %d of %d: %s" % (case.get("id", ""), i + 1, a.live, line), flush=True)
            time.sleep(max(0.0, a.every - (time.time() - t0)))
    finally:
        if own:
            t.close()
    return ok


# ---------------------------------------------------------------- the LED version (F-016 3)

WS_LEDS = 4              # the frame: 2 + 12 bytes fit the 16-byte inbox before it starts (bench_rates.ws_once)
WS_GRB = (0, 0, 8)       # every LED dim blue, as BENCH 8.3's T0H sweep (green, red, blue: the wire's order)
WS_LED = 2               # the LED whose red byte's top bit tile 1 turns from 0 into 1
WS_DOUT = 21             # uo5: ws2812.s's DOUT here (-D DOUT=21), so the jumper of W2 and W4 takes it to ui7
WS_SRC = 15              # ui7
WS_STICK = 1             # uio1 = J4-6: the stick's DIN for this run, a second flipped copy
WS_FLIPMASK = 0b0011     # tile 1 inverts uio0 (AD3 DIO 5) and uio1 (the stick) in the same cycle
WS_CAPMASK = 0b0111      # tile 2 records uio0, uio1 and uio2 (the clean copy)
WS_CAP_LEN = 240         # entries: a 4-LED frame takes 193; tile 2 runs nothing; under 256, so 8-bit on any tile
WS_NAMES = ("flipped (uio0)", "the stick (uio1)", "clean (uio2)")


def ws_frame_bytes(grb=WS_GRB, leds=WS_LEDS):
    data = list(grb) * leds
    return [len(data) & 0xFF, len(data) >> 8] + data


def ws_bit_index(led=WS_LED):
    """The frame bit tile 1 flips: LED `led`'s red byte (the second), its
    top bit, sent first."""
    return 24 * led + 8


def ws_words(clk_hz):
    words, syms, _ = pj.assemble(os.path.join(ROOT, "fw", "ws2812.s"), clk_hz, {"DOUT": WS_DOUT})
    used = max(i for i, w in enumerate(words) if w) + 1
    return words[:used], syms


def ws_timing(clk_hz):
    import protomodels_ws2812 as wsm
    return wsm.cycles_from_ns(1e9 / clk_hz)


def colour(grb):
    """'#RRGGBB dim blue' for a (green, red, blue) pixel: dim under 32 of
    255, a channel named if at least a quarter of the brightest."""
    g, r, b = grb
    top = max(grb)
    if top == 0:
        name = "off"
    else:
        ch = [n for n, v in (("red", r), ("green", g), ("blue", b)) if 4 * v >= top]
        name = ("dim " if top < 32 else "") + {"red blue": "magenta", "red green": "yellow",
                                                "green blue": "cyan"}.get(" ".join(ch), " ".join(ch))
    return "#%02x%02x%02x %s" % (r, g, b, name)


async def ws_setup(t, p):
    """Chip reset, then: tile 0 runs ws2812.s on uo5 (waiting for a frame);
    the crossbar passes ui7 (uo5 through the jumper) to uio0 and uio1 with
    XOR, owned by tile 1, and to uio2 without; tile 1 holds fault_at.s.
    Returns the three tile hosts."""
    host = kh.KeyerHost(t)
    await host.reset()
    n, ver = await host.mcid()
    if n != 3 or ver < 2:
        raise BenchError("MCID says %d tiles, front end version %d: load the three-core build (BENCH 8.0)"
                         % (n, ver))
    hs = [kh.KeyerHost(t, core=i) for i in range(3)]
    words, _ = ws_words(int(p["clk_hz"]))
    await hs[0].load_program(words)
    await hs[1].load_program(faults.fault_words(WS_SRC))
    own = [0x01] * kh.OWN_BYTES
    cfg = [0] * kh.PASS_BYTES
    for pin in (0, 1, 2):
        own[pin] = 0x02
        cfg[pin] = kh.pass_byte(WS_SRC, xor=pin != 2)
    await host.own(own)
    await host.passthru(cfg)
    await hs[0].run(1)
    return hs


async def ws_send(hs, p, flip, flip_arg=None):
    """One frame. Tile 2's capture is armed to start at the clean copy's
    first rise; with `flip`, tile 1 is restarted to invert uio0 and uio1
    for W cycles, D cycles after the line's first rise (fault_at.s); then
    tile 0 gets the frame. No chip reset between frames: a reset lets the
    stick's line go high (the FPGA's pull-up on uio1) until the crossbar
    drives it again. Returns (status byte, tile 2's entries)."""
    h0, h1, h2 = hs
    await h2.capture_disarm()
    await h2.capture_config(0, WS_CAPMASK, trigger_pattern=0b0100, trigger_mask=0b0100, base=0,
                            length=WS_CAP_LEN)
    await h2.capture_arm()
    if flip:
        d, w = flip_arg or p["flip_arg"]
        await h1.stop()
        await h1.set_pc(0, 0)
        await h1.push(0, faults.fault_inbox(0, WS_FLIPMASK, d, w))
        await h1.run(1)
    # the whole frame goes into the inbox while tile 0 is stopped at the
    # header's POP, as bench_rates.ws_once does: the bridge brings a byte
    # every 87 us (115,200 baud), the stick takes one every 10 us
    for _ in range(h0.poll_limit):
        if await h0.get_pc(0) == p["symbols"]["ws_frame"]:
            break
        await h0.t.idle(h0.poll_idle)
    else:
        raise BenchError("tile 0 does not come back to ws_frame (waiting for a frame)")
    await h0.stop()
    await h0.push(0, ws_frame_bytes(tuple(p["grb"]), p["leds"]))
    await h0.run(1)
    st = await h0.pop(0, 1, wait=True)
    await h2.capture_disarm()
    return st[0], await h2.capture_read()


def ws_trim(ent):
    """The entries without the idle ones that follow the frame (the board's
    capture is read later than the model's, so it has more of them)."""
    ent = [tuple(e) for e in ent]
    while len(ent) > 1 and ent[-1][0] == kh.IDLE_DELTA and ent[-1][1] == ent[-2][1]:
        ent.pop()
    return ent


def ws_decode(ent, clk_hz):
    """Tile 2's capture of one frame read by the WS2812B model of
    tools/protomodels_ws2812.py, once per copy: {bit of the nibble:
    Ws2812Chain}, and the per-cycle nibbles (cycle 0: the clean copy's first
    rise; the line was low before it, the trigger's condition)."""
    import protomodels_ws2812 as wsm
    tm = ws_timing(clk_hz)
    wave = kh.expand_capture(ws_trim(ent), 0, tail=tm["reset"] + 2)
    chains = {b: wsm.Ws2812Chain(pin=b, **tm) for b in (0, 1, 2)}
    kh._feed(list(chains.values()), wave, 0)
    return chains, wave


def ws_verdict(ent, p, flip):
    """Tile 2's capture of one frame, judged: the stick's copy equals the
    flipped copy in every cycle; each copy reads as whole pixels with no
    timing error; the clean copy is the frame sent; with `flip`, the
    flipped copy differs from the clean one in one span of the flip's
    width and in one bit, the planned one; without, in nothing. Also
    compared with the model's capture of the same frame, entry for entry.
    Returns (ok, lines, pixels the stick's copy read)."""
    clk = int(p["clk_hz"])
    if not ent:
        return False, ["tile 2's capture is empty"], []
    chains, wave = ws_decode(ent, clk)
    lines, ok = [], True
    same = all(((v >> 0) ^ (v >> 1)) & 1 == 0 for v in wave)
    if not same:
        ok = False
        lines.append("the stick's copy (uio1) is NOT the flipped copy (uio0)")
    for b, ch in chains.items():
        if ch.errors or len(ch.frames) != 1:
            ok = False
            lines.append("%s: %d frames, errors %s" % (WS_NAMES[b], len(ch.frames), ch.errors[:3]))
    want = [tuple(p["grb"])] * p["leds"]
    clean = chains[2].pixels[0] if chains[2].pixels else []
    stick = chains[1].pixels[0] if chains[1].pixels else []
    if clean != want:
        ok = False
        lines.append("the clean copy reads %s, not the frame sent" % [colour(x) for x in clean])
    diff = [i for i, v in enumerate(wave) if ((v >> 0) ^ (v >> 2)) & 1]
    spans = []
    for i in diff:
        if spans and spans[-1][1] == i:
            spans[-1][1] = i + 1
        else:
            spans.append([i, i + 1])
    bits = [i for i, (a, b) in enumerate(zip(chains[2].highs, chains[0].highs)) if a[2] != b[2]]
    if flip:
        good = (len(spans) == 1 and spans[0][1] - spans[0][0] == p["flip"][1] and bits == [p["bit"]]
                and len(chains[0].highs) == len(chains[2].highs))
        lines.insert(0, "the copies differ once, for %s cycles, in frame bit %s (planned: %d cycles, bit %d)"
                     % ("/".join(str(e - s) for s, e in spans) or "no", "/".join(map(str, bits)) or "none",
                        p["flip"][1], p["bit"]))
        st = chains[1]
        if good and not st.errors and p["bit"] < len(st.lows):
            hi, lo = st.highs[p["bit"]][1], st.lows[p["bit"]][1]
            lines.insert(1, "on the stick's copy that bit is high %d cycles (%.2f us), then low %d (%.2f us): "
                            "a 1, as the WS2812B model reads it, with no timing error"
                         % (hi, hi * 1e6 / clk, lo, lo * 1e6 / clk))
    else:
        good = not spans
        lines.insert(0, "the copies are equal" if good else "the copies differ in %d spans with no flip"
                     % len(spans))
    ok &= good
    m = [tuple(e) for e in p["capture_flip" if flip else "capture_clean"]] if "capture_clean" in p else None
    if m is not None:
        eq = ws_trim(ent) == m
        ok &= eq
        lines.append("%s the model's, entry for entry (%d entries)" % ("equal to" if eq else "NOT equal to", len(m)))
    return ok, lines, stick


def ws_led_line(stick, p):
    """The stick's colours, and which LED differs from the frame sent."""
    want = tuple(p["grb"])
    ch = [i for i, x in enumerate(stick) if x != want]
    s = "the stick's copy reads " + ", ".join("LED %d %s" % (i, colour(x)) for i, x in enumerate(stick))
    if not ch:
        return s + "; every LED as sent"
    return s + "; " + "; ".join("LED %d changes from %s to %s" % (i, colour(want), colour(stick[i])) for i in ch)


def ws_model_rig(clk_hz):
    """A KeyerN(3) wired as BENCH 8.5's LED version: the jumper copies uo5's
    pad to ui7 every cycle; the uio pads have the FPGA's pull-ups; the stick
    (protomodels_ws2812, the datasheet's windows) on uio1, listening from
    the first frame on. Returns (transport, stick, chip)."""
    import protomodels_ws2812 as wsm
    from keyersim_n import KeyerN, ModelTransport
    k = KeyerN(3)
    k.ext_uio = 0xFF
    stick = wsm.Ws2812Chain(pin=WS_STICK, **ws_timing(clk_hz))
    stick.listening = False

    def on_cycle(m):
        pad = m.pad()
        m.ext_ui = (m.ext_ui & ~(1 << (WS_SRC - 8))) | (((pad >> WS_DOUT) & 1) << (WS_SRC - 8))
        if stick.listening:
            stick.on_cycle(m)
    return ModelTransport(k, on_cycle=on_cycle), stick, k


def ws_plan(clk_hz, led=WS_LED):
    """The LED version on the golden model at `clk_hz`: tile 1's delay and
    width found the way tools/faults.py's run_one does (a flip, then the
    correction by where tile 2's capture shows it), then a clean frame and
    a flipped one, the prediction the board's frames are compared with."""
    _, syms = ws_words(clk_hz)
    bit = ws_bit_index(led)
    if not 0 <= led < WS_LEDS:
        raise BenchError("LED %d: the frame has LEDs 0 to %d" % (led, WS_LEDS - 1))
    width = syms["WS_T1H"] - syms["WS_T0H"]
    p = dict(id="ws2812-led", clk_hz=clk_hz, leds=WS_LEDS, grb=list(WS_GRB), led=led, bit=bit,
             symbols={k: syms[k] for k in ("WS_T0H", "WS_T1H", "WS_BIT", "WS_RESET", "DOUT", "ws_frame")})
    t, stick, k = ws_model_rig(clk_hz)
    hs = kh.run_sync(ws_setup(t, p))
    stick.listening = True
    # where the flip must fall: from the bit's rise on the clean copy, the
    # high of a 0 (T0H) to the high of a 1 (T1H); the line is low there
    st, ent = kh.run_sync(ws_send(hs, p, False))
    chains, _ = ws_decode(ent, clk_hz)
    rise = chains[2].highs[bit][0] - chains[2].highs[bit][1]
    want = (rise + syms["WS_T0H"], width)
    d, w = want
    for _ in range(4):
        st, ent = kh.run_sync(ws_send(hs, p, True, (d, w)))
        _, wave = ws_decode(ent, clk_hz)
        diff = [i for i, v in enumerate(wave) if ((v >> 0) ^ (v >> 2)) & 1]
        if not diff:
            raise BenchError("tile 1's flip does not show in tile 2's capture (delay %d)" % d)
        got = (diff[0], len(diff))
        if got == want:
            break
        d += want[0] - got[0]
        w += want[1] - got[1]
    else:
        raise BenchError("tile 1 did not land the flip at cycle %d of the frame for %d cycles (got %r)"
                         % (want[0], want[1], got))
    p.update(flip_arg=[d, w], flip=list(want), first_rise_to_flip_us=want[0] * 1e6 / clk_hz)
    n0, e0 = len(stick.pixels), len(stick.errors)       # the calibration's frames are not the prediction
    st_c, ent_c = kh.run_sync(ws_send(hs, p, False))
    kh.run_sync(t.idle(stick.reset + 10))
    st_f, ent_f = kh.run_sync(ws_send(hs, p, True))
    kh.run_sync(t.idle(stick.reset + 10))
    p.update(status=[st_c, st_f], capture_clean=[list(e) for e in ws_trim(ent_c)],
             capture_flip=[list(e) for e in ws_trim(ent_f)],
             stick_frames=[[list(x) for x in f] for f in stick.pixels[n0:]], stick_errors=list(stick.errors[e0:]))
    return p


def ws_run(t, p, frames, every, log=print):
    """The board run: setup, then `frames` frames, clean and flipped in
    turn (clean first), one every `every` seconds; each judged from tile 2's
    capture. Returns (ok, [per-frame result])."""
    hs = kh.run_sync(ws_setup(t, p))
    ok, out = True, []
    for i in range(frames):
        t0 = time.time()
        flip = i % 2 == 1
        st, ent = kh.run_sync(ws_send(hs, p, flip))
        fok, lines, stick = ws_verdict(ent, p, flip)
        fok &= st == 0
        ok &= fok
        kind = "flipped" if flip else "clean"
        log("ws2812: frame %d of %d, %s: tile 2's capture: %s" % (i + 1, frames, kind, "; ".join(lines)),
            flush=True)
        log("ws2812:   %s%s" % (ws_led_line(stick, p), "" if st == 0 else "; status %02X, not 00" % st),
            flush=True)
        out.append(dict(frame=i + 1, flip=flip, ok=fok, status=st, capture=lines,
                        stick=[list(x) for x in stick], entries=len(ent)))
        if i + 1 < frames:
            time.sleep(max(0.0, every - (time.time() - t0)))
    return ok, out


def ws_main(a):
    clk = int(a.clock)
    mpath = os.path.join(OUT, "ws_flip_model.json")
    try:
        p = ws_plan(clk, a.led)
        save(mpath, p)
        sym = p["symbols"]
        print("ws2812: model at %.0f MHz: %d LEDs, each %s; tile 1 turns frame bit %d (LED %d's red, its top "
              "bit) from 0 into 1: the line inverted for %d cycles (%.2f us, T0H %d to T1H %d), %.1f us after "
              "the first rise" % (clk / 1e6, p["leds"], colour(tuple(p["grb"])), p["bit"], p["led"], p["flip"][1],
                                  p["flip"][1] * 1e6 / clk, sym["WS_T0H"], sym["WS_T1H"], p["first_rise_to_flip_us"]))
        for name, f in zip(("clean", "flipped"), p["stick_frames"]):
            print("ws2812: model, %s frame: %s" % (name, ws_led_line([tuple(x) for x in f], p)))
        print("ws2812: model, the stick's timing errors: %s" % (p["stick_errors"] or "none"))
        ok = not p["stick_errors"] and len(p["stick_frames"]) == 2
        for name, key, flip in (("clean", "capture_clean", False), ("flipped", "capture_flip", True)):
            bare = {k: v for k, v in p.items() if not k.startswith("capture_")}     # not against itself
            cok, lines, _ = ws_verdict(p[key], bare, flip)
            ok &= cok
            print("ws2812: model, %s frame: tile 2's capture: %s" % (name, "; ".join(lines)))
        print("saved %s" % os.path.relpath(mpath, ROOT))
        if a.model:
            return 0 if ok else 1
        t = kh.open_serial(a.serial, clk)
        try:
            bok, res = ws_run(t, p, a.live or 2, a.every)
        finally:
            t.close()
        ok &= bok
        path = save(os.path.join(OUT, "ws_flip.json"),
                    dict(id=p["id"], build=a.build, clk_hz=clk, date=time.strftime("%Y-%m-%d %H:%M"),
                         led=p["led"], bit=p["bit"], ok=bok, frames=res))
        print("ws2812: board: %s" % ("every frame as the model's" if bok else "NOT as the model's"))
        print("saved %s" % os.path.relpath(path, ROOT))
    except (BenchError, kh.KeyerError, OSError) as e:
        print("ws2812: %s" % e)
        return 2
    return 0 if ok else 1


# ---------------------------------------------------------------- the MIDI version (F-018 2)

MIDI_PIN = 21            # uo5: fw/song.s's MIDI pin for this run (-D MIDI=21; the file has uo3)
MIDI_SRC = 15            # ui7: the jumper of W2 and W4 brings uo5 here
MIDI_NOTE = 0            # the Note-On tile 1 changes: 0 is the melody's first
MIDI_BIT = 0             # the bit of its key byte tile 1 inverts: the key number moves by one
MIDI_LEAD_S = 0.05       # the plan's lead-in; song.py's 0.5 s is past fault_at.s's reach
MIDI_FLIPMASK = 0b0001   # tile 1 inverts uio0 (AD3 DIO 5)
MIDI_CAPMASK = 0b0101    # tile 2 records uio0 (flipped) and uio2 (clean)
MIDI_CAP_LEN = 64        # entries: the message, then idle entries; the model runs until it is full
MIDI_CAP_BEFORE = 4      # tile 2 starts recording this many bit times before the message's first start bit
MIDI_RATE = 250_000      # the AD3's Record rate for the whole melody (BENCH 8.7's)
MIDI_REACH = 255 * 60000 + 64    # cycles: fault_at.s's longest delay through faults.fault_inbox (K is one byte)
XBAR = 2                 # cycles from an input pad to a passed-through output (SEMANTICS 18.1, 18.2)
STICK, BUZ = 18, 20      # uo2, uo4 (fw/song.s)
MIDI_REC = (1 << MIDI_PIN) | (1 << BUZ) | (1 << STICK) | (1 << faults.FLIP[0]) | (1 << faults.CLEAN[0])
MIDI_DIO = {6: MIDI_PIN, 3: faults.CLEAN[0], 5: faults.FLIP[0], 1: BUZ}   # AD3 DIO -> pad (BENCH 8.1)
DELAY_PAIR_NS = 200      # an output edge answers an input edge if it follows within this
MIDI_PLAN = ("captures", "song", "flip_plan.json")
MIDI_WINDOW_S = 0.02     # sigrok reads from the line's first edge to this long after the changed message


def midi_words(clk_hz):
    words, syms, _ = pj.assemble(os.path.join(ROOT, "fw", "song.s"), clk_hz, {"MIDI": MIDI_PIN})
    used = max(i for i, w in enumerate(words) if w) + 1
    return words[:used], syms


class MidiFeed(song.SongFeed):
    """song.SongFeed with fw/song.s assembled for MIDI on uo5."""

    async def load(self):
        words, syms = midi_words(self.plan["clock_hz"])
        await self.host.stop()
        await self.host.load_program(words)
        await self.host.set_pc(1, syms["t1_init"])


def midi_first_edge(clk_hz):
    """The cycle, in song.py's plan's count (song.s's two threads started
    in cycle 0, as tools/test_song.py runs them on keyersim.Machine), in
    which the MIDI pin first rises: song.s's first instruction."""
    import keyersim
    words, syms = midi_words(clk_hz)
    m = keyersim.Machine()
    m.load(words + [0] * (256 - len(words)))
    m.host_set_pc(1, syms["t1_init"])
    seen = []

    def oc(mm):
        if not seen and (mm.pad() >> MIDI_PIN) & 1:
            seen.append(mm.cycle)
    m.host_run(0, True)
    m.host_run(1, True)
    m.run(64, oc)
    if not seen:
        raise BenchError("song.s does not raise its MIDI pin in its first 64 cycles")
    return seen[0]


def midi_song_plan(path, clk_hz, lead_s=None):
    """song.py's plan of the file, from its first message (the leading
    silence left out) after a lead-in of lead_s (MIDI_LEAD_S), longer if
    the setup messages need it (song.setup_in_lead: 20 ms, then 4 ms each)."""
    song.set_clock(clk_hz)
    with open(path, "rb") as f:
        s = song.read_messages(f.read())
    msgs = s["messages"]
    if not msgs:
        raise BenchError("%s: no channel messages" % path)
    t0 = msgs[0][0]
    msgs = [(t - t0, k, b) for t, k, b in msgs]
    k0 = msgs[0][1]
    n_setup = sum(1 for x in msgs if x[1] == k0 and x[2][0] >> 4 not in (0x8, 0x9))
    lead = MIDI_LEAD_S if lead_s is None else lead_s
    if n_setup:
        lead = max(lead, 0.02 + song.SETUP_STEP_S * (n_setup + 1))
    msgs, moved = song.setup_in_lead(msgs, lead)
    pitched = [x for x in msgs if (x[2][0] & 15) != song.DRUM_CH]
    plan = song.plan_safe(msgs, song.top_line(song.notes_of(pitched)), lead)
    plan.update(division=s["division"], tempos=s["tempos"], setup_in_lead=moved, skipped_s=t0)
    if plan["late"]:
        raise BenchError("the plan has late events: %s" % plan["late"][:3])
    return plan


def midi_choose(plan, note=MIDI_NOTE, bit=MIDI_BIT):
    """The message and the bit cell tile 1 inverts: bit `bit` of the key of
    the `note`-th Note-On (velocity above 0, not the drum channel). Its cell
    in the plan's cycles (song.py: from the CTRL write that starts the
    song), as fw/song.s sends it: the message's bytes back to back from its
    start bit, each a start bit, 8 data bits LSB first and a stop bit."""
    if not 0 <= bit <= 6:
        raise BenchError("bit %d: a data byte's bits are 0 to 6 (bit 7 set makes it a status byte, "
                         "another message)" % bit)
    div = plan["clock_hz"] // 31250
    ons = [i for i, m in enumerate(plan["midi"]) if m["bytes"][0] >> 4 == 0x9 and m["bytes"][2]
           and (m["bytes"][0] & 15) != song.DRUM_CH]
    if not 0 <= note < len(ons):
        raise BenchError("Note-On %d: the melody has %d (0 to %d)" % (note, len(ons), len(ons) - 1))
    i = ons[note]
    m = plan["midi"][i]
    k = len(m["wire"]) - 2                      # the key's byte on the wire (no status byte: running status)
    cell = m["cycle"] + (10 * k + 1 + bit) * div
    if cell + div > MIDI_REACH - 4096:
        raise BenchError("Note-On %d starts %.3f s after the song: tile 1 (fault_at.s) reaches %.3f s from the "
                         "line's first edge; choose an earlier one (--note)"
                         % (note, m["cycle"] / plan["clock_hz"], MIDI_REACH / plan["clock_hz"]))
    key = m["bytes"][1]
    changed = [m["bytes"][0], key ^ (1 << bit), m["bytes"][2]]
    return dict(note=note, msg=i, bit=bit, key=key, new_key=changed[1], bytes=list(m["bytes"]), changed=changed,
                wire=list(m["wire"]), wire_index=k, start=m["cycle"], cell=cell, cell_len=div,
                msg_len=10 * len(m["wire"]) * div)


def midi_flipped_plan(plan, p):
    out = dict(plan, midi=[dict(m) for m in plan["midi"]])
    out["midi"][p["msg"]]["bytes"] = list(p["changed"])
    return out


async def midi_setup(t, plan, flip=None, cap=None, log=print, clock=None):
    """Chip reset, then: tiles 1 and 2 hold fault_at.s, waiting for ui7's
    first change (flip = (D, W): tile 1 inverts uio0 for W cycles, D after
    it; cap = D: tile 2 arms its capture D after it; None leaves the tile
    stopped); the crossbar passes ui7 to uio0 with XOR (owned by tile 1)
    and to uio2 without; tile 0 holds song.s, both inboxes filled,
    stopped. Returns (the host, CORESEL on tile 0; the three tile hosts;
    the MidiFeed)."""
    host = kh.KeyerHost(t, poll_limit=200000)
    await host.reset()
    n, ver = await host.mcid()
    if n != 3:
        raise BenchError("MCID says %d tiles (front end version %d): load the three-core build (BENCH 8.0)"
                         % (n, ver))
    hs = [kh.KeyerHost(t, core=i) for i in range(3)]
    fa = faults.fault_words(MIDI_SRC)
    for i in (1, 2):
        await hs[i].load_program(fa)
    own = [0x01] * kh.OWN_BYTES
    cfg = [0] * kh.PASS_BYTES
    own[faults.FLIP[0]] = own[faults.CLEAN[0]] = 0x02
    cfg[faults.FLIP[0]] = kh.pass_byte(MIDI_SRC, xor=True)
    cfg[faults.CLEAN[0]] = kh.pass_byte(MIDI_SRC)
    await host.own(own)
    await host.passthru(cfg)
    if cap is not None:
        await hs[2].capture_config(0, MIDI_CAPMASK, base=faults.CAP_BASE, length=MIDI_CAP_LEN)
        await hs[2].push(0, faults.fault_inbox(1, 0, cap, 16))
        await hs[2].run(1)
    if flip is not None:
        await hs[1].push(0, faults.fault_inbox(0, MIDI_FLIPMASK, flip[0], flip[1]))
        await hs[1].run(1)
    await host.coresel(1)
    feed = MidiFeed(host, plan, log, clock or time.time)
    await feed.load()
    await feed.prefill()
    return host, hs, feed


async def midi_play(host, feed, stop=None):
    """Both threads of tile 0 in one CTRL write, then song.play's loop until
    the song ends (or stop() says so); tile 0 stopped after. Returns the
    flags."""
    await host.run(3)
    feed.started()
    while not feed.finished():
        await feed.step()
        if (stop is not None and stop()) or feed.gave_up():
            break
    await host.stop()
    return feed.flags


class MidiRig:
    """KeyerN(3) wired as BENCH 8.1 leaves it: the jumper copies uo5's pad
    to ui7 every cycle, the uio pads have the FPGA's pull-ups. Records the
    pads of MIDI_REC on every change, from its own cycle count, and the
    cycle tile 2's capture triggered."""

    def __init__(self, clk_hz):
        from keyersim_n import KeyerN, ModelTransport
        self.clk = clk_hz
        self.k = KeyerN(3)
        self.k.ext_uio = 0xFF
        self.c, self.rec, self.trig = 0, [], None
        self.t = ModelTransport(self.k, on_cycle=self._cycle)

    def _cycle(self, m):
        pad = m.pad()
        b = (pad >> MIDI_PIN) & 1
        if (m.ext_ui >> 7) & 1 != b:
            m.ext_ui = (m.ext_ui & 0x7F) | (b << 7)
        p = pad & MIDI_REC
        if not self.rec or self.rec[-1][1] != p:
            self.rec.append((self.c, p))
        if self.trig is None and m.tiles[2].cr.cap_trig:
            self.trig = self.c - 1
        self.c += 1

    def time(self):
        return self.c / self.clk

    def edges(self, pin, c0=0):
        """[(cycle, level)] of one pad from cycle c0: its level then, then each change."""
        out = []
        for c, p in self.rec:
            v = (p >> pin) & 1
            if c < c0:
                out = [(c0, v)]
            elif not out or out[-1][1] != v:
                out.append((c, v))
        return out

    def first_rise(self, pin, c0):
        return next((c for c, v in self.edges(pin, c0)[1:] if v), None)


def spans_of(diff):
    """[(start, end)] of the runs of consecutive integers in `diff`."""
    out = []
    for i in diff:
        if out and out[-1][1] == i:
            out[-1][1] = i + 1
        else:
            out.append([i, i + 1])
    return [tuple(s) for s in out]


def edge_spans(a, b, t_end):
    """[(start, end)] where two edge lists [(t, v)] differ, up to t_end."""
    ts = sorted({t for t, _ in a} | {t for t, _ in b})
    out, cur = [], None
    ia = ib = 0
    va, vb = a[0][1], b[0][1]
    for t in ts:
        while ia < len(a) and a[ia][0] <= t:
            va = a[ia][1]
            ia += 1
        while ib < len(b) and b[ib][0] <= t:
            vb = b[ib][1]
            ib += 1
        if va != vb and cur is None:
            cur = t
        elif va == vb and cur is not None:
            out.append((cur, t))
            cur = None
    if cur is not None:
        out.append((cur, t_end))
    return out


def midi_judge():
    """The midi judge's module (its sigrok reading and its texts)."""
    return bc.load_judge("midi")


def midi_sigrok(copies, clk_hz, t_end):
    """sigrok (uart at 31,250 baud, then midi) on each copy: {name: (midi
    texts, warning annotations)}. copies: {name: [(cycle, level)]} from
    cycle 0 of a window of t_end cycles."""
    import tempfile
    mod = midi_judge()
    out = {}
    with tempfile.TemporaryDirectory() as d:
        for name, e in copies.items():
            path = pj.write_vcd(os.path.join(d, name + ".vcd"), clk_hz, {"midi": e}, t_end)
            _, texts, bad = mod.decoded(path)
            out[name] = (texts, [(a.pd, a.row, a.text) for a in bad])
    return out


def midi_text_verdict(dec, plan, p):
    """sigrok's texts of both copies against the plan: the clean copy reads
    the planned messages (those in the window), the flipped copy the same
    but the chosen one, which reads with the changed key. (ok, lines)."""
    mod = midi_judge()
    want = [mod.text_of(m["bytes"]) for m in plan["midi"]]
    clean, bc_ = dec["clean"]
    flip, bf_ = dec["flip"]
    n = len(clean)
    diff = [i for i, (a, b) in enumerate(zip(clean, flip)) if a != b]
    ok = (clean == want[:n] and len(flip) == n and n > p["msg"] and diff == [p["msg"]]
          and flip[p["msg"]] == mod.text_of(p["changed"]) and not bc_ and not bf_)
    lines = ["sigrok (uart, midi) reads %d messages on each copy%s; they differ in %s"
             % (n, "" if clean == want[:n] else " (the clean copy NOT as the plan)",
                "message %d and no other" % diff[0] if len(diff) == 1 else "%d messages" % len(diff))]
    if diff:
        i = diff[0]
        lines.append("clean copy:   %s" % clean[i])
        lines.append("flipped copy: %s" % (flip[i] if i < len(flip) else None))
    if bc_ or bf_:
        lines.append("warnings: %s" % (bc_ + bf_)[:4])
    return ok, lines


def midi_capture_verdict(ent, p, flip=True):
    """Tile 2's capture of the message: with `flip`, the copies differ in
    one span of one bit time, where the model's capture has it; without,
    in nothing. Compared with the model's capture (p["capture"], when
    there), entry for entry: the engine stops when its buffer is full, on
    the model and on the board alike. (ok, line)."""
    if not ent:
        return False, "tile 2's capture is empty"
    per = kh.expand_capture(ent, 0)
    sp = spans_of([i for i, v in enumerate(per) if (v ^ (v >> 2)) & 1])
    div = p["cell_len"]
    if flip:
        good = len(sp) == 1 and sp[0][1] - sp[0][0] == div and (
            p.get("cap_span") is None or list(sp[0]) == list(p["cap_span"]))
        line = ("the copies differ once, for %s cycles (%.1f us), %s cycles into the capture (planned: %d cycles, "
                "one bit time, at %s)" % ("/".join(str(e - s) for s, e in sp) or "no",
                                          (sp[0][1] - sp[0][0]) * 1e6 / p["clk_hz"] if sp else 0.0,
                                          "/".join(str(s) for s, _ in sp) or "-", div,
                                          p["cap_span"][0] if p.get("cap_span") else "?"))
    else:
        good = not sp
        line = "the copies are equal" if good else "the copies differ in %d spans with no flip" % len(sp)
    if "capture" in p:
        eq = [tuple(e) for e in ent] == [tuple(e) for e in p["capture"]]
        good &= eq
        line += "; %s the model's, entry for entry (%d entries)" % ("equal to" if eq else "NOT equal to",
                                                                     len(p["capture"]))
    return good, line


def midi_model(path, clk_hz, note=MIDI_NOTE, bit=MIDI_BIT, lead_s=None, full=False, flip_shift=0, flip=True):
    """The MIDI version on the golden model at clk_hz. Run A measures
    fault_at.s's overheads (a flip and an arming soon after the line's
    first edge), as tools/faults.py's run_one does; run B places the flip on
    the key's bit cell and tile 2's capture before the message, and runs
    until that capture is full and the message is over (full: the whole
    melody). flip_shift moves tile 1's delay by that many cycles (a test of
    the refusal); flip=False leaves tile 1 stopped. Returns (the
    prediction, a JSON-able dict; run B's MidiRig)."""
    plan = midi_song_plan(path, clk_hz, lead_s)
    ch = midi_choose(plan, note, bit)
    div = ch["cell_len"]
    with open(path, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    p = dict(id="midi-note", clk_hz=clk_hz, song=os.path.basename(path), song_sha256=sha,
             lead_s=plan["lead"] / clk_hz, messages=len(plan["midi"]), **ch)
    p["_plan"] = plan
    # run A: the overheads
    d0, w0, dc0 = 200, 64, 120
    r = MidiRig(clk_hz)
    host, hs, feed = kh.run_sync(midi_setup(r.t, plan, flip=(d0, w0), cap=dc0, clock=r.time))
    c_run = r.c
    kh.run_sync(host.run(3))
    kh.run_sync(r.t.idle(4000))
    e0 = r.first_rise(MIDI_PIN, c_run)
    sp = edge_spans(r.edges(faults.FLIP[0], c_run), r.edges(faults.CLEAN[0], c_run), r.c)
    if e0 is None or len(sp) != 1 or r.trig is None:
        raise BenchError("run A on the model: first edge %s, flips %s, trigger %s" % (e0, sp, r.trig))
    o_b, o_w, o_c = sp[0][0] - e0 - d0, (sp[0][1] - sp[0][0]) - w0, r.trig - e0 - dc0
    first = midi_first_edge(clk_hz)                       # the line's first edge in plan cycles
    to_model = e0 - first                                 # model cycle of the plan's cycle 0
    rel = to_model - c_run
    want = ch["cell"] - first + XBAR                      # the flip on the uio pads, from the first edge
    d, w = want - o_b + flip_shift, div - o_w
    dc = ch["start"] - first + XBAR - MIDI_CAP_BEFORE * div - o_c
    if max(d, dc) > MIDI_REACH:
        raise BenchError("the flip falls %d cycles after the line's first edge, past fault_at.s's %d" % (d, MIDI_REACH))
    p.update(flip_arg=[d, w], cap_arg=dc, overheads=[o_b, o_w, o_c], first_edge_plan=first,
             flip=[want, div], first_edge_to_flip_us=want * 1e6 / clk_hz,
             msg_start_us=(ch["start"] - first) * 1e6 / clk_hz)
    # run B: the prediction
    r = MidiRig(clk_hz)
    host, hs, feed = kh.run_sync(midi_setup(r.t, plan, flip=(d, w) if flip else None, cap=dc, clock=r.time,
                                            log=lambda *a, **k: None))
    c_run = r.c_run = r.c
    msg_end = c_run + rel + ch["start"] + ch["msg_len"] + XBAR + div
    stop = None if full else (lambda: r.k.tiles[2].cr.cap_done and r.c >= msg_end)
    flags = kh.run_sync(midi_play(host, feed, stop))
    for _ in range(200):
        if r.k.tiles[2].cr.cap_done:
            break
        kh.run_sync(r.t.idle(4096))
    ent = kh.run_sync(read_capture(hs))
    e0 = r.first_rise(MIDI_PIN, c_run)
    to_model = e0 - first
    if to_model - c_run != rel:
        raise BenchError("run B: tile 0 started %d cycles after the setup, run A's %d" % (to_model - c_run, rel))
    falls = [c for c, v in r.edges(MIDI_PIN, c_run)[1:] if not v]
    if not falls or falls[0] - to_model != plan["midi"][0]["cycle"]:
        raise BenchError("the model's first start bit is at plan cycle %s, the plan's at %d"
                         % (falls[0] - to_model if falls else None, plan["midi"][0]["cycle"]))
    sp = edge_spans(r.edges(faults.FLIP[0], c_run), r.edges(faults.CLEAN[0], c_run), r.c)
    p["model_spans"] = [[s - e0, e - s] for s, e in sp]
    # every edge of uo5 on uio2 (and on uio0 outside the flip): the pass-through's delay
    e_in = r.edges(MIDI_PIN, c_run)[1:]
    delays = []
    for pin in (faults.CLEAN[0], faults.FLIP[0]):
        out = [c for c, _ in r.edges(pin, c_run)[1:]]
        for c, _ in e_in:
            j = next((x for x in out if x >= c), None)
            if j is not None and not any(s <= j < e for s, e in sp) and j - c <= 8:
                delays.append(j - c)
    p["pass_delay_cycles"] = sorted(set(delays))
    p["pass_edges"] = len(delays)
    per = kh.expand_capture(ent, 0)
    cs = spans_of([i for i, v in enumerate(per) if (v ^ (v >> 2)) & 1])
    p.update(capture=[list(e) for e in ent], cap_span=list(cs[0]) if len(cs) == 1 else None,
             flags=flags, model_end_us=(r.c - e0) * 1e6 / clk_hz, full=full)
    if flip and (len(sp) != 1 or sp[0] != (e0 + want, e0 + want + div)):
        p["exact"] = False
    else:
        p["exact"] = True
    if pj.sigrok_ready():
        w1 = r.c if full else min(r.c, e0 + ch["start"] - first + ch["msg_len"] + int(MIDI_WINDOW_S * clk_hz))
        cut = lambda e: [(c - e0 + 10, v) for c, v in e if c < w1]     # noqa: E731
        dec = midi_sigrok({"clean": cut(r.edges(faults.CLEAN[0], e0 - 10)),
                           "flip": cut(r.edges(faults.FLIP[0], e0 - 10))}, clk_hz, w1 - e0 + 10)
        p["sigrok"] = {k: list(v[0]) for k, v in dec.items()}
        p["sigrok_warnings"] = [x for v in dec.values() for x in v[1]]
        mod = midi_judge()
        p["texts"] = [mod.text_of(p["bytes"]), mod.text_of(p["changed"])]
    return p, r


def midi_model_lines(p):
    clk = p["clk_hz"]
    div = p["cell_len"]
    lines = ["model at %.0f MHz: %s, %d messages, from its first message after a %.3f s lead-in; Note-On %d is "
             "message %d, bytes %s, its first start bit %.1f us after the line's first edge"
             % (clk / 1e6, p["song"], p["messages"], p["lead_s"], p["note"], p["msg"],
                " ".join("%02X" % b for b in p["bytes"]), p["msg_start_us"]),
             "tile 1 inverts its key's bit %d (key %d becomes %d; wire byte %d of the message, bit time %d of its "
             "10): uio0 inverted for %d cycles (%.1f us, one bit time), %.1f us after the line's first edge"
             % (p["bit"], p["key"], p["new_key"], p["wire_index"], 2 + p["bit"], div, div * 1e6 / clk,
                p["first_edge_to_flip_us"])]
    lines.append("model: the copies differ %s" % (
        "once, for %d cycles, exactly that bit's cell" % div if p["exact"] else
        "NOT exactly in that cell: %s" % p["model_spans"]))
    ok, line = midi_capture_verdict(p["capture"], {k: v for k, v in p.items() if k != "capture"}, True)
    lines.append("model: tile 2's capture (%d entries): %s" % (len(p["capture"]), line))
    lines.append("model: every edge of uo5 reaches uio2 and uio0 %s cycles later (%s ns at %.0f MHz), %d edges"
                 % ("/".join(map(str, p["pass_delay_cycles"])),
                    "/".join("%.0f" % (c * 1e9 / clk) for c in p["pass_delay_cycles"]), clk / 1e6, p["pass_edges"]))
    good = p["exact"] and ok and p["pass_delay_cycles"] == [XBAR]
    if "sigrok" in p:
        mod_ok, tl = midi_text_verdict({"clean": (p["sigrok"]["clean"], p["sigrok_warnings"]),
                                        "flip": (p["sigrok"]["flip"], [])}, p["_plan"], p)
        good &= mod_ok
        lines += ["model, %s" % x for x in tl]
    else:
        lines.append("model: sigrok or its pinned decoders missing: the texts are not predicted here")
    return good, lines


def midi_key(path, clk, note, bit):
    """What a saved prediction must match to be reused: the file, the clock,
    the note and bit, the lead-in and the programs and tools that made it."""
    h = hashlib.sha256()
    for f in (path, os.path.join(ROOT, "fw", "song.s"), faults.FAULT_FW, os.path.abspath(__file__),
              os.path.join(HERE, "song.py")):
        with open(f, "rb") as fh:
            h.update(hashlib.sha256(fh.read()).digest())
    h.update(json.dumps([clk, note, bit, MIDI_LEAD_S]).encode())
    return h.hexdigest()


def midi_prediction(a, clk, log=print):
    """The model's prediction for a.midi (saved, or made now and saved), and
    the song plan; the plan is also written for `song.py check`."""
    mpath = os.path.join(OUT, "midi_flip_model.json")
    key = midi_key(a.midi, clk, a.note, a.bit)
    p = None
    if not a.model and os.path.exists(mpath):
        with open(mpath) as f:
            old = json.load(f)
        if old.get("cache_key") == key:
            p = old
            log("midi: the model's prediction from %s (made %s)" % (os.path.relpath(mpath, ROOT), p.get("date")))
    if p is None:
        log("midi: the golden model first (a minute or two)", flush=True)
        p, _ = midi_model(a.midi, clk, a.note, a.bit)
        p.update(cache_key=key, date=time.strftime("%Y-%m-%d %H:%M"))
        save(mpath, p)
    plan = p["_plan"]
    path = os.path.join(ROOT, *MIDI_PLAN)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(plan, f)
    return p, plan, mpath


def midi_board(t, p, plan, a, name="flip_song"):
    """The board run: the setup, the AD3's Record-mode recording, the whole
    melody, then tile 2's capture. Returns (the recording, the capture,
    the song's flags)."""
    host, hs, feed = kh.run_sync(midi_setup(t, plan, flip=p["flip_arg"], cap=p["cap_arg"]))
    env = dict(os.environ, KEYER_WF_WORKSPACE=os.environ.get("KEYER_WF_WORKSPACE", bc.WORKSPACE))
    secs = a.seconds or int(math.ceil(a.lead + plan["end"] / plan["clock_hz"] + 5))
    cap = subprocess.Popen(["bash", os.path.join(HERE, "wf_capture.sh"), name, str(secs),
                            str(int(a.rate or MIDI_RATE))], cwd=ROOT, env=env)
    time.sleep(a.lead)
    flags = kh.run_sync(midi_play(host, feed))
    if cap.wait() != 0:
        raise BenchError("the capture failed (captures/wf/%s.status)" % name)
    ent = kh.run_sync(read_capture(hs))
    return os.path.join(ROOT, "captures", "wf", name + ".csv"), ent, flags


def csv_sample_ns(path):
    """The sample period of a WaveForms CSV, from its first two data rows."""
    rows = []
    with open(path) as f:
        for line in f:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            try:
                rows.append(float(s.split(",")[0]))
            except ValueError:
                continue
            if len(rows) == 2:
                return (rows[1] - rows[0]) * 1e9
    raise BenchError("%s: fewer than two samples" % path)


def midi_judge_recording(path, p, plan):
    """The AD3's recording of the board run: the copies (DIO 3 clean, DIO 5
    flipped) differ once, for one bit time, where the model put it (from
    DIO 6's first rise, uo5 itself); sigrok reads both copies from that
    edge to MIDI_WINDOW_S past the message, and they differ in the chosen
    message and no other; song.py's decoder reads the whole melody on DIO 3 as the
    plan and on DIO 5 as the plan with that key changed. (ok, lines, dict)."""
    t_end, sigs = ad3_capture.read_capture(path)
    clk = p["clk_hz"]
    sample = csv_sample_ns(path)
    e6, e3, e5 = (ad3_capture.signal(sigs, str(d)) for d in (6, 3, 5))
    first = next((t for t, v in e6[1:] if v), None)
    lines, ok = [], True
    if first is None:
        return False, ["AD3: uo5 (DIO 6) never rises"], {}
    sp = edge_spans(e3, e5, t_end)
    want_at, want_w = p["first_edge_to_flip_us"] * 1e3, p["cell_len"] * 1e9 / clk
    tol = 2 * sample + 2e9 / clk
    if len(sp) == 1:
        s, e = sp[0]
        good = abs((e - s) - want_w) <= tol and abs((s - first) - want_at) <= tol + 2e-4 * want_at
        ok &= good
        lines.append("AD3: the copies differ once, for %.1f us, %.1f us after uo5's first edge (model: %.1f us at "
                     "%.1f us)%s" % ((e - s) / 1e3, (s - first) / 1e3, want_w / 1e3, want_at / 1e3,
                                     "" if good else ": NOT where the model puts it"))
    else:
        ok = False
        lines.append("AD3: the copies differ in %d spans, not one: %s" % (
            len(sp), [(round((s - first) / 1e3, 1), round((e - s) / 1e3, 1)) for s, e in sp[:4]]))
    res = {"spans_us": [[round((s - first) / 1e3, 2), round((e - s) / 1e3, 2)] for s, e in sp],
           "sample_ns": sample}
    # the whole melody, song.py's decoder
    rc = song.check_capture(sigs, t_end, plan, "3", "1", sample_ns=sample)
    rf = song.check_capture(sigs, t_end, plan, "5", "1", sample_ns=sample)
    rf2 = song.check_capture(sigs, t_end, midi_flipped_plan(plan, p), "5", "1", sample_ns=sample)
    mm = rf["mismatch"] or {}
    whole = (rc["ok"] and rf2["ok"] and mm.get("index") == p["msg"] and mm.get("got") == p["changed"])
    ok &= whole
    lines.append("the whole melody (song.py's decoder): DIO 3 %s (%d of %d messages); DIO 5 %s: message %s, %s "
                 "in place of %s, and every other message as the plan%s"
                 % ("as the plan" if rc["ok"] else "NOT as the plan", rc["messages"], rc["planned"],
                    "differs once" if whole else "NOT as predicted", mm.get("index"),
                    " ".join("%02X" % b for b in mm.get("got") or []),
                    " ".join("%02X" % b for b in mm.get("want") or []), "" if rf2["ok"] else " (NOT: see the check)"))
    res.update(clean_ok=rc["ok"], flipped_mismatch=mm, flipped_as_changed_plan=rf2["ok"])
    # sigrok, a window from the first edge
    if pj.sigrok_ready():
        w0 = first - 10 * sample
        w1 = min(t_end, first + (p["msg_start_us"] * 1e3 + p["msg_len"] * 1e9 / clk + MIDI_WINDOW_S * 1e9))
        cyc = lambda e: [(max(0, int(round((t - w0) * clk / 1e9))), v)       # noqa: E731
                         for t, v in [(w0, ad3_capture.level_at(e, w0))] + [x for x in e if w0 < x[0] < w1]]
        dec = midi_sigrok({"clean": cyc(e3), "flip": cyc(e5)}, clk, int((w1 - w0) * clk / 1e9))
        tok, tl = midi_text_verdict(dec, plan, p)
        ok &= tok
        lines += tl
        res["sigrok"] = {k: list(v[0]) for k, v in dec.items()}
    else:
        ok = False
        lines.append("sigrok or its pinned decoders missing: the recording is not read")
    return ok, lines, res


def midi_delay_once(t, plan, a, name):
    """One buffer of the AD3 (the workspace of BENCH 8.6 step 2: 100 MS/s,
    32 Ki samples, trigger on DIO 6 falling, 5 us before it): no flip, tile
    0 starts the song once the capture is armed, the buffer fills from the
    first start bit. Returns the recording's path."""
    host, hs, feed = kh.run_sync(midi_setup(t, plan))
    env = dict(os.environ, KEYER_WF_WORKSPACE=os.environ.get("KEYER_WF_WORKSPACE", bc.FAST_WORKSPACE))
    status = os.path.join(ROOT, "captures", "wf", name + ".status")
    if os.path.exists(status):
        os.remove(status)
    cap = subprocess.Popen(["bash", os.path.join(HERE, "wf_capture_buf.sh"), name, str(int(a.seconds or 20))],
                           cwd=ROOT, env=env)
    for _ in range(900):
        if os.path.exists(status) and "armed" in open(status).read():
            break
        if cap.poll() is not None:
            break
        time.sleep(0.1)
    time.sleep(0.5)
    kh.run_sync(host.run(3))
    rc = cap.wait()
    kh.run_sync(host.stop())
    if rc != 0:
        raise BenchError("the capture failed (captures/wf/%s.status)" % name)
    return os.path.join(ROOT, "captures", "wf", name + ".csv")


def midi_delays(path):
    """Every edge of uo5 (DIO 6) paired with the next edge of DIO 3 (uio2)
    and of DIO 5 (uio0) in the same direction within DELAY_PAIR_NS:
    ({dio: [(level, ns)]}, the sample period in ns)."""
    t_end, sigs = ad3_capture.read_capture(path)
    e6 = ad3_capture.signal(sigs, "6")
    out = {"uo5": len(e6) - 1}          # QA F15: how many edges this recording has to pair
    for dio in (3, 5):
        eo = ad3_capture.signal(sigs, str(dio))[1:]
        pairs = []
        for t, v in e6[1:]:
            nxt = next(((u, w) for u, w in eo if u >= t), None)
            if nxt is not None and nxt[1] == v and nxt[0] - t <= DELAY_PAIR_NS:
                pairs.append((v, nxt[0] - t))
        out[dio] = pairs
    return out, csv_sample_ns(path)


DELAY_MIN_EDGES = 3      # uo5's edges in one buffer (the film's four have 3 each)


def delay_runs_verdict(runs):
    """QA F15: each recording by itself. `runs`: midi_delays' dict of each
    buffer. A buffer counts when uo5 has at least DELAY_MIN_EDGES edges in
    it and DIO 3 and DIO 5 each answer every one. (ok, lines)."""
    ok, lines = bool(runs), []
    if not runs:
        lines.append("no recording")
    for i, pr in enumerate(runs):
        n = pr.get("uo5", 0)
        good = n >= DELAY_MIN_EDGES and len(pr[3]) == n and len(pr[5]) == n
        ok &= good
        if not good:
            lines.append("recording %d: uo5 has %d edges (at least %d wanted), DIO 3 answers %d, DIO 5 answers %d: "
                         "NOT every edge on both lines" % (i + 1, n, DELAY_MIN_EDGES, len(pr[3]), len(pr[5])))
    if ok:
        lines.append("each of the %d recordings: every edge of uo5 answered on DIO 3 and on DIO 5 (%s edges)"
                     % (len(runs), ", ".join(str(pr["uo5"]) for pr in runs)))
    return ok, lines


def delay_verdict(pairs, sample_ns, clk):
    """SEMANTICS 18.2 on the AD3's buffers: the prediction is XBAR cycles at
    every edge; each edge reads within one sample of it, and all edges
    within one sample of each other (the same delay every time, read at a
    sample phase that drifts). (ok, lines, summary)."""
    pred = XBAR * 1e9 / clk
    lines, ok, summ = [], True, {}
    for dio, name in ((3, "uio2 (DIO 3, clean)"), (5, "uio0 (DIO 5)")):
        ds = [d for _, d in pairs[dio]]
        if not ds:
            ok = False
            lines.append("uo5 -> %s: no edge pairs" % name)
            continue
        mean = sum(ds) / len(ds)
        hist = {}
        for d in ds:
            hist[int(round(d))] = hist.get(int(round(d)), 0) + 1
        good = all(abs(d - pred) <= sample_ns + 0.5 for d in ds) and max(ds) - min(ds) <= sample_ns + 0.5
        ok &= good
        rise = [d for v, d in pairs[dio] if v]
        fall = [d for v, d in pairs[dio] if not v]
        lines.append("uo5 -> %s: %d edges (%d rising, %d falling), mean %.1f ns (%.2f clocks), %.0f to %.0f ns; "
                     "%s; rising mean %s, falling mean %s"
                     % (name, len(ds), len(rise), len(fall), mean, mean * clk / 1e9, min(ds), max(ds),
                        ", ".join("%d ns x%d" % (k, hist[k]) for k in sorted(hist)),
                        "%.1f ns" % (sum(rise) / len(rise)) if rise else "-",
                        "%.1f ns" % (sum(fall) / len(fall)) if fall else "-"))
        summ[str(dio)] = dict(n=len(ds), mean_ns=mean, min_ns=min(ds), max_ns=max(ds), hist=hist,
                              rise_mean_ns=sum(rise) / len(rise) if rise else None,
                              fall_mean_ns=sum(fall) / len(fall) if fall else None)
    return ok, lines, summ


def midi_delay_judge(paths, clk, log=print):
    """The delay recordings, judged: each by itself (QA F15), then all the
    edges together. (ok, the per-recording dicts, summary, sample)."""
    pred = XBAR * 1e9 / clk
    allp, runs, per, sample = {3: [], 5: []}, [], [], 10.0
    for i, path in enumerate(paths):
        pairs, sample = midi_delays(path)
        per.append(pairs)
        for dio in (3, 5):
            allp[dio] += pairs[dio]
        log("midi delay: run %d of %d (%s, %.0f ns a sample): DIO 6 -> DIO 3: %s; DIO 6 -> DIO 5: %s"
            % (i + 1, len(paths), os.path.relpath(path, ROOT) if path.startswith(ROOT) else path, sample,
               " ".join("%.0f" % d for _, d in pairs[3]) or "none",
               " ".join("%.0f" % d for _, d in pairs[5]) or "none"))
        runs.append(dict(recording=os.path.relpath(path, ROOT) if path.startswith(ROOT) else path, sample_ns=sample,
                         uo5_edges=pairs["uo5"], pairs={str(k): v for k, v in pairs.items() if k != "uo5"}))
    rok, rlines = delay_runs_verdict(per)
    ok, lines, summ = delay_verdict(allp, sample, clk)
    ok &= rok
    for line in rlines + lines:
        log("midi delay: %s" % line)
    log("midi delay: %s" % ("as predicted: %d cycles (%.0f ns), within one sample" % (XBAR, pred) if ok else
                            "NOT as predicted (%d cycles, %.0f ns, within one sample, every edge of every recording)"
                            % (XBAR, pred)))
    return ok, runs, summ


def midi_delay_main(a, clk):
    if a.delay_csv:                     # judge kept recordings again, without the board
        ok, runs, summ = midi_delay_judge(a.delay_csv, clk)
        return 0 if ok else 1
    plan = midi_song_plan(a.midi, clk)
    pred = XBAR * 1e9 / clk
    print("midi delay: prediction (SEMANTICS 18.1, 18.2): uio2 and uio0 follow uo5 %d cycles later, %.0f ns at "
          "%.0f MHz, at every edge (uo5 changes on the chip's own clock); the AD3 samples every 10 ns at 100 MS/s, "
          "so each edge reads within one sample of %.0f ns" % (XBAR, pred, clk / 1e6, pred), flush=True)
    paths = []
    t = kh.open_serial(a.serial, clk)
    try:
        for i in range(a.delay):
            paths.append(midi_delay_once(t, plan, a, "flip_delay_%d" % (i + 1)))
    finally:
        t.close()
    ok, runs, summ = midi_delay_judge(paths, clk, log=lambda x: print(x, flush=True))
    path = save(os.path.join(OUT, "midi_delay.json"),
                dict(build=a.build, clk_hz=clk, date=time.strftime("%Y-%m-%d %H:%M"), song=os.path.basename(a.midi),
                     prediction_ns=pred, ok=ok, summary=summ, runs=runs))
    print("saved %s" % os.path.relpath(path, ROOT))
    return 0 if ok else 1


def midi_main(a):
    clk = int(a.clock)
    try:
        if a.delay:
            return midi_delay_main(a, clk)
        p, plan, mpath = midi_prediction(a, clk)
        good, lines = midi_model_lines(p)
        for line in lines:
            print("midi: %s" % line)
        print("midi: the plan for song.py check: %s" % os.path.join(*MIDI_PLAN))
        print("saved %s" % os.path.relpath(mpath, ROOT))
        if a.model:
            return 0 if good else 1
        res = dict(id=p["id"], build=a.build, clk_hz=clk, date=time.strftime("%Y-%m-%d %H:%M"), song=p["song"],
                   note=p["note"], msg=p["msg"], bit=p["bit"], key=p["key"], new_key=p["new_key"])
        ok = good
        if a.serial:
            t = kh.open_serial(a.serial, clk)
            try:
                path, ent, flags = midi_board(t, p, plan, a)
            finally:
                t.close()
            fok, fline = bench_flags(flags)
            cok, cline = midi_capture_verdict(ent, p, True)
            ok &= fok and cok
            print("midi: %s" % fline)
            print("midi: tile 2's capture: %s" % cline)
            res.update(flags={str(k): v for k, v in flags.items()}, capture=cline, capture_ok=cok)
        else:
            path = a.csv
        rok, rlines, rres = midi_judge_recording(path, p, plan)
        ok &= rok
        for line in rlines:
            print("midi: %s" % line)
        res.update(recording=os.path.relpath(path, ROOT) if path.startswith(ROOT) else path, ok=ok, **rres)
        print("midi: board: %s" % ("one note changed (message %d, key %d became %d), nothing else; as the model's"
                                   % (p["msg"], p["key"], p["new_key"]) if ok else "NOT as the model's"))
        print("saved %s" % os.path.relpath(save(os.path.join(OUT, "midi_flip.json"), res), ROOT))
    except (BenchError, kh.KeyerError, ad3_capture.Ad3Error, pj.SigrokError, OSError, ValueError) as e:
        print("midi: %s" % e)
        return 2
    return 0 if ok else 1


def bench_flags(flags):
    bad = {t: [hex(x) for x in fl if x] for t, fl in flags.items()}
    ok = not any(bad.values()) and all(0 in fl for fl in flags.values())
    return ok, "song flags: %s" % ("none (all on time)" if ok else bad if any(bad.values()) else
                                   "no end flag %s" % flags)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("id", nargs="?")
    ap.add_argument("--ws2812", action="store_true",
                    help="the LED version: tile 1 flips one bit of the WS2812 stick's frame (BENCH 8.5)")
    ap.add_argument("--led", type=int, default=WS_LED, help="with --ws2812: the LED whose red top bit flips")
    ap.add_argument("--midi", metavar="SONG.mid",
                    help="the MIDI version: tile 0 plays SONG.mid, tile 1 changes one note in flight (BENCH 8.5)")
    ap.add_argument("--note", type=int, default=MIDI_NOTE, help="with --midi: the Note-On to change (0: the first)")
    ap.add_argument("--bit", type=int, default=MIDI_BIT, help="with --midi: the bit of its key to invert (0 to 6)")
    ap.add_argument("--delay", type=int, default=0,
                    help="with --midi --serial: N buffers at 100 MS/s, the delay from uo5 to uio2 and uio0")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--model", action="store_true")
    src.add_argument("--serial")
    src.add_argument("--csv")
    src.add_argument("--delay-csv", nargs="+", metavar="CSV",
                     help="the delay run's kept recordings, judged again without the board")
    ap.add_argument("--clock", type=float, default=bc.BENCH_CLOCK)
    ap.add_argument("--build", default="", help="BENCH 8.0's BUILD, recorded with the result")
    ap.add_argument("--seconds", type=float, help="the recording's length (default 10; --midi: the melody's plus 13)")
    ap.add_argument("--rate", type=float, help="the recording's rate (default 1 MS/s; --midi: 250 kHz)")
    ap.add_argument("--lead", type=float, default=8)
    ap.add_argument("--live", type=int, default=0, help="with --serial: N runs, no recording (the film shot)")
    ap.add_argument("--every", type=float, default=3.0, help="with --live: seconds between runs")
    a = ap.parse_args(argv)
    if a.live and not a.serial:
        ap.error("--live needs --serial")
    if a.delay_csv:
        return midi_delay_main(a, int(a.clock))
    if a.midi:
        if a.id or a.ws2812 or a.live:
            ap.error("--midi takes no ID, no --ws2812 and no --live")
        if a.delay and not a.serial:
            ap.error("--delay needs --serial")
        return midi_main(a)
    if a.delay:
        ap.error("--delay goes with --midi")
    a.seconds = 10 if a.seconds is None else a.seconds
    a.rate = 1_000_000 if a.rate is None else a.rate
    if a.ws2812:
        if a.id or a.csv:
            ap.error("--ws2812 takes no ID and no --csv (the AD3 at 1 MS/s cannot see a 0.4 us pulse)")
        return ws_main(a)
    if not a.id:
        ap.error("an ID, or --ws2812")
    clk = int(a.clock)
    pid = a.id
    name = "fault_" + pid.replace("-", "_")
    mpath = os.path.join(OUT, "faults_%s_model.json" % pid)
    try:
        if a.csv and os.path.exists(mpath):
            with open(mpath) as f:
                p = json.load(f)
        else:
            p = plan(pid, clk)
            save(mpath, p)
        print("%s: model at %.0f MHz: %s (%s); flip at cycle %d for %d cycles (%.1f us), %.1f us after "
              "the line's first edge" % (pid, clk / 1e6, p["outcome"], p["detail"].split("; the judge")[0][:120],
                                         p["flip"][0], p["flip"][1], us(p["ui"], clk),
                                         us(p["flip"][0] - p["first_edge"], clk)))
        if p["wire"]:
            for pad, w in p["wire"].items():
                print("%s: the line is on pad %s: it needs the jumper to %s" % (pid, pad, WIRE_HOLE.get(w, w)))
        if a.model:
            print("saved %s" % os.path.relpath(mpath, ROOT))
            return 0
        res = dict(id=pid, build=a.build, clk_hz=clk, date=time.strftime("%Y-%m-%d %H:%M"),
                   model_outcome=p["outcome"])
        ok = True
        if a.live:
            case = dict(faults.case_of(pid, clk_hz=clk), id=pid)
            return 0 if live(case, p, a) else 1
        if a.serial:
            case = faults.case_of(pid, clk_hz=clk)
            path, ent = run_board(case, p, a, name)
            cok, line = capture_verdict(ent, p)
            ok &= cok
            res["capture"] = line
            print("%s: %s" % (pid, line))
        else:
            path = a.csv
        outcome, detail, verdict, spans, first = judge_recording(pid, path, p, clk)
        res.update(recording=os.path.relpath(path, ROOT) if path.startswith(ROOT) else path,
                   outcome=outcome, detail=detail, verdict=verdict,
                   spans_us=[[round(us(s - first, clk), 1), round(us(e - s, clk), 1)] for s, e in spans]
                   if first is not None else [])
        if first is not None and len(spans) == 1:
            s, e = spans[0]
            # QA F12: the one span is where the model puts it and as long, within 2 samples
            # and 2 clocks (as midi_judge_recording), or the run fails
            want_at = p["flip"][0] - p["first_edge"]
            tol = 2 * csv_sample_ns(path) * clk / 1e9 + 2
            placed = abs((e - s) - p["ui"]) <= tol and abs((s - first) - want_at) <= tol + 2e-4 * want_at
            ok &= placed
            res["placed"] = placed
            print("%s: AD3: the copies differ once, for %.1f us, %.1f us after the line's first edge "
                  "(model: %.1f us at %.1f us)%s" % (pid, us(e - s, clk), us(s - first, clk),
                                                     us(p["ui"], clk), us(want_at, clk),
                                                     "" if placed else ": NOT where the model puts it"))
        else:
            ok = False
            print("%s: AD3: the copies differ in %d spans, not one: %s" % (pid, len(spans), res["spans_us"][:4]))
        print("%s: board: %s (%s); the judge on the flipped copy: %s" % (pid, outcome, detail[:160], verdict))
        print("%s: %s the model's prediction (%s)" % (pid, "as" if outcome == p["outcome"] else "NOT as",
                                                      p["outcome"]))
        ok &= outcome == p["outcome"]       # QA F12: "NOT as the model's prediction" is a fail
        print("saved %s" % os.path.relpath(save(os.path.join(OUT, "faults_%s.json" % pid), res), ROOT))
        if outcome == "n/a":
            ok = False
    except (BenchError, ad3_capture.Ad3Error, pj.SigrokError, OSError, faults.Unfit) as e:
        print("%s: %s" % (pid, e))
        return 2
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
