#!/usr/bin/env python3
"""Learning by listening on the bench (docs/LEARN_BENCH.md): the Analog
Discovery plays a signal Keyer has no program for, Keyer records it, the
learner writes the program, Keyer speaks it back and sigrok reads it.

    python3 tools/bench_learn.py plan                                    the messages to play, and the AD3's send list
    python3 tools/bench_learn.py --serial PORT --clock 50e6 record       one capture a message, labelled
    python3 tools/bench_learn.py learn [--lead-in]                       the learner, apart, on the recordings
    python3 tools/bench_learn.py --serial PORT --clock 50e6 speak --ad3  the learned program sends fresh messages
    python3 tools/bench_learn.py compare captures/wf/learn_speak.csv     sigrok on the AD3's recording of them
    python3 tools/bench_learn.py compare --heard                         sigrok on Keyer's own capture of them
    python3 tools/bench_learn.py model                                   all of it on the golden model

Every step keeps its files in one directory (--dir, default
captures/learn): plan.json, send_list.txt, patterns/, recordings.json,
out/ (the learner's description.md, program.s, result.json), spoken.json.

Needs the three-tile build (BENCH 8.0) and BENCH 8.1's wiring, nothing
moved. The pins:

    AD3 DIO 14 (and DIO 15) -> ui4 (and ui5)   the AD3 plays; these FPGA pins are inputs
    tile 0's capture engine, group 3           records ui4 (ui5), triggered by the line's first change
    tile 2                                     runs the learned program on uo5 (uo6)
    uo5 -> AD3 DIO 6 (uo6 -> DIO 7)            the AD3 records the reply
    uo5 -> ui7, 8.1's jumper                   tile 0 records the reply too (`compare --heard`)

record: the tool leads and the AD3 follows. For each planned message the
tool reads the line's level, arms tile 0's capture engine to trigger when
the line leaves that level, prints the bytes to send and waits. The
capture ends when its 511 entries are full (42 ms at 50 MHz: an idle line
writes one entry every 4095 cycles) or after --window. A message that
never comes is asked for again after --timeout; a capture with fewer than
two changes, or one that did not see the line go quiet, is thrown away and
the same message is asked for again. So a missed send cannot shift the
labels: the label is the message the tool asked for when the capture
triggered. A send made twice can: the second is taken for the next
message (--drop). Ctrl-C keeps what is recorded; the next `record` goes on
from there, and `--drop K` first throws away the last K (a wrong send).

The recordings file is the learner's (docs/LEARN.md 5) with two bench
conventions: "origin": "trigger" (cycle 0 of a recording is the line's
first change; the time before it is not known), and the channel's pad is
the pad to speak on (uo5 = 21), not the pad listened on (ui4). The learner
is told nothing else: no name, no rate, no frame.

learn: tools/learn_rig.py's learn(), the learner as a separate process
that sees the recordings file and the chip's tools only. --lead-in is a
stopgap for a learner that does not bring the pad to the line's starting
level itself (lead_in() below).

speak: one start from reset. The chip is reset, the program loaded on
tile 2 and the fresh messages put into thread 0's inbox. With --ad3 the
AD3's recording is started only now (tools/wf_capture.sh, as
tools/bench_catalogue.py starts it), so that it does not hold the reset's
own fall of uo5. Then tile 0's capture engine is armed on ui7 and the
program is started in the same round trip of the serial link. The
messages are random, from the operating system's generator unless --seed
is given, and none is a message that was played in the recordings.
--wrong is LEARN.md 8's control: the program with one instruction added.

compare: sigrok's own decoder (the pinned commit, tools/proto_judge.py)
with the settings of the signal that was played, which the learner never
saw. PASS needs every fresh message read back, in order, with no parity or
frame error and nothing else on the line.

model: the same functions on the Keyer-N golden model (three tiles, as
the FPGA build) with a line model as the AD3: a source on its own clock
(a bit is not a whole number of chip cycles; --jitter moves each edge by
up to that many cycles), 8.1's jumper, and a sampler standing for the
AD3's Logic recording, written as a CSV in the form WaveForms exports.
tools/test_bench_learn.py runs the commands above on that model, on the
port model:learn.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import hashlib
import json
import os
import random
import sys
import time
import types

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import keyerhost as kh  # noqa: E402

CLOCK_HZ = 50_000_000             # the Tang Primer build (BENCH 8.0)
LISTENER, SPEAKER = 0, 2          # tile 0 listens (it runs nothing), tile 2 speaks
GROUP = 3                         # ui4..ui7 are pins 12..15: capture group 3
CAP_LEN = 511                     # entries in tile 0's memory (docs/CAPTURE.md)
IDLE_DELTA = 4095                 # an idle entry's delta
HEAR_BIT = 3                      # ui7, where 8.1's jumper brings uo5
SPEAK_WORDS = 256                 # the program must fit the chip's small tile (LEARN.md 12, item 4)
DEFAULT_DIR = os.path.join(HERE, "..", "captures", "learn")
WORKSPACE = os.path.join(HERE, "wf", "keyer_catalogue.dwf3work")     # all sixteen DIO lines (BENCH 7.2)
AD3_NAME = "learn_speak"          # captures/wf/learn_speak.csv
N_RANDOM, N_RUNS, RUN_LEN = 8, 2, 3
N_FRESH = 6
LEAD_IN = 4096                    # cycles between the pad's rise to the idle level and the send (learn --lead-in)

# One line of the signal a tile hears and answers: the FPGA input the AD3
# plays into, the AD3 line that plays, the pad the learned program drives,
# the AD3 line that records it (BENCH 7.1's and 8.1's tables).
LINES = [dict(ui=4, play_dio=14, pad=21, rec_dio=6),
         dict(ui=5, play_dio=15, pad=22, rec_dio=7)]


# ---------------------------------------------------------------- the signals the AD3 plays

class Serial:
    """An asynchronous serial line: idle high, a low start bit, `data_bits`
    least significant first, a parity bit, `stop` high stop bits. A message
    is `nbytes` such characters back to back, and messages in one run
    follow each other with no gap."""

    kind = "uart"

    def __init__(self, name, baud, data_bits, parity, stop, nbytes):
        self.name, self.baud, self.data_bits, self.parity, self.stop, self.nbytes = \
            name, baud, data_bits, parity, stop, nbytes
        self.lines = LINES[:1]
        self.values = range(1 << data_bits)

    def title(self):
        return "asynchronous serial, %d data bits, %s parity, %d stop bits, %g baud; %d characters a message" % (
            self.data_bits, self.parity, self.stop, self.baud, self.nbytes)

    def bits(self, messages):
        out = []
        for m in messages:
            for b in m:
                d = [(b >> k) & 1 for k in range(self.data_bits)]
                p = sum(d) & 1 if self.parity == "even" else 1 - (sum(d) & 1)
                out += [0] + d + [p] + [1] * self.stop
        return out

    def wave(self, messages):
        """What the source puts on its lines: dict(idle=[level a line],
        edges=[[(seconds, level), ...] a line], seconds)."""
        e, last = [], 1
        bits = self.bits(messages)
        for k, b in enumerate(bits):
            if b != last:
                e.append((k / self.baud, b))
                last = b
        return dict(idle=[1], edges=[e], seconds=len(bits) / self.baud)

    def unit_seconds(self):
        return 1.0 / self.baud

    def stack(self, names):
        """sigrok's decoder for this signal on the VCD signal names[0]."""
        return ["uart:rx=%s:baudrate=%d:data_bits=%d:parity=%s:stop_bits=%.1f" % (
            names[0], int(round(self.baud)), self.data_bits, self.parity, float(self.stop))]

    def read(self, anns):
        """(the characters sigrok read, problems) from its annotations."""
        data, problems = [], []
        for a in anns:
            row, text = a.row.lower(), a.text
            if "warning" in row or "break" in row or "error" in text.lower():
                problems.append("%s at %.0f us" % (text, a.start / 1000.0))
            elif row == "rx-data-vals" or row == "rx data":
                try:
                    data.append(int(text, 16))
                except ValueError:
                    pass                         # "Start bit", "Parity bit", "Stop bit"
        return data, problems

    def to_send(self, messages):
        """One recording's text for the Protocol instrument's TX box."""
        return " ".join("0x%02X" % b for m in messages for b in m)

    def waveforms(self):
        return ["Protocol > UART: TX = DIO %d, Rate = %g, Bits = %d, Parity = %s, Stop = %d, "
                "Polarity = Standard, TXFormat = number, Ending = nothing" % (
                    self.lines[0]["play_dio"], self.baud, self.data_bits, self.parity.capitalize(), self.stop)]


