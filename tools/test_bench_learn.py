"""tools/bench_learn.py (docs/LEARN_BENCH.md) rehearsed on the golden model:
a line model as the AD3 plays a signal no program was written for, tile
0's capture engine records it through the commands a person types at the
bench (on the port model:learn), the learner writes a program, tile 2
speaks fresh messages and sigrok reads them from the sampler's CSV and
from tile 0's own capture.

The model runs about 10,000 chip cycles a second, so the rehearsal plays
the bench signal's format at 500,000 baud (100 cycles a bit) in place of
12,345 baud (4050.22 cycles a bit), with 20 recordings in place of 25.
The bench rate itself is tried on recordings computed without the chip
(ideal_recording, checked here against the model's), and once, by hand,
with `bench_learn.py model` (about 10 minutes).

The learner (tools/keyerlearn.py) takes the recordings as the bench makes
them: triggered by the line, a line that idles high, a bit time that is
no whole number of cycles, edges that wobble by a cycle or two. A decline
is a failure here, with the learner's own reason.

SPDX-License-Identifier: Apache-2.0
"""
import contextlib
import io
import json
import os
import random
import re
import shutil
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bench_learn as bl  # noqa: E402
import keyerhost as kh  # noqa: E402
import learn_rig as lr  # noqa: E402
import proto_judge as pj  # noqa: E402

QUICK_BAUD = 500_000
CLK = bl.CLOCK_HZ
PORT = ["--serial", "model:learn", "--clock", "50e6"]
MISSED = 3                       # the stand-in does not send this recording when first asked

_RUN = {}


def _cli(d, *args, operator=None, ad3=None):
    """One command as typed at the bench: (exit status, what it printed)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = bl.main(["--dir", d] + list(args), operator=operator, ad3=ad3)
    return rc, out.getvalue()


def _run():
    """plan and record through the command line, once for the module."""
    if _RUN:
        return _RUN
    d = tempfile.mkdtemp(prefix="bench_learn_")
    sig = bl.signal("serial7e2", QUICK_BAUD)
    mb = bl.ModelBench(seed=7)
    kh.register_model_port("learn", lambda clk: mb.t)
    rc, plan_out = _cli(d, "plan", "--baud", str(QUICK_BAUD), "--random", "4", "--runs", "1", "--seed", "rehearsal")
    assert rc == 0
    plan = bl._load(d, "plan.json")
    asked, on = [], []

    def operator(k, it, attempt, why):
        asked.append((k, attempt, why))
        if not on:                       # the first ask: the AD3's output is only switched on
            on.append(1)
            mb.drive(sig, after=900)
        elif not (k == MISSED and attempt == 0):
            mb.play(sig, it["messages"], after=900)

    rc, rec_out = _cli(d, *PORT, "record", "--window", "0.00023", "--timeout", "0.0005", "--poll", "0.000012",
                       operator=operator)
    assert rc == 0, rec_out
    _RUN.update(d=d, sig=sig, mb=mb, plan=plan, plan_out=plan_out, rec_out=rec_out, asked=asked,
                file=bl._load(d, "recordings.json"))
    return _RUN


def _need_learner():
    if not os.path.exists(os.path.join(HERE, "keyerlearn.py")):
        pytest.skip("tools/keyerlearn.py is not in this tree")


def _learned():
    """The learn step on the recordings as they are; its program is kept
    as <d>/good.s."""
    _need_learner()
    r = _run()
    if "native" not in r:
        rc, out = _cli(r["d"], "learn")
        r["native"] = dict(rc=rc, out=out, res=bl._load(os.path.join(r["d"], "out"), "result.json"))
        r["learned"] = rc == 0
        if rc == 0:
            shutil.copy(os.path.join(r["d"], "out", "program.s"), os.path.join(r["d"], "good.s"))
            shutil.copy(os.path.join(r["d"], "out", "description.md"), os.path.join(r["d"], "good.md"))
    return r


def _spoken():
    """The speak step through the command line, the sampler's CSV, and both
    compares."""
    r = _learned()
    assert r["learned"], "the learner gave no program: %s" % r["native"]["res"]["reason"][:400]
    if "speak" not in r:
        r["speak"] = _speak(r, os.path.join(r["d"], "good.s"), "speak")
    return r


class _Capture:
    def wait(self):
        return 0


def _speak(r, program, name, *more):
    """`speak --ad3` with the model's sampler in place of WaveForms: the
    sampler's recording starts where the command starts the AD3's. It
    takes as many samples a bit as the AD3 at 1 MS/s takes of the bench
    signal's bit (81)."""
    d, mb = r["d"], r["mb"]
    started = []

    def ad3(name_, seconds, rate):
        started.append((mb.tick, name_, seconds, rate, (mb.k.pad_uo >> 5) & 1))
        return _Capture()

    rc, out = _cli(d, *PORT, "speak", "--seed", "rehearsal", "--wait", "0.0007", "--program", program,
                   "--ad3", "--lead", "0", *more, ad3=ad3)
    assert len(started) == 1 and started[0][1:] == ("learn_speak", 10, 1_000_000, 0)   # the pad is low at the start
    csv = mb.csv(os.path.join(d, name + ".csv"), r["sig"], 1e6 * QUICK_BAUD / 12345, started[0][0])
    return dict(rc=rc, out=out, spoken=bl._load(d, "spoken.json"), csv=csv,
                by_csv=_cli(d, "compare", csv), by_ear=_cli(d, "compare", "--heard"))


