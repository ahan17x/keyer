#!/usr/bin/env python3
"""The playground's "Learn it by listening" box (docs/LEARN.md): a
recording of a speaker, what the learner made of the recordings, and the
learned program beside the speaker for a message neither has seen.

The page runs this file in the browser through Pyodide, as it runs
tools/playground.py, and draws what handle_json() returns.

    python3 tools/playground_learn.py list
    python3 tools/playground_learn.py build [ID ...] [-o DIR]   site/playground/learn/<id>.json and index.json
                                                                (`playground.py build` does this too)
    python3 tools/playground_learn.py run ID [--seed N] [--json] [-o DIR]

A speaker is `uart`, the rig's reference, or a development protocol of
docs/LEARN.md 10 that has a case file (SPEAKERS). None of the 20 drawn
protocols is one, and build refuses any other id.

What is made when (the page says the same):

- **At build time, on the command line:** the recordings file the learner
  is given, the one `learn_rig.py record ID -R dev --quick` writes: the
  training set of LEARN.md 5 (some 40 to 110 runs of the speaker from
  reset), each run recorded from the pads of one 256-word tile of the model
  (learn_rig.record_quick). That is millions of cycles a speaker, too many
  for a browser, and it needs the speaker's case file, which needs its
  judge. The experiment's own recordings come from the chip's capture
  engine on the three-tile model (LEARN.md 5); the playground's do not.
- **Live, in the browser:** the learner, tools/keyerlearn.py, unchanged,
  on that file; then two runs on one tile for a message drawn there, the
  speaker's firmware and the learned program, compared change for change
  by learn_rig.twin_compare. The experiment's verdict is the protocol's
  judge (LEARN.md 7), which the browser does not have; this comparison
  with the speaker's own waveform is the rig's diagnosis (`learn_rig.py
  twin`), with the tolerance the rig uses for it (TOL).

The learner is a black box here with its command line as the contract,
`python3 keyerlearn.py recordings.json out` (LEARN.md 2): run_learner()
copies it and the chip's three tools into a new directory with the
recordings file, and runs it there with runpy as `__main__` with that
argv, in this process (a browser has no second process). It then reads
out/result.json, out/description.md and out/program.s as the rig does
(learn_rig.learner_result). Nothing of the learner is imported by name, so
the file can be replaced.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import contextlib
import hashlib
import io
import json
import os
import random
import runpy
import shutil
import sys
import tempfile
import time
import traceback
import types

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import keyerasm  # noqa: E402
import learn_rig as lr  # noqa: E402
import playground as pg  # noqa: E402
from playground import PlaygroundError  # noqa: E402

LEARN_DIR = "learn"                 # under site/playground/
# uart, then the development protocols with a case file, in the draw's
# development order (LEARN.md 10), dali last as the draw put it.
SPEAKERS = ["uart", "sdq", "flexray", "x2444m", "arm_itm", "tdm_audio", "rgb_led_spi", "dali"]
TOL = 2                             # cycles: learn_rig's tolerance for a twin (twin_judge, verdict)
SHOWN = (("base", 1), ("flip", 2), ("random", 2), ("multi", 1))    # the recordings the page steps through
CHECKS = 1000                       # random messages the build tries a speaker's rules on
KIND = {"base": "a random message, alone", "flip": "the same message with one bit flipped",
        "random": "another random message", "multi": "a run with as many messages as the judge's own case sends"}
# What a speaker's recordings depend on (build skips a speaker whose file is fresh).
INPUTS = ["tools/learn_rig.py", "tools/learn_pool.py", "tools/keyersim_s0.py", "tools/legacy/keyersim_v061.py",
          "tools/legacy/keyersim_n_v061.py", "tools/keyersim_n.py", "tools/keyerasm.py", "tools/keyer_isa.py",
          "tools/proto_judge.py", "tools/playground_learn.py"]


# ---------------------------------------------------------------- a speaker, without its case file

def case_of(spk, fw_path):
    """What learn_rig's recorder and comparison read of a case, from a built
    speaker: no judge. A run has the speaker's N messages, the only length
    the build measured."""
    def cycles(messages, clk_hz):
        if len(messages) != spk["n"] or int(clk_hz) != spk["clk_hz"]:
            raise PlaygroundError("a run of %s is %d message(s) at %d Hz" % (spk["id"], spk["n"], spk["clk_hz"]))
        return spk["cycles"]
    return types.SimpleNamespace(ID=spk["id"], CLK_HZ=spk["clk_hz"], TX=list(spk["tx"]), N=spk["n"], FW=fw_path,
                                 SYMBOLS=dict(spk["symbols"]), cycles=cycles)


def speaker_words(spk):
    """The speaker's firmware, assembled as the rig assembles it."""
    tmp = tempfile.mkdtemp()
    try:
        path = os.path.join(tmp, spk["fw"])
        with open(path, "w") as f:
            f.write(spk["source"])
        return lr.speaker_words(case_of(spk, path))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def draw_message(spk, rng):
    """One random message: each byte from the values the case file allows.
    The build checked the case file's valid() on CHECKS such draws and
    listed the corner messages it refuses (not_messages)."""
    while True:
        m = [rng.choice(vals) for vals in spk["message"]]
        if m not in spk["not_messages"]:
            return m


