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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("id")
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