def signal(name, baud=None):
    """The signal `name`; `baud` replaces its rate (the model's quick runs)."""
    if name == "serial7e2":
        return Serial(name, baud or 12345, 7, "even", 2, 2)
    raise ValueError("no signal %r (have: serial7e2)" % name)


def signal_of(d):
    return signal(d["signal"], d.get("baud"))


# ---------------------------------------------------------------- plan

def _case(sig):
    """The signal's message shape as tools/learn_rig.py's message helpers
    take a case file."""
    return types.SimpleNamespace(ID=sig.name, MESSAGE=[sorted(sig.values)] * sig.nbytes, valid=lambda m: True)


def make_plan(sig, seed="bench", n_random=N_RANDOM, n_runs=N_RUNS, run_len=RUN_LEN):
    """LEARN.md 5's rule with counts a person can send by hand: one random
    message, every one-bit change of it that is a message, `n_random` more
    random messages (LEARN.md: 16), `n_runs` runs of `run_len` messages
    back to back (LEARN.md: 4 runs)."""
    import learn_rig as lr
    c = _case(sig)
    rng = random.Random(hashlib.sha256(("keyer-learn-bench|%s|%s" % (seed, sig.name)).encode("ascii")).hexdigest())
    base = lr.random_message(c, rng)
    items = [dict(kind="base", messages=[base])]
    items += [dict(kind="flip", messages=[m]) for m in lr.flips(c, base)]
    items += [dict(kind="random", messages=[lr.random_message(c, rng)]) for _ in range(n_random)]
    items += [dict(kind="run", messages=[lr.random_message(c, rng) for _ in range(run_len)]) for _ in range(n_runs)]
    return dict(signal=sig.name, baud=sig.baud, seed=str(seed), message_bytes=sig.nbytes, items=items)


def send_list(sig, plan):
    lines = ["# %s" % sig.title(), "# " + "; ".join(sig.waveforms()),
             "# one line a recording, in the order `record` asks for them: number, kind, what to send"]
    for n, it in enumerate(plan["items"], 1):
        lines.append("%2d  %-6s  %s" % (n, it["kind"], sig.to_send(it["messages"])))
    return "\n".join(lines) + "\n"


def pattern_file(sig, messages, lead=4, tail=8):
    """One recording as samples for a pattern generator: one line a sample,
    one column a line, at one sample a unit. Not known to load into
    WaveForms Patterns as it is (docs/LEARN_BENCH.md, to check at the
    bench)."""
    w = sig.wave(messages)
    unit = sig.unit_seconds()
    n = int(round(w["seconds"] / unit))
    cols = []
    for idle, e in zip(w["idle"], w["edges"]):
        col, lvl, k = [], idle, 0
        for s in range(n):
            while k < len(e) and e[k][0] <= (s + 0.5) * unit:
                lvl = e[k][1]
                k += 1
            col.append(lvl)
        cols.append([idle] * lead + col + [idle] * tail)
    head = "# %s; sample rate %g Hz; columns: %s\n" % (
        sig.title(), 1.0 / unit, ", ".join("DIO %d" % ln["play_dio"] for ln in sig.lines))
    return head + "".join(",".join(str(c[s]) for c in cols) + "\n" for s in range(len(cols[0])))


