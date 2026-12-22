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

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import json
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
    return ok, ("tile 2's capture: the copies differ once, for %d cycles (the flip asked for %d), "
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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("id", nargs="?")
    ap.add_argument("--ws2812", action="store_true",
                    help="the LED version: tile 1 flips one bit of the WS2812 stick's frame (BENCH 8.5)")
    ap.add_argument("--led", type=int, default=WS_LED, help="with --ws2812: the LED whose red top bit flips")
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--model", action="store_true")
    src.add_argument("--serial")
    src.add_argument("--csv")
    ap.add_argument("--clock", type=float, default=bc.BENCH_CLOCK)
    ap.add_argument("--build", default="", help="BENCH 8.0's BUILD, recorded with the result")
    ap.add_argument("--seconds", type=float, default=10)
    ap.add_argument("--rate", type=float, default=1_000_000)
    ap.add_argument("--lead", type=float, default=8)
    ap.add_argument("--live", type=int, default=0, help="with --serial: N runs, no recording (the film shot)")
    ap.add_argument("--every", type=float, default=3.0, help="with --live: seconds between runs")
    a = ap.parse_args(argv)
    if a.live and not a.serial:
        ap.error("--live needs --serial")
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
            print("%s: AD3: the copies differ once, for %.1f us, %.1f us after the line's first edge "
                  "(model: %.1f us at %.1f us)" % (pid, us(e - s, clk), us(s - first, clk),
                                                   us(p["ui"], clk), us(p["flip"][0] - p["first_edge"], clk)))
        else:
            ok = False
            print("%s: AD3: the copies differ in %d spans, not one: %s" % (pid, len(spans), res["spans_us"][:4]))
        print("%s: board: %s (%s); the judge on the flipped copy: %s" % (pid, outcome, detail[:160], verdict))
        print("%s: %s the model's prediction (%s)" % (pid, "as" if outcome == p["outcome"] else "NOT as",
                                                      p["outcome"]))
        print("saved %s" % os.path.relpath(save(os.path.join(OUT, "faults_%s.json" % pid), res), ROOT))
        if outcome == "n/a":
            ok = False
    except (BenchError, ad3_capture.Ad3Error, pj.SigrokError, OSError, faults.Unfit) as e:
        print("%s: %s" % (pid, e))
        return 2
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