# ---------------------------------------------------------------- without the chip

def test_plan_is_learn_md_5_with_counts_for_a_hand():
    sig = bl.signal("serial7e2")
    plan = bl.make_plan(sig)
    kinds = [it["kind"] for it in plan["items"]]
    assert kinds == ["base"] + ["flip"] * 14 + ["random"] * 8 + ["run"] * 2
    base = plan["items"][0]["messages"][0]
    flips = [it["messages"][0] for it in plan["items"][1:15]]
    assert sorted((a ^ b) << (8 * k) for f in flips for k, (a, b) in enumerate(zip(f, base)) if a != b) == \
        sorted(1 << (8 * k + b) for k in range(2) for b in range(7))
    assert all(len(m) == 2 and all(0 <= b < 128 for b in m) for it in plan["items"] for m in it["messages"])
    assert all(len(it["messages"]) == (3 if it["kind"] == "run" else 1) for it in plan["items"])
    assert bl.make_plan(sig) == plan and bl.make_plan(sig, seed="other") != plan
    text = bl.send_list(sig, plan).splitlines()
    assert "12345" in text[1] and "DIO 14" in text[1] and "Bits = 7" in text[1] and "Parity = Even" in text[1]
    assert text[3] == " 1  base    0x%02X 0x%02X" % tuple(base) and len(text) == 3 + 25
    fresh = bl.fresh_messages(sig, 6, [m for it in plan["items"] for m in it["messages"]], seed=1)
    assert len({tuple(m) for m in fresh}) == 6
    assert not {tuple(m) for m in fresh} & {tuple(m) for it in plan["items"] for m in it["messages"]}


def test_the_signal_is_7e2():
    sig = bl.signal("serial7e2")
    assert sig.bits([[0x53, 0x00]]) == [0, 1, 1, 0, 0, 1, 0, 1, 0, 1, 1] + [0] + [0] * 7 + [0, 1, 1]
    w = sig.wave([[0x53, 0x00]])
    assert w["idle"] == [1] and w["edges"][0][0] == (0.0, 0) and abs(w["seconds"] - 22 / 12345) < 1e-12
    rows = bl.pattern_file(sig, [[0x53, 0x00]]).splitlines()
    assert rows[0].startswith("#") and "12345" in rows[0]
    assert [int(x) for x in rows[1:]] == [1] * 4 + sig.bits([[0x53, 0x00]]) + [1] * 8