def write_plan(d, sig, plan):
    os.makedirs(os.path.join(d, "patterns"), exist_ok=True)
    with open(os.path.join(d, "plan.json"), "w") as f:
        json.dump(plan, f, indent=1)
    with open(os.path.join(d, "send_list.txt"), "w") as f:
        f.write(send_list(sig, plan))
    for n, it in enumerate(plan["items"], 1):
        with open(os.path.join(d, "patterns", "rec_%02d.csv" % n), "w") as f:
            f.write(pattern_file(sig, it["messages"]))


def _load(d, name):
    with open(os.path.join(d, name)) as f:
        return json.load(f)


# ---------------------------------------------------------------- record

def _route(n_lines):
    """The capture group's bits as tools/learn_rig.py's channel_edges()
    takes a route: line k is ui(4 + k), bit k of group 3."""
    return dict(chan=[dict(pad=LINES[k]["pad"], bit=LINES[k]["ui"] - 4, extra=0) for k in range(n_lines)])


def recording(entries, idle, messages, n_lines):
    """One triggered capture as a recording of LEARN.md 5: cycle 0 is the
    trigger (the first change), each line's list starts with its level
    before it. `end` is the cycle of the last entry: how long the line was
    watched."""
    import learn_rig as lr
    t, absolute = 0, []
    for d, v in entries:
        t += d
        absolute.append((t, v))
    edges = lr.channel_edges(lr.join([absolute]), _route(n_lines))
    for k, e in enumerate(edges):
        lvl = (idle >> k) & 1
        if e[0][1] != lvl:
            e.insert(0, [-1, lvl])
    return dict(messages=[list(m) for m in messages], end=t, complete=True,
                windows=[dict(armed=0, entries=[list(x) for x in entries])], edges=edges)


def problem(entries, status):
    """Why a capture is not a recording of one send, or None."""
    if status["overflow"]:
        return "the capture overflowed (changes closer together than the engine can store)"
    changes = sum(1 for i, e in enumerate(entries) if i == 0 or e[1] != entries[i - 1][1])
    if changes < 2:
        return "only %d change: the line was switched, not a message" % changes
    last, before = entries[-1], entries[-2]
    if not (last[0] == IDLE_DELTA and last[1] == before[1]):       # no idle entry at the end: no quiet was seen
        return ("the capture ended while the line was still changing (%d entries): the send is longer than "
                "the capture holds, or --window is too short" % len(entries))
    return None


async def listen(fe, lis, mask, tbit, prompt, window, timeout, poll):
    """Arm on the line's first change, call prompt(attempt) and wait for the
    capture. Returns (the level before, the entries, the status)."""
    attempt = 0
    while True:
        idle = ((await lis.pins())[1] >> 4) & mask
        await lis.capture_config(GROUP, mask, ~idle & tbit, tbit, base=0, length=CAP_LEN)
        await lis.capture_arm()
        prompt(attempt)
        waited = 0
        while True:
            st = await lis.cr_status()
            if st["triggered"] or st["capture_done"]:
                break
            if waited >= timeout:
                break
            await fe.t.idle(poll)
            waited += poll
        if not (st["triggered"] or st["capture_done"]):
            await lis.capture_disarm()
            attempt += 1
            continue
        waited = 0
        while waited < window and not (await lis.cr_status())["capture_done"]:
            await fe.t.idle(poll)
            waited += poll
        await lis.capture_disarm()
        st = await lis.cr_status()
        return idle, await lis.capture_read(0), st


async def record(fe, lis, sig, items, clk, prompt, recs=None, window=None, timeout=None, poll=None, log=print):
    """One recording an item of the plan, appended to `recs` (which may
    hold the first ones already). prompt(n, item, attempt, why) tells the
    AD3's operator what to send. window, timeout and poll are in cycles;
    window may be a function of the item."""
    recs = [] if recs is None else recs
    n_lines = len(sig.lines)
    mask = (1 << n_lines) - 1
    window = int(0.05 * clk) if window is None else window
    timeout = 60 * clk if timeout is None else timeout
    poll = clk // 50 if poll is None else poll
    await fe.reset()                        # OWN, PASS and LOOP at their reset values: the tiles read the ui pads
    await lis.stop()
    for n in range(len(recs), len(items)):
        it, why = items[n], ""
        while True:
            idle, entries, st = await listen(
                fe, lis, mask, 1, lambda a: prompt(n, it, a, why), window(it) if callable(window) else window,
                timeout, poll)
            why = problem(entries, st)
            if why is None:
                break
            log("  not kept: %s" % why)
        r = recording(entries, idle, it["messages"], n_lines)
        recs.append(r)
        last = max(e[-1][0] for e in r["edges"])
        log("  recorded %2d of %d (%s): %d changes in %.1f us, %d entries" % (
            n + 1, len(items), it["kind"], sum(len(e) - 1 for e in r["edges"]), last * 1e6 / clk, len(entries)))
    return recs


def recordings_file(sig, clk, recs):
    """The file the learner is given (LEARN.md 5): no name, no rate, no
    frame. The channel's pad is the pad the program is to speak on."""
    return dict(format=1, case=0, origin="trigger", clock_hz=int(clk), pullups_on_uio=True,
                listener=dict(entries=CAP_LEN, delta_bits=12, max_windows=1),
                channels=[dict(pad=ln["pad"]) for ln in sig.lines],
                message_bytes=sig.nbytes, recordings=recs)