def hexs(messages):
    return " | ".join(" ".join("%02X" % b for b in m) for m in messages)


def signals(spk, edges, who=None):
    """The page's signals from per-pad edge lists, in the speaker's pad order."""
    out = []
    for p, e in zip(spk["tx"], edges):
        name = "%s (%s)" % (spk["names"][str(p)], pg.pin_label(p))
        out.append(dict(name=name if who is None else "%s: %s" % (who, name), wave=[[int(c), int(v)] for c, v in e],
                        role=who or "recorded"))
    return out


class _Pads:
    """A recording as learn_rig.twin_compare reads a run: edges(pad)."""

    def __init__(self, spk, rec):
        self.by_pad = {p: [tuple(x) for x in e] for p, e in zip(spk["tx"], rec["edges"])}

    def edges(self, pad):
        return self.by_pad[pad]


# ---------------------------------------------------------------- (a) the recordings

def show(spk):
    """The recordings the page steps through: the first of each kind
    (SHOWN), each with its label and its waveform as the learner gets it."""
    recs = spk["recordings"]["recordings"]
    kinds = spk["kinds"]
    picked = []
    for kind, n in SHOWN:
        picked += [i for i, k in enumerate(kinds) if k == kind][:n]
    out = []
    for i in picked:
        r = recs[i]
        out.append(dict(index=i, kind=kinds[i], what=KIND[kinds[i]], messages=r["messages"], sent=hexs(r["messages"]),
                        cycles=r["end"], clk_hz=spk["clk_hz"],
                        changes=sum(len(e) - 1 for e in r["edges"]), signals=signals(spk, r["edges"])))
    return dict(id=spk["id"], title=spk["title"], fw=spk["fw"], clk_hz=spk["clk_hz"], runs=len(recs),
                message_bytes=len(spk["message"]), n=spk["n"], run_cycles=spk["cycles"],
                recorded_cycles=sum(r["end"] for r in recs),
                pins=["%s (%s)" % (spk["names"][str(p)], pg.pin_label(p)) for p in spk["tx"]], recordings=out)


# ---------------------------------------------------------------- (b) the learner

def blocks(md):
    """description.md as [[kind, text]] for the page: h1, h2, h3, li
    (a list item, its marker kept for a numbered one), pre and p. Nothing
    else of markdown is read; the text is shown as it is."""
    out, para, pre = [], [], None
    for line in (md or "").splitlines():
        if line.strip().startswith("```"):
            if pre is None:
                pre = []
            else:
                out.append(["pre", "\n".join(pre)])
                pre = None
            continue
        if pre is not None:
            pre.append(line)
            continue
        s = line.strip()
        head = len(s) - len(s.lstrip("#"))
        item = s[:2] in ("- ", "* ") or (s.split(". ", 1)[0].isdigit() and ". " in s)
        if para and (not s or head or item):
            out.append(["p", " ".join(para)])
            para = []
        if not s:
            continue
        if head and s[head:head + 1] == " ":
            out.append(["h%d" % min(head, 3), s[head:].strip()])
        elif item:
            out.append(["li", s[2:].strip() if s[:2] in ("- ", "* ") else s])
        else:
            para.append(s)
    if pre is not None:
        out.append(["pre", "\n".join(pre)])
    if para:
        out.append(["p", " ".join(para)])
    return out