def test_a_capture_becomes_a_recording():
    idle = bl.IDLE_DELTA
    entries = [(0, 0), (100, 1), (idle, 1), (50, 0), (200, 1), (idle, 1), (idle, 1)]
    r = bl.recording(entries, 1, [[1, 2]], 1)
    assert r["edges"] == [[[-1, 1], [0, 0], [100, 1], [100 + idle + 50, 0], [100 + idle + 250, 1]]]
    assert r["end"] == 100 + 3 * idle + 250 and r["messages"] == [[1, 2]] and r["complete"]
    ok = dict(overflow=0)
    assert bl.problem(entries, ok) is None
    assert "switched" in bl.problem([(0, 1), (idle, 1), (idle, 1)], ok)
    assert "still changing" in bl.problem(entries[:5], ok)
    assert "overflow" in bl.problem(entries, dict(overflow=1))
    f = bl.recordings_file(bl.signal("serial7e2"), CLK, [r])
    assert f["origin"] == "trigger" and f["channels"] == [{"pad": 21}] and f["message_bytes"] == 2
    assert f["recordings"][0]["edges"][0][0] == [-1, 1]          # the line's level before the first change


def _ideal(sig, messages, rate_scale=1.0, flip=None, tail=20):
    """The signal's own waveform as edges in ns for judge(); `flip` inverts
    one bit time."""
    bits = [1] * 4 + sig.bits(messages) + [1] * tail
    if flip is not None:
        bits[4 + flip] ^= 1
    unit = 1e9 / (sig.baud * rate_scale)
    e = [(0, 1)]
    for k, b in enumerate(bits):
        if b != e[-1][1]:
            e.append((int(k * unit), b))
    return {0: e}, int(len(bits) * unit)


@pj.need_sigrok()
def test_sigrok_judges_the_signal_and_only_it():
    sig = bl.signal("serial7e2")
    msgs = [[0x53, 0x2A], [0x00, 0x7F], [0x41, 0x15]]
    ok, lines = bl.judge(sig, msgs, *_ideal(sig, msgs))
    assert ok and lines[-1] == "PASS: sigrok (uart) read 3 of 3 fresh messages" and lines[0].endswith("53 2A: PASS")
    assert not bl.judge(sig, msgs, *_ideal(sig, msgs, flip=8))[0]             # a parity bit
    assert not bl.judge(sig, msgs, *_ideal(sig, msgs, flip=3))[0]             # a data bit
    assert not bl.judge(sig, msgs, *_ideal(sig, msgs, rate_scale=1.08))[0]    # 8 % fast
    assert not bl.judge(sig, msgs, *_ideal(sig, msgs + [[1, 2]]))[0]          # one message more than was sent
    assert not bl.judge(sig, msgs, *_ideal(sig, msgs[:2]))[0]                 # one fewer
    assert not bl.judge(sig, [msgs[0], [0x00, 0x7E], msgs[2]], *_ideal(sig, msgs))[0]
    eight = bl.Serial("8n1", 12345, 8, "even", 1, 2)                          # another frame at the same rate
    assert not bl.judge(sig, msgs, *_ideal(eight, msgs))[0]


# ---------------------------------------------------------------- record, on the model

def test_record_keeps_one_labelled_capture_a_planned_message():
    r = _run()
    f, items = r["file"], r["plan"]["items"]
    assert len(items) == 20 and [x["messages"] for x in f["recordings"]] == [it["messages"] for it in items]
    assert set(f) == {"format", "case", "origin", "clock_hz", "pullups_on_uio", "listener", "channels",
                      "message_bytes", "recordings"}                          # no name, no rate, no frame
    assert f["origin"] == "trigger" and f["clock_hz"] == CLK and f["channels"] == [{"pad": 21}]
    rng = random.Random(0)
    for x in f["recordings"]:
        e = x["edges"][0]
        assert e[0] == [-1, 1] and e[1] == [0, 0] and e[-1][1] == 1           # idle high, a start bit, idle again
        assert e == bl.ideal_recording(r["sig"], x["messages"], CLK, rng)["edges"][0]
        assert x["windows"][0]["entries"][-1][0] == bl.IDLE_DELTA and len(x["windows"][0]["entries"]) < bl.CAP_LEN
    assert "record: 20 recordings" in r["rec_out"]


def test_record_asks_again_after_a_switch_on_and_after_a_missed_send():
    r = _run()
    asked = r["asked"]
    assert asked[0] == (0, 0, "") and "switched" in asked[1][2] and asked[1][:2] == (0, 0)
    assert [a[:2] for a in asked if a[0] == MISSED] == [(MISSED, 0), (MISSED, 1)]
    assert len(asked) == 20 + 2
    out = r["rec_out"]
    assert "not kept: only 1 change" in out and out.count("send again") == 2
    first = r["plan"]["items"][0]["messages"][0]
    assert "send 1 of 20 (base): 0x%02X 0x%02X" % tuple(first) in out