def ideal_recording(sig, messages, clk, rng, jitter=0):
    """The recording the capture engine makes of one send, computed without
    the chip (ModelBench.play's rule: the source's own clock, a random
    phase, whole cycles, each edge moved by up to `jitter` cycles). For
    trying a learner on bench-like recordings at rates the model is too
    slow for; tools/test_bench_learn.py checks it against the model."""
    w = sig.wave(messages)
    t0 = rng.random()
    edges = []
    for idle, e in zip(w["idle"], w["edges"]):
        edges.append([[int(t0 + s * clk) + (rng.randint(-jitter, jitter) if jitter else 0), v] for s, v in e])
    z = min(e[0][0] for e in edges if e)
    last = max(e[-1][0] for e in edges if e) - z
    out = []
    for idle, e in zip(w["idle"], edges):
        e = [[t - z, v] for t, v in e]
        out.append(([[-1, idle]] if e and e[0][0] == 0 else [[0, idle]]) + e)
    return dict(messages=[list(m) for m in messages], end=last + IDLE_DELTA, complete=True, windows=[], edges=out)


# ---------------------------------------------------------------- learn

def lead_in(f):
    """A stopgap for a learner that does not bring a pad to the line's
    starting level itself: the recordings file rewritten as the pad would
    have to behave from reset. Each line starts low (a push-pull pad out
    of reset), goes to the level recorded before the first change at cycle
    0, and the recorded changes follow LEAD_IN cycles later. No "origin":
    it now reads as a recording from the start. The LEAD_IN cycles are the
    tool's, not the source's."""
    g = json.loads(json.dumps(f))
    g.pop("origin", None)
    for r in g["recordings"]:
        r["end"] += LEAD_IN
        r["windows"] = []
        for k, e in enumerate(r["edges"]):
            start = e[0][1]
            body = [[t + LEAD_IN, v] for t, v in e[1:]]
            r["edges"][k] = [[-1, 0]] + ([[0, 1]] if start else []) + body
    return g


def learn(d, lead=False, log=print):
    """The learner, apart (tools/learn_rig.py learn()), on <d>/recordings.json,
    or with `lead` on its lead_in() form. Returns its result with `words`,
    the size of its program."""
    import learn_rig as lr
    out = os.path.join(d, "out")
    for name in ("program.s", "description.md"):
        if os.path.exists(os.path.join(out, name)):
            os.remove(os.path.join(out, name))
    path = os.path.join(d, "recordings.json")
    if lead:
        path = os.path.join(d, "recordings_leadin.json")
        with open(path, "w") as f:
            json.dump(lead_in(_load(d, "recordings.json")), f, separators=(",", ":"))
    res = lr.learn(path, out)
    res["words"] = 0
    if res["status"] == "learned":
        try:
            res["words"] = len(lr.assemble_text(res["program"], _load(d, "recordings.json")["clock_hz"], SPEAK_WORDS))
        except Exception as e:
            res["status"], res["reason"] = "crashed", "the program does not assemble: %s" % str(e)[:300]
    if res["description"]:
        log(res["description"].rstrip())
    log("learner: %s in %.0f s%s%s" % (res["status"], res["seconds"],
                                       (", %d words" % res["words"]) if res["words"] else "",
                                       (": " + res["reason"]) if res["reason"] else ""))
    return res


# ---------------------------------------------------------------- speak

def fresh_messages(sig, count, played, seed=None):
    """`count` random messages, none of them one that was played."""
    import learn_rig as lr
    rng = random.Random(seed) if seed is not None else random.SystemRandom()
    c, out = _case(sig), []
    seen = {tuple(m) for m in played}
    while len(out) < count:
        m = lr.random_message(c, rng)
        if tuple(m) not in seen:
            seen.add(tuple(m))
            out.append(m)
    return out


async def speak(fe, lis, spk, words, sig, messages, clk, cycles, hear=True, poll=None, ready=None, log=print):
    """Tile 2 runs `words` from reset with the messages in thread 0's inbox
    and owns the speaking pads. `cycles`: how long to let it speak. With
    `hear`, tile 0's capture engine records ui7 (uo5 through the jumper)
    from just before the start. ready(), if given, is called when the chip
    is reset and loaded and the pads are low, before the start: the AD3's
    recording begins there, so that it never holds the reset's own fall
    of a pad a run before left high (a decoder would read that fall as a
    start bit). The program is stopped at the end, not reset: the pads
    stay as it left them. Returns dict(heard, left): the capture's edges
    of the first line as [(cycle, level)] and its end (None without
    `hear`), and the bytes still in the inbox at the end."""
    import learn_rig as lr
    poll = clk // 50 if poll is None else poll
    await fe.reset()
    for h in (lis, spk):
        await h.stop()
    own = [0] * kh.OWN_BYTES
    for ln in sig.lines:
        own[lr.own_index(ln["pad"])] = 1 << SPEAKER
    await fe.own(own)
    await spk.load_program(list(words))
    data = [b for m in messages for b in m]
    await spk.push(0, data[:kh.FIFO_DEPTH])
    if ready is not None:
        ready()
    if hear:
        await lis.capture_config(GROUP, 1 << HEAR_BIT, 0, 0, base=0, length=CAP_LEN)
        # armed and started in one round trip of the link: an armed engine
        # writes an idle entry every 4095 cycles
        await fe.batch([("w", kh.R_CORESEL, [1 << LISTENER]), ("w", kh.R_CR_CTRL, [kh.CR_ARM]),
                        ("w", kh.R_CORESEL, [1 << SPEAKER]), ("w", kh.R_CTRL, [1])])
    else:
        await spk.run(1)
    if len(data) > kh.FIFO_DEPTH:
        await spk.push(0, data[kh.FIFO_DEPTH:])
    waited = 0
    while waited < cycles:
        await fe.t.idle(poll)
        waited += poll
    left = (await spk.levels())[0]
    res = dict(heard=None, end=None, left=left)
    if hear:
        await lis.capture_disarm()
        st = await lis.cr_status()
        await spk.stop()
        entries = await lis.capture_read(0)
        t, absolute = 0, []
        for d, v in entries:
            t += d
            absolute.append((t, (v >> HEAR_BIT) & 1))
        res["heard"] = [list(x) for x in lr.join([absolute])]
        res["end"] = t
        # cut short: an overflow, or full with the line still changing in the last four entries
        res["heard_cut"] = bool(st["overflow"]) or (len(entries) >= CAP_LEN and res["heard"][-1][0] > absolute[-4][0])
        log("  tile 0 heard %d changes on ui7 in %d entries%s" % (
            len(res["heard"]) - 1, len(entries), " (cut short: the capture filled)" if res["heard_cut"] else ""))
    else:
        await spk.stop()
    if left:
        log("  %d bytes were still in the inbox: the program did not take every message" % left)
    return res