def run_learner(recordings, learner=None):
    """`python3 keyerlearn.py recordings.json out` in this process: (status,
    reason, program, description, log). status is learned, declined or
    crashed, as learn_rig.learner_result reads the output directory.
    learner: another file to run in keyerlearn.py's place (the tests')."""
    d = tempfile.mkdtemp(prefix="keyerlearn_")
    saved = (os.getcwd(), sys.argv, list(sys.path))
    buf = io.StringIO()
    try:
        for f in lr.LEARNER_FILES:
            shutil.copyfile(learner if (learner and f == "keyerlearn.py") else os.path.join(HERE, f), os.path.join(d, f))
        with open(os.path.join(d, "recordings.json"), "w") as f:
            json.dump(recordings, f, separators=(",", ":"))
        os.chdir(d)
        sys.argv = ["keyerlearn.py", "recordings.json", "out"]
        sys.path.insert(0, d)
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                runpy.run_path("keyerlearn.py", run_name="__main__")
        except SystemExit as e:
            if e.code not in (None, 0):
                buf.write("\nexit %s" % (e.code,))
        except Exception as e:
            buf.write("\n" + traceback.format_exception_only(type(e), e)[-1].strip())
        out = os.path.join(d, "out")
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "log.txt"), "w") as f:      # learner_result quotes its end when there is no result.json
            f.write(buf.getvalue())
        status, reason, program = lr.learner_result(out)
        description = None
        if os.path.exists(os.path.join(out, "description.md")):
            with open(os.path.join(out, "description.md")) as f:
                description = f.read()
        return status, reason, program, description, buf.getvalue()
    finally:
        os.chdir(saved[0])
        sys.argv = saved[1]
        sys.path[:] = saved[2]
        shutil.rmtree(d, ignore_errors=True)


def learn(spk, learner=None):
    """Run the learner on the speaker's recordings file; what the page shows
    of its answer."""
    t0 = time.time()
    status, reason, program, description, log = run_learner(spk["recordings"], learner)
    words, asm_error = None, None
    if status == "learned":
        try:
            words = len(lr.assemble_text(program, spk["clk_hz"]))
        except (keyerasm.AsmError, ValueError) as e:
            asm_error = str(e)[:300]
    return dict(id=spk["id"], status=status, reason=reason, description=description, blocks=blocks(description),
                program=program if status == "learned" else None, words=words, asm_error=asm_error,
                recordings=len(spk["recordings"]["recordings"]), log=log.strip().splitlines()[-12:],
                seconds=round(time.time() - t0, 2))


# ---------------------------------------------------------------- (c) a new message

def replay(spk, program, seed=None):
    """The speaker's firmware and the learned program, each run from reset
    on one tile with the same new message(s), and learn_rig.twin_compare's
    line: every change within so many cycles, or the first difference."""
    t0 = time.time()
    if seed is None:
        seed = random.SystemRandom().randrange(1 << 32)
    rng = random.Random(int(seed))
    messages = [draw_message(spk, rng) for _ in range(spk["n"])]
    c = case_of(spk, None)
    a = lr.record_quick(c, messages, speaker_words(spk))
    out = dict(id=spk["id"], seed=int(seed), messages=messages, sent=hexs(messages), clk_hz=spk["clk_hz"],
               cycles=spk["cycles"], tolerance=TOL, runs=1, signals=signals(spk, a["edges"], "speaker"))
    try:
        words = lr.assemble_text(program or "", spk["clk_hz"])
    except (keyerasm.AsmError, ValueError) as e:
        out.update(same=False, verdict="the learned program does not assemble: %s" % str(e)[:300])
    else:
        b = lr.record_quick(c, messages, words)
        same, text = lr.twin_compare(c, _Pads(spk, a), _Pads(spk, b), TOL)
        mine = signals(spk, b["edges"], "learned program")
        out.update(same=bool(same), verdict=text, runs=2,
                   signals=[s for pair in zip(out["signals"], mine) for s in pair])
    out["seconds"] = round(time.time() - t0, 2)
    return out