def test_record_goes_on_from_a_stopped_run():
    r = _run()
    d = tempfile.mkdtemp(prefix="bench_learn_resume_")
    shutil.copy(os.path.join(r["d"], "plan.json"), d)
    f = json.loads(json.dumps(r["file"]))
    f["recordings"] = f["recordings"][:19]
    with open(os.path.join(d, "recordings.json"), "w") as fh:
        json.dump(f, fh)
    asked = []

    def operator(k, it, attempt, why):
        asked.append(k)
        r["mb"].play(r["sig"], it["messages"], after=900)

    rc, out = _cli(d, *PORT, "record", "--drop", "1", "--window", "0.00023", "--timeout", "0.0005",
                   "--poll", "0.000012", operator=operator)                   # the 19th was a wrong send
    assert rc == 0 and asked == [18, 19] and "going on after the 18 recordings" in out
    g = bl._load(d, "recordings.json")
    assert [x["edges"] for x in g["recordings"]] == [x["edges"] for x in r["file"]["recordings"]]


# ---------------------------------------------------------------- learn, speak, compare

def test_the_learner_takes_triggered_recordings():
    """The bench convention as announced: "origin": "trigger", the line
    idle at a level that is not the pad's level out of reset."""
    r = _learned()
    assert r["native"]["rc"] == 0, r["native"]["res"]["reason"][:400]
    out = r["native"]["out"]
    assert "learner: learned" in out
    # what nobody told it: the parity bit of each character, and that the line idles high
    assert out.count("the parity (XOR) of 7 message bits") == 2 and "high before the first message" in out
    assert "puts every pad at its idle level" in out
    # the source's bit: 100 cycles here, a whole number, so these recordings agree to the cycle
    assert "one bit every 100 cycles" in out and "do not agree to the cycle" not in out, out


@pj.need_sigrok()
def test_keyer_speaks_what_it_learned_and_sigrok_reads_it():
    r = _spoken()
    s = r["speak"]
    assert s["rc"] == 0 and s["spoken"]["left"] == 0 and len(s["spoken"]["messages"]) == 6
    played = {tuple(m) for it in r["plan"]["items"] for m in it["messages"]}
    assert not played & {tuple(m) for m in s["spoken"]["messages"]}           # fresh: none was in a recording
    for rc, out in (s["by_csv"], s["by_ear"]):
        lines = out.splitlines()
        assert rc == 0 and lines[-1] == "PASS: sigrok (uart) read 6 of 6 fresh messages", out
        assert len(lines) == 7 and all(x.endswith(": PASS") for x in lines[:6])
    assert "a program of" in s["out"] and "the AD3's recording: captures/wf/learn_speak.csv" in s["out"]


@pj.need_sigrok()
def test_a_second_run_passes_too():
    """The first run leaves uo5 high; the reset of the second makes it
    fall. The AD3's recording starts after that fall, so sigrok does not
    read it as a start bit."""
    r = _spoken()
    assert (r["mb"].k.pad_uo >> 5) & 1 == 1
    s = _speak(r, os.path.join(r["d"], "good.s"), "again")
    assert s["by_csv"][0] == 0 and s["by_ear"][0] == 0, s["by_csv"][1]


@pj.need_sigrok()
def test_a_wrong_program_fails_compare():
    """LEARN.md 8's control (`speak --wrong`): one instruction complements
    the first byte taken from the inbox."""
    r = _spoken()
    s = _speak(r, os.path.join(r["d"], "good.s"), "wrong", "--wrong")
    assert "the WRONG program" in s["out"]
    for rc, out in (s["by_csv"], s["by_ear"]):
        assert rc == 1 and out.splitlines()[-1].startswith("FAIL: sigrok (uart) read") and "message 1: sent" in out
        assert out.splitlines()[0].endswith(": FAIL")