def speak_cycles(recs, n_messages):
    """How long to let the program speak `n_messages`: the longest recorded
    send for each and a quarter more, a start, and an idle entry's quiet."""
    per = max(max(e[-1][0] for e in r["edges"]) / len(r["messages"]) for r in recs)
    return int(1.25 * per * (n_messages + 1)) + 2 * LEAD_IN + IDLE_DELTA


# ---------------------------------------------------------------- compare

def judge(sig, messages, edges_ns, t_end_ns):
    """sigrok's decoder on the lines' edges ({line number: [(ns, level)]}):
    (passed, lines to print)."""
    import tempfile
    import ad3_capture
    import proto_judge as pj
    if not pj.sigrok_ready():
        return False, ["FAIL: sigrok-cli or the pinned decoders (%s) are missing" % pj.DECODERS]
    names = {k: "l%d" % k for k in edges_ns}
    with tempfile.TemporaryDirectory() as d:
        vcd = os.path.join(d, "spoken.vcd")
        ad3_capture.write_vcd(vcd, int(t_end_ns), edges_ns, names=names)
        try:
            got, problems = sig.read(pj.decode(vcd, sig.stack([names[k] for k in sorted(names)])))
        except pj.SigrokError as e:
            return False, ["FAIL: sigrok: %s" % str(e)[-300:]]
    n = sig.nbytes
    read = [got[i:i + n] for i in range(0, len(got), n)]
    lines, ok = [], not problems
    for k, m in enumerate(messages):
        r = read[k] if k < len(read) else []
        same = r == list(m)
        ok &= same
        lines.append("message %d: sent %s, sigrok read %s: %s" % (
            k + 1, bytes(m).hex(" ").upper(), bytes(r).hex(" ").upper() or "nothing", "PASS" if same else "FAIL"))
    if len(read) > len(messages):
        ok = False
        lines.append("FAIL: sigrok read %d characters more than were sent: %s" % (
            len(got) - n * len(messages), bytes(got[n * len(messages):]).hex(" ").upper()))
    for p in problems[:5]:
        lines.append("FAIL: sigrok reports %s" % p)
    lines.append("%s: sigrok (%s) read %d of %d fresh messages" % (
        "PASS" if ok else "FAIL", sig.stack(["line"])[0].split(":")[0],
        sum(1 for k, m in enumerate(messages) if k < len(read) and read[k] == list(m)), len(messages)))
    return ok, lines


def compare(d, csv=None, heard=False):
    """<d>/spoken.json's messages against the AD3's recording `csv` of the
    speaking lines, or (heard) against tile 0's own capture."""
    import ad3_capture
    sp = _load(d, "spoken.json")
    sig = signal_of(sp)
    if heard:
        if not sp.get("heard"):
            return False, ["FAIL: spoken.json holds no capture by tile 0 (speak was run with --no-hear)"]
        ns = 1e9 / sp["clock_hz"]
        edges = {0: [(int(round(max(t, 0) * ns)), v) for t, v in sp["heard"]]}
        ok, lines = judge(sig, sp["messages"], edges, int(sp["end"] * ns) + 1)
        if sp.get("heard_cut"):
            ok = False
            lines.append("FAIL: tile 0's capture filled before the program had finished")
        return ok, lines
    t_end, sigs = ad3_capture.read_capture(csv)
    edges = {k: ad3_capture.signal(sigs, ln["rec_dio"]) for k, ln in enumerate(sig.lines)}
    return judge(sig, sp["messages"], edges, t_end)


# ---------------------------------------------------------------- the bench on the golden model