def core(res):
    """What the browser must reproduce exactly: everything but the times
    (the learner's log lines carry seconds)."""
    return {k: v for k, v in res.items() if k not in ("seconds", "log")}


def handle_json(request_json, speaker_json):
    """The page's call. request: {"op": "show"} | {"op": "learn"} |
    {"op": "replay", "program": text, "seed": int or null}; speaker_json:
    the text of learn/<id>.json."""
    req = json.loads(request_json)
    try:
        spk = json.loads(speaker_json)
        if not isinstance(spk, dict) or spk.get("format") != 1:
            raise PlaygroundError("not a speaker file of this playground")
        op = req.get("op")
        if op == "show":
            res = show(spk)
        elif op == "learn":
            res = learn(spk)
        elif op == "replay":
            res = replay(spk, req.get("program"), req.get("seed"))
        else:
            raise PlaygroundError("no such step %r" % (op,))
    except PlaygroundError as err:
        return json.dumps(dict(error=str(err)))
    return json.dumps(res, sort_keys=True)


# ---------------------------------------------------------------- build (command line only)

def stamp(jid):
    """SHA-256 of everything a speaker's file is made from."""
    h = hashlib.sha256()
    c = lr.case(jid)
    paths = [os.path.join(REPO, p) for p in INPUTS] + [
        os.path.join(HERE, "learn_cases", jid + ".py"), os.path.join(HERE, "judges", "test_judge_%s.py" % jid),
        c.FW if os.path.isabs(c.FW) else lr.pj.fw_path(c.FW)]
    for p in paths:
        with open(p, "rb") as f:
            h.update(hashlib.sha256(f.read()).digest())
    return h.hexdigest()


def build_speaker(jid, log=None):
    """learn/<id>.json: the speaker without its case file (firmware, clock,
    pads, the values a message's bytes may take, a run's length) and the
    recordings file the learner is given. Needs the case file and its
    judge, so it runs on the command line."""
    if jid not in SPEAKERS:
        raise PlaygroundError("%r is not one of the playground's speakers (%s)" % (jid, ", ".join(SPEAKERS)))
    c = lr.case(jid)
    rng = random.Random(0)
    lengths = {int(c.cycles([lr.random_message(c, rng) for _ in range(c.N)], c.CLK_HZ)) for _ in range(CHECKS)}
    if len(lengths) != 1:
        raise PlaygroundError("%s: a run's length depends on the message (%d to %d cycles)" % (jid, min(lengths), max(lengths)))
    cycles = lengths.pop()
    if cycles > pg.MAX_CYCLES:
        raise PlaygroundError("%s: a run is %d cycles, past the playground's %d" % (jid, cycles, pg.MAX_CYCLES))
    for _ in range(CHECKS):
        m = [rng.choice(vals) for vals in c.MESSAGE]
        if not c.valid(list(m)):
            raise PlaygroundError("%s: %s is no message; its rule needs the case file" % (jid, bytes(m).hex()))
    corners = [[vals[0] for vals in c.MESSAGE], [vals[-1] for vals in c.MESSAGE]]
    path = c.FW if os.path.isabs(c.FW) else lr.pj.fw_path(c.FW)
    with open(path) as f:
        source = f.read()
    f = lr.recordings_file(c, lr.DEV_R, quick=True, log=log)
    # the kind of each recorded run: the rig leaves out a run that needs more
    # than its windows (LEARN.md 5), so the recorded runs are a subsequence
    lists, recs = [], iter(f["recordings"])
    r = next(recs, None)
    for kind, ms in lr.training_lists(c, lr.DEV_R):
        if r is not None and r["messages"] == [list(m) for m in ms]:
            lists.append((kind, ms))
            r = next(recs, None)
    assert r is None and len(lists) == len(f["recordings"])
    names = {p: n for n, p in c.PINS.items()}
    return dict(format=1, id=jid, title=pg.rates().get(jid, ""), fw=os.path.basename(path), source=source,
                clk_hz=int(c.CLK_HZ), symbols={k: int(v) for k, v in c.SYMBOLS.items()}, tx=list(c.TX),
                names={str(p): names[p] for p in c.TX}, message=[list(vals) for vals in c.MESSAGE],
                not_messages=[m for m in corners if not c.valid(list(m))], n=int(c.N), cycles=cycles,
                kinds=[k for k, _ in lists], recordings=f, stamp=stamp(jid))