@pj.need_sigrok()
def test_compare_fails_when_another_message_was_expected():
    r = _spoken()
    d = tempfile.mkdtemp(prefix="bench_learn_expect_")
    sp = json.loads(json.dumps(r["speak"]["spoken"]))
    sp["messages"][4][1] ^= 0x10
    with open(os.path.join(d, "spoken.json"), "w") as f:
        json.dump(sp, f)
    for args in (("compare", r["speak"]["csv"]), ("compare", "--heard")):
        rc, out = _cli(d, *args)
        assert rc == 1 and out.splitlines()[4].endswith(": FAIL") and out.splitlines()[3].endswith(": PASS")
        assert out.splitlines()[-1] == "FAIL: sigrok (uart) read 5 of 6 fresh messages"


@pj.need_sigrok()
def test_wrong_labels_give_no_program_that_passes():
    """LEARN.md 8's control: the labels of the single-message recordings
    moved one place along."""
    r = _spoken()
    d = tempfile.mkdtemp(prefix="bench_learn_shuffled_")
    shutil.copy(os.path.join(r["d"], "plan.json"), d)
    with open(os.path.join(d, "recordings.json"), "w") as f:
        json.dump(lr.shuffled(r["file"]), f)
    rc, out = _cli(d, "learn")
    if rc:
        assert "learner: declined" in out
        return
    q = dict(r, d=d)
    s = _speak(q, os.path.join(d, "out", "program.s"), "shuffled")
    assert s["by_csv"][0] == 1 and s["by_ear"][0] == 1


# ---------------------------------------------------------------- the bench rate, without the chip

def _bench_rate_file(seed, jitter):
    """25 recordings at 12,345 baud as the capture engine makes them. Seed
    "model" gives, edge for edge, the recordings `bench_learn.py model
    --jitter 0 --seed model` made on the chip model on 2026-12-24 (and
    with jitter 2 those of `model --jitter 2 --seed model`, compared
    the same day)."""
    sig = bl.signal("serial7e2")
    rng = random.Random(seed)
    plan = bl.make_plan(sig, seed if isinstance(seed, str) else "bench")
    recs = [bl.ideal_recording(sig, it["messages"], CLK, rng, jitter) for it in plan["items"]]
    return bl.recordings_file(sig, CLK, recs)


@pytest.mark.parametrize("seed,jitter", [("model", 0), ("model", 2), (5, 0), (5, 1), (5, 2), (6, 3)])
def test_the_learner_on_recordings_at_the_bench_rate(seed, jitter, tmp_path):
    """12,345 baud is 4050.22 cycles a bit: no edge sits on a whole bit
    grid, and each recording has its own phase (the seed). `jitter` moves
    every edge by up to that many cycles more. The learner must find the
    bit time as a real number, the frame and the parity, and say how far
    the recordings lie from its grid."""
    _need_learner()
    d = str(tmp_path)
    with open(os.path.join(d, "recordings.json"), "w") as f:
        json.dump(_bench_rate_file(seed, jitter), f)
    res = bl.learn(d, log=lambda *a: None)
    assert res["status"] == "learned", "seed %s, jitter %d: the learner %s: %s" % (
        seed, jitter, res["status"], res["reason"][:300])
    assert 0 < res["words"] <= bl.SPEAK_WORDS
    text = res["description"]
    m = re.search(r"one unit is ([0-9.]+) cycles", text)
    assert m and abs(float(m.group(1)) - CLK / 12345.0) < 0.15, text
    assert text.count("the parity (XOR) of 7 message bits") == 2
    m = re.search(r"lie up to (\d+) cycles from the fitted grid\), so the program was accepted with every change within "
                  r"(\d+) cycles", text)
    assert m and int(m.group(1)) <= 2 * jitter + 2 and int(m.group(2)) <= 2 * jitter + 8, text


@pytest.mark.skipif(not os.environ.get("KEYER_BENCH_LEARN_SLOW"), reason="about 10 minutes: set KEYER_BENCH_LEARN_SLOW=1")
@pj.need_sigrok()
def test_the_whole_run_at_the_bench_rate(tmp_path):
    _need_learner()
    out = bl.run_model(str(tmp_path), bl.signal("serial7e2"), jitter=2, seed="model", log=lambda *a: None)
    assert out["learner"]["status"] == "learned", out["learner"]["reason"][:300]
    assert out["csv"][0] and out["heard"][0], (out["csv"][1], out["heard"][1])