class ModelBench:
    """The three-tile chip with the bench around it: the AD3 as a source on
    its own clock on ui4 (ui5), 8.1's jumper from uo5 to ui7, and the
    AD3's Logic as a sampler of the speaking pads."""

    def __init__(self, clk=CLOCK_HZ, jitter=0, seed=1):
        from keyersim_n import KeyerN, ModelTransport
        self.clk, self.jitter = int(clk), int(jitter)
        self.rng = random.Random(seed)
        self.k = KeyerN(3)                       # every tile 512 words, as the FPGA build (MEM512 default)
        self.k.ext_uio = 0xFF
        self.t = ModelTransport(self.k, on_cycle=self.on_cycle)
        self.t.clock_hz = self.clk
        self.tick = 0                            # the bench's own count of cycles: a chip reset does not restart it
        self.sched = []                          # (tick, ui bit, level), sorted
        self.seen = 0
        self.pads = {ln["pad"]: [(0, 0)] for ln in LINES}

    def hosts(self, poll_limit=100000):
        return (kh.KeyerHost(self.t, poll_limit=poll_limit), kh.KeyerHost(self.t, core=LISTENER, poll_limit=poll_limit),
                kh.KeyerHost(self.t, core=SPEAKER, poll_limit=poll_limit))

    def drive(self, sig, after=0):
        """The AD3 starts driving its lines at their idle levels (before
        that they sit at the board's pull-downs)."""
        for ln, lvl in zip(sig.lines, sig.wave([])["idle"]):
            if after:
                self.sched.append((self.tick + after, ln["ui"], lvl))
            else:
                self._set(ln["ui"], lvl)
        self.sched.sort()

    def _set(self, bit, v):
        self.k.ext_ui = (self.k.ext_ui & ~(1 << bit) & 0xFF) | ((v & 1) << bit)

    def play(self, sig, messages, after):
        """The AD3 sends: every edge at its own time on the AD3's clock,
        seen by the chip in whole cycles from a random phase, moved by up
        to `jitter` cycles."""
        w = sig.wave(messages)
        t0 = self.tick + after + self.rng.random()
        for ln, e in zip(sig.lines, w["edges"]):
            for s, v in e:
                j = self.rng.randint(-self.jitter, self.jitter) if self.jitter else 0
                self.sched.append((int(t0 + s * self.clk) + j, ln["ui"], v))
        self.sched.sort()
        return int(w["seconds"] * self.clk) + after

    def on_cycle(self, m):
        c = self.tick
        self.tick = c + 1
        while self.sched and self.sched[0][0] <= c:
            _, bit, v = self.sched.pop(0)
            self._set(bit, v)
        ev = m.pad_events
        if len(ev) != self.seen:                 # the pads changed (or a reset): the jumper and the sampler follow
            self.seen = len(ev)
            uo = ev[-1][1] if ev else m.pad_uo
            self._set(7, (uo >> 5) & 1)
            for pad, e in self.pads.items():
                v = (uo >> (pad - 16)) & 1
                if e[-1][1] != v:
                    e.append((c, v))

    def csv(self, path, sig, rate, c0=0, c1=None):
        """The speaking pads from cycle c0 to c1, sampled at `rate` Hz, as a
        CSV in the form WaveForms' Logic exports (tools/ad3_capture.py
        reads it): comment lines, a header, a time column, a column a line."""
        c1 = self.tick if c1 is None else c1
        cols = [(ln["rec_dio"], self.pads[ln["pad"]]) for ln in sig.lines]
        with open(path, "w") as f:
            f.write("#Digilent WaveForms Logic Analyzer Acquisition (the golden model's stand-in)\n")
            f.write("Time (s)," + ",".join("DIO %d" % d for d, _ in cols) + "\n")
            idx = [0] * len(cols)
            n = int((c1 - c0) * rate / self.clk)
            for s in range(n):
                c = c0 + s * self.clk / rate
                row = []
                for k, (_, e) in enumerate(cols):
                    while idx[k] + 1 < len(e) and e[idx[k] + 1][0] <= c:
                        idx[k] += 1
                    row.append(e[idx[k]][1])
                f.write("%.9f,%s\n" % (s / rate, ",".join(map(str, row))))
        return path


def model_record(mb, sig, plan, miss=(), log=print):
    """The record step on the model: the stand-in for the AD3's operator
    plays each message when asked, except the first ask of the items in
    `miss`."""
    fe, lis, _ = mb.hosts()
    mb.drive(sig)
    unit = sig.unit_seconds() * mb.clk
    longest = max(sig.wave(it["messages"])["seconds"] for it in plan["items"]) * mb.clk
    asked = []

    def prompt(n, it, attempt, why):
        asked.append((n, attempt))
        if n in miss and attempt == 0:
            return
        mb.play(sig, it["messages"], after=int(3 * unit) + 800)

    def window(it):                              # the send, then one idle entry of quiet
        return int(sig.wave(it["messages"])["seconds"] * mb.clk + 6 * unit) + IDLE_DELTA + 300

    return kh.run_sync(record(fe, lis, sig, plan["items"], mb.clk, prompt, window=window,
                              timeout=int(longest + 20 * unit + 12000), poll=600, log=log)), asked


def model_speak(mb, sig, words, messages, recs, rate=None, csv=None, log=print):
    """The speak step on the model; the sampler's CSV if `csv` is given.
    The sampler takes as many samples a bit as the AD3 at 1 MS/s takes of
    the bench signal's bit."""
    fe, lis, spk = mb.hosts()
    c0 = []
    res = kh.run_sync(speak(fe, lis, spk, words, sig, messages, mb.clk,
                            speak_cycles(recs, len(messages)), poll=2000, ready=lambda: c0.append(mb.tick), log=log))
    if csv:
        rate = rate or 1e6 * sig.baud / signal(sig.name).baud
        mb.csv(csv, sig, rate, c0[0])
    return res


def write_spoken(d, sig, clk, messages, res):
    with open(os.path.join(d, "spoken.json"), "w") as f:
        json.dump(dict(signal=sig.name, baud=sig.baud, clock_hz=int(clk), messages=messages,
                       heard=res["heard"], end=res["end"], heard_cut=res.get("heard_cut", False),
                       left=res["left"]), f)