def build(dest=pg.SITE, ids=None, log=None):
    """Into dest/learn/: <id>.json for each speaker of ids (None: all of
    SPEAKERS) and index.json, the page's menu: the speakers with a file
    there, in SPEAKERS' order. A speaker whose file is there and fresh
    (stamp) is not recorded again. Build outputs, not committed."""
    d = os.path.join(dest, LEARN_DIR)
    os.makedirs(d, exist_ok=True)
    for jid in (SPEAKERS if ids is None else ids):
        path = os.path.join(d, jid + ".json")
        spk = None
        if os.path.exists(path):
            with open(path) as f:
                try:
                    spk = json.load(f)
                except ValueError:
                    spk = None
            if not spk or spk.get("stamp") != stamp(jid):
                spk = None
        t0 = time.time()
        fresh = spk is not None
        if spk is None:
            spk = build_speaker(jid)
            with open(path, "w") as f:
                json.dump(spk, f, separators=(",", ":"), sort_keys=True)
                f.write("\n")
        if log:
            recs = spk["recordings"]["recordings"]
            log("%-12s %3d recordings, %8d cycles, %s" % (jid, len(recs), sum(r["end"] for r in recs),
                                                         "kept (fresh)" if fresh else "%.0f s" % (time.time() - t0)))
    index = []
    for jid in SPEAKERS:
        if not os.path.exists(os.path.join(d, jid + ".json")):
            continue
        spk = load_speaker(jid, dest)
        recs = spk["recordings"]["recordings"]
        index.append(dict(id=jid, title=spk["title"], runs=len(recs), recorded_cycles=sum(r["end"] for r in recs),
                          run_cycles=spk["cycles"], clk_hz=spk["clk_hz"], message_bytes=len(spk["message"]), n=spk["n"]))
    with open(os.path.join(d, "index.json"), "w") as f:
        json.dump(index, f, indent=1, sort_keys=True)
        f.write("\n")
    return index


def load_speaker(jid, dest=pg.SITE):
    """The built speaker file, or (not built yet) the same made now."""
    path = os.path.join(dest, LEARN_DIR, jid + ".json")
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return json.loads(json.dumps(build_speaker(jid)))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    b = sub.add_parser("build")
    b.add_argument("id", nargs="*")
    b.add_argument("-o", default=pg.SITE, help="the site's playground directory")
    r = sub.add_parser("run")
    r.add_argument("id")
    r.add_argument("--seed", type=int, default=None)
    r.add_argument("-o", default=pg.SITE, help="the site's playground directory, for a built speaker file")
    r.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "list":
            for jid in SPEAKERS:
                print(jid)
            return 0
        if a.cmd == "build":
            build(a.o, a.id or None, log=print)
            return 0
        spk = load_speaker(a.id, a.o)
        s, le = show(spk), learn(spk)
        rp = replay(spk, le["program"], a.seed) if le["status"] == "learned" else None
    except PlaygroundError as err:
        print("error: %s" % err)
        return 2
    if a.json:
        print(json.dumps(dict(show=s, learn=core(le), replay=core(rp) if rp else None), sort_keys=True))
        return 0
    print("%s: %d recordings of %d cycle(s) at %g MHz in all; the first: %s" % (
        s["id"], s["runs"], s["recorded_cycles"], s["clk_hz"] / 1e6, s["recordings"][0]["sent"]))
    print("the learner %s in %.1f s%s" % (le["status"], le["seconds"], (": " + le["reason"]) if le["reason"] else ""))
    if le["description"]:
        print(le["description"].rstrip())
    if rp:
        print("a new message, %s (seed %d): %s" % (rp["sent"], rp["seed"], rp["verdict"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