def run_model(d, sig, jitter=0, seed=1, n_random=N_RANDOM, n_runs=N_RUNS, count=N_FRESH, miss=(), lead=None,
              log=print):
    """Every step on the golden model, files in `d`. lead: the learn
    step's --lead-in; None tries without and, if the learner declines,
    with. Returns dict(learner, lead, csv=(passed, lines), heard=(passed,
    lines))."""
    import learn_rig as lr
    os.makedirs(d, exist_ok=True)
    plan = make_plan(sig, seed, n_random, n_runs)
    write_plan(d, sig, plan)
    log("plan: %d recordings of %s" % (len(plan["items"]), sig.title()))
    mb = ModelBench(jitter=jitter, seed=seed)
    recs, _ = model_record(mb, sig, plan, miss=miss, log=log)
    with open(os.path.join(d, "recordings.json"), "w") as f:
        json.dump(recordings_file(sig, mb.clk, recs), f, separators=(",", ":"))
    res = learn(d, lead=bool(lead), log=log)
    if res["status"] != "learned" and lead is None:
        log("learn again with --lead-in (the pad's start written into the recordings):")
        res, lead = learn(d, lead=True, log=log), True
    out = dict(learner=res, lead=bool(lead), csv=None, heard=None)
    if res["status"] != "learned":
        return out
    words = lr.assemble_text(res["program"], mb.clk, SPEAK_WORDS)
    messages = fresh_messages(sig, count, [m for it in plan["items"] for m in it["messages"]], seed)
    sp = model_speak(mb, sig, words, messages, recs, csv=os.path.join(d, "model_speak.csv"), log=log)
    write_spoken(d, sig, mb.clk, messages, sp)
    out["csv"] = compare(d, os.path.join(d, "model_speak.csv"))
    out["heard"] = compare(d, heard=True)
    return out


# ---------------------------------------------------------------- command line

def start_ad3(name, seconds, rate):
    """The AD3's Logic recording of all sixteen lines, started as
    tools/bench_catalogue.py starts it: tools/wf_capture.sh with the
    catalogue's workspace (BENCH 7.2). Returns the process; the export is
    captures/wf/<name>.csv."""
    import subprocess
    root = os.path.dirname(HERE)
    env = dict(os.environ, KEYER_WF_WORKSPACE=os.environ.get("KEYER_WF_WORKSPACE", WORKSPACE))
    return subprocess.Popen(["bash", os.path.join(HERE, "wf_capture.sh"), name, "%g" % seconds, str(int(rate))],
                            cwd=root, env=env)


def main(argv=None, operator=None, ad3=None):
    """operator(k, item, attempt, why): called with every `record` prompt
    (the rehearsal's stand-in for the person at the AD3). ad3(name,
    seconds, rate): replaces start_ad3 (the rehearsal's sampler)."""
    ap = argparse.ArgumentParser(description="Learning by listening on the bench (docs/LEARN_BENCH.md).")
    ap.add_argument("--serial", help="the Dock's serial port")
    ap.add_argument("--clock", type=float, default=CLOCK_HZ, help="the chip's clock, Hz (the Tang Primer build: 50e6)")
    ap.add_argument("--dir", default=DEFAULT_DIR, help="where the steps keep their files (default captures/learn)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="the messages to play and the AD3's send list")
    p.add_argument("--signal", default="serial7e2")
    p.add_argument("--seed", default="bench")
    p.add_argument("--random", type=int, default=N_RANDOM, help="random single messages (LEARN.md 5: 16)")
    p.add_argument("--runs", type=int, default=N_RUNS, help="runs of %d messages back to back (LEARN.md 5: 4)" % RUN_LEN)
    p.add_argument("--baud", type=float, default=None, help="another rate than the signal's own")
    r = sub.add_parser("record", help="one triggered capture a planned message")
    r.add_argument("--restart", action="store_true", help="throw away the recordings made so far")
    r.add_argument("--drop", type=int, default=0, metavar="K",
                   help="throw away the last K recordings (a wrong send) and go on from there")
    r.add_argument("--window", type=float, default=0.05, help="seconds a capture may last after its trigger")
    r.add_argument("--timeout", type=float, default=60.0, help="seconds before a message is asked for again")
    r.add_argument("--poll", type=float, default=0.02, help="seconds between two looks at the capture engine")
    le = sub.add_parser("learn", help="run the learner, apart, on the recordings")
    le.add_argument("--lead-in", action="store_true",
                    help="write the pad's start into the recordings first (a stopgap, docs/LEARN_BENCH.md)")
    s = sub.add_parser("speak", help="the learned program sends fresh messages")
    s.add_argument("--count", type=int, default=N_FRESH)
    s.add_argument("--seed", default=None, help="for a repeatable choice of messages")
    s.add_argument("--no-hear", action="store_true", help="do not record the reply with tile 0")
    s.add_argument("--program", default=None, help="another program than out/program.s")
    s.add_argument("--wrong", action="store_true",
                   help="the control of LEARN.md 8: the program with one instruction added, which complements "
                        "the first byte it takes; compare must then say FAIL")
    s.add_argument("--wait", type=float, default=None,
                   help="seconds to let the program speak (default: from the recordings, at least 0.2)")
    s.add_argument("--ad3", action="store_true",
                   help="start the AD3's recording (tools/wf_capture.sh) once the chip is loaded, "
                        "as bench_catalogue.py does")
    s.add_argument("--seconds", type=float, default=10, help="--ad3: the recording's length")
    s.add_argument("--rate", type=float, default=1_000_000, help="--ad3: samples a second")
    s.add_argument("--lead", type=float, default=8, help="--ad3: seconds from starting WaveForms to starting the program")
    c = sub.add_parser("compare", help="sigrok on the recording of the fresh messages")
    c.add_argument("csv", nargs="?", help="the AD3's export (tools/wf_capture.sh)")
    c.add_argument("--heard", action="store_true", help="tile 0's own capture, from spoken.json")
    m = sub.add_parser("model", help="all of it on the golden model")
    m.add_argument("--signal", default="serial7e2")
    m.add_argument("--baud", type=float, default=None, help="another rate than the bench's (a quick run)")
    m.add_argument("--jitter", type=int, default=1, help="cycles each edge of the source may move")
    m.add_argument("--seed", default="model")
    m.add_argument("--random", type=int, default=N_RANDOM)
    m.add_argument("--runs", type=int, default=N_RUNS)
    m.add_argument("--count", type=int, default=N_FRESH)
    m.add_argument("--lead-in", choices=("auto", "yes", "no"), default="auto")
    a = ap.parse_args(argv)
    d = a.dir

    if a.cmd == "plan":
        sig = signal(a.signal, a.baud)
        plan = make_plan(sig, a.seed, a.random, a.runs)
        write_plan(d, sig, plan)
        sys.stdout.write(send_list(sig, plan))
        print("plan: %d recordings, saved to %s" % (len(plan["items"]), os.path.join(d, "plan.json")))
        return 0
    if a.cmd == "learn":
        res = learn(d, lead=a.lead_in)
        if res["status"] != "learned" and not a.lead_in:
            print("no program. If the reason is the pad's level before the first change, try: learn --lead-in")
        return 0 if res["status"] == "learned" else 1
    if a.cmd == "compare":
        if not a.heard and not a.csv:
            ap.error("compare needs the AD3's CSV, or --heard")
        ok, lines = compare(d, a.csv, a.heard)
        print("\n".join(lines))
        return 0 if ok else 1
    if a.cmd == "model":
        out = run_model(d, signal(a.signal, a.baud), a.jitter, a.seed, a.random, a.runs, a.count,
                        lead={"auto": None, "yes": True, "no": False}[a.lead_in])
        ok = out["learner"]["status"] == "learned"
        for what in ("csv", "heard"):
            if out[what]:
                print("%s:" % ("the sampler's recording of uo5" if what == "csv" else "tile 0's capture of ui7"))
                print("\n".join("  " + x for x in out[what][1]))
                ok &= out[what][0]
        print("model: %s" % ("PASS" if ok else "FAIL"))
        return 0 if ok else 1

    if not a.serial:
        ap.error("--serial is needed on the board")
    clk = int(a.clock)
    t = kh.open_serial(a.serial, clk)
    fe = kh.KeyerHost(t, poll_limit=200000)
    lis, spk = kh.KeyerHost(t, core=LISTENER, poll_limit=200000), kh.KeyerHost(t, core=SPEAKER, poll_limit=200000)
    n, fev = kh.run_sync(fe.mcid())
    if n < 3:
        print("this build has %d tiles: the learning run needs three (BENCH 8.0's NCORES=3 build)" % n)
        return 1
    print("chip: %d tiles, front end version %d" % (n, fev))
    if a.cmd == "record":
        plan = _load(d, "plan.json")
        sig = signal_of(plan)
        path = os.path.join(d, "recordings.json")
        recs = []
        if os.path.exists(path) and not a.restart:
            old = _load(d, "recordings.json")
            have = [r["messages"] for r in old["recordings"]]
            if have == [it["messages"] for it in plan["items"][:len(have)]] and old["clock_hz"] == clk:
                recs = old["recordings"]
                if a.drop:
                    del recs[max(0, len(recs) - a.drop):]
                print("going on after the %d recordings in %s" % (len(recs), path))
            else:
                print("%s is of another plan or clock: starting again" % path)

        def save():
            with open(path, "w") as f:
                json.dump(recordings_file(sig, clk, recs), f, separators=(",", ":"))

        def prompt(k, it, attempt, why):
            save()
            print("%s %d of %d (%s): %s" % ("send" if not attempt and not why else "send again",
                                           k + 1, len(plan["items"]), it["kind"], sig.to_send(it["messages"])), flush=True)
            if operator is not None:
                operator(k, it, attempt, why)

        try:
            kh.run_sync(record(fe, lis, sig, plan["items"], clk, prompt, recs, window=int(a.window * clk),
                               timeout=int(a.timeout * clk), poll=max(1, int(a.poll * clk))))
        except KeyboardInterrupt:
            save()
            print("\nstopped: %d of %d recordings saved to %s; run record again to go on" % (
                len(recs), len(plan["items"]), path))
            return 1
        save()
        print("record: %d recordings, %d changes, saved to %s" % (
            len(recs), sum(len(e) - 1 for r in recs for e in r["edges"]), path))
        return 0
    if a.cmd == "speak":
        import learn_rig as lr
        rf = _load(d, "recordings.json")
        plan = _load(d, "plan.json")
        sig = signal_of(plan)
        with open(a.program or os.path.join(d, "out", "program.s")) as f:
            src = f.read()
        words = lr.assemble_text(lr.wrong_program(src) if a.wrong else src, clk, SPEAK_WORDS)
        messages = fresh_messages(sig, a.count, [m for it in plan["items"] for m in it["messages"]], a.seed)
        print("speaking %d fresh messages with %s of %d words on tile %d:" % (
            len(messages), "the WRONG program (the control)" if a.wrong else "a program", len(words), SPEAKER))
        for k, msg in enumerate(messages, 1):
            print("  message %d: %s" % (k, bytes(msg).hex(" ").upper()))
        cycles = max(speak_cycles(rf["recordings"], len(messages)), clk // 5) if a.wait is None else int(a.wait * clk)
        cap = []

        def ready():                      # the chip is loaded and its pads are low: the AD3 may start
            if a.ad3:
                print("the AD3 records %g s at %d S/s; the program starts %g s in" % (
                    a.seconds, int(a.rate), a.lead), flush=True)
                cap.append((ad3 or start_ad3)(AD3_NAME, a.seconds, a.rate))
                time.sleep(a.lead)

        res = kh.run_sync(speak(fe, lis, spk, words, sig, messages, clk, cycles, hear=not a.no_hear,
                                poll=max(1, min(clk // 50, cycles // 8)), ready=ready))
        write_spoken(d, sig, clk, messages, res)
        print("speak: done, saved to %s" % os.path.join(d, "spoken.json"))
        if cap:
            if cap[0].wait() != 0:
                print("the AD3's capture failed: see captures/wf/%s.status" % AD3_NAME)
                return 1
            print("the AD3's recording: captures/wf/%s.csv" % AD3_NAME)
        return 1 if res["left"] else 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
