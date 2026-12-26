"""The bench marathon (F-013 a; docs/bench_marathon.md, docs/BENCH.md 8.9):
every transmit protocol the bench wiring allows, one after the other,
unattended, on the FPGA board, each recorded by the AD3 and judged by its
own judge's check, as tools/bench_catalogue.py does for one.

    python3 tools/bench_marathon.py survey [ID ...] [--out FILE]
    python3 tools/bench_marathon.py run --serial PORT --build "BUILD" [--plan FILE] [--only ID,...] [--resume] [--board]

survey (the golden model only; no board): for every judge in tools/judges/
and every case in tools/fault_cases/ (the firmware from before the
catalogue), the case of `rtl_case(50 MHz)`, the board's clock, sorted into
one of:

  record     Record mode at 1 MS/s: the shortest pulse on any case pin is
             at least MIN_SAMPLES samples long and the run fits 10 s;
  buffered   the AD3's buffer as saved in tools/wf/keyer_catalogue_fast
             .dwf3work (100 MS/s, 32 Ki samples, trigger on DIO 6 falling,
             5 us of it before the trigger, BENCH 8.6): uo5 is a case pin, and the
             activity from uo5's first fall fits the buffer;
  buffered10 the same at 10 MS/s, 100 us before the trigger
             (tools/wf/keyer_marathon_10m.dwf3work, BENCH 8.10): 3.3 ms, for
             pulses of 0.3 us or more. A row that fits both is predicted
             with each and takes the first predicted to pass. A pulse
             shorter than MIN_SAMPLES samples is left to the check, judged
             at three sampling phases;
  model      not on this wiring: the case needs the judge's model of the
             other side on the wire (BENCH 7.3);
  pins       a case pin has no AD3 line on the evening's wiring (the bench
             set of F-007 and BENCH 8.1's DIO 0 to 2 on uo3, uo4 and uo2);
  inbox      the message is longer than the 16-byte inbox;
  fast       neither mode can record it;
  long       the case runs longer than a 10 s recording (not simulated);

For record and buffered, the prediction: the model's pads are sampled as
the AD3 would sample them (at its rate, from a phase BENCH_PHASE_NS) and
written as a WaveForms CSV; the case's check() on that CSV through
bench_catalogue's CaptureRig must pass. Each row is written to the plan
(JSON) with its mode, shortest pulse, length and predicted outcome.

run: the plan's record and buffered rows in order, each with
bench_catalogue's board steps (load on core 0, push the message, record,
start, judge). Every result is appended to captures/bench/marathon.jsonl
as it comes (the CSV stays as captures/wf/cat_ID.csv), so a run that stops
can be started again with --resume and goes on from the first row with no
result. One row's failure (a refused case, a capture error, an exception)
is recorded as that row's fail and the run goes on.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import glob
import json
import os
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (HERE, os.path.join(HERE, "judges")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bench_catalogue as bc  # noqa: E402
import proto_judge as pj  # noqa: E402

CLK = bc.BENCH_CLOCK
# BENCH 8.1's wiring: the bench set of F-007, and DIO 0 on uo3 (MIDI, J5-6),
# DIO 1 on uo4 (the buzzer, J5-7), DIO 2 on uo2 (the stick's DIN, J5-5)
DIO = {**bc.BENCH_DIO, 18: 2, 19: 0, 20: 1}
# mode: (rate, workspace, microseconds of the buffer before the trigger, as the workspace sets it)
BUFFERS = {"buffered": (100_000_000, os.path.join(ROOT, "tools", "wf", "keyer_catalogue_fast.dwf3work"), 5.0),
           "buffered10": (10_000_000, os.path.join(ROOT, "tools", "wf", "keyer_marathon_10m.dwf3work"), 100.0)}
RECORD_RATE = 1_000_000
BUF_SAMPLES = 32 * 1024
MIN_SAMPLES = 3                                        # samples in the shortest pulse
RECORD_MAX_S = 9.0                                     # the 10 s recording, less the start
BENCH_PHASE_NS = 370                                   # sampling phase of the prediction (any fixed value)
RESET_MARK = (1, 19)                                   # tile 1 raises uo3 (DIO 0) at the start (fw/reset_mark.s)
FROM_RESET = {"dsi"}                                   # Record-mode rows whose check measures from reset (FB-051)
EARLY = {"seven_segment"}                              # buffered rows recorded from before their workspace's window (FB-054)
TRIG_PIN = 21                                          # uo5 = DIO 6, the fast workspace's trigger
SKIP = 64                                              # start-up writes, as tools/faults.py
PLAN = os.path.join(ROOT, "docs", "bench_marathon.json")
RESULTS = os.path.join(ROOT, "captures", "bench", "marathon.jsonl")


def ids():
    """Every judge with an rtl_case, then every fault case (pre-catalogue
    firmware), by id."""
    out = []
    for p in sorted(glob.glob(os.path.join(HERE, "judges", "test_judge_*.py"))):
        with open(p) as f:
            if "def rtl_case" in f.read():
                out.append(os.path.basename(p)[len("test_judge_"):-3])
    for p in sorted(glob.glob(os.path.join(HERE, "fault_cases", "case_*.py"))):
        out.append(os.path.basename(p)[len("case_"):-3])
    return out


def module(pid):
    import importlib
    name = pid.replace("-", "_")
    try:
        return importlib.import_module("test_judge_" + name)
    except ModuleNotFoundError as e:
        if e.name != "test_judge_" + name:
            raise
        return importlib.import_module("fault_cases.case_" + name)


def case_of(pid):
    return bc.get_case(module(pid), CLK)


def row_settings(pid, r):
    """How a row is recorded and read: (buffered, rate, reset mark or None,
    settle_ns or None)."""
    buffered = r["mode"] in BUFFERS
    rate = BUFFERS[r["mode"]][0] if buffered else RECORD_RATE
    mark = RESET_MARK if pid in FROM_RESET and not buffered else None
    # a row the survey lists with pulses shorter than its mode resolves (MIN_SAMPLES samples):
    # its lines are read as one bus that takes that long to change (bench_marathon.md 4.4)
    settle = MIN_SAMPLES * 1e9 / rate if r["min_pulse_us"] * 1e-6 * rate < MIN_SAMPLES else None
    return buffered, rate, mark, settle


def model_cover(n):
    """What the comparison with the model covered, for a row's result: the
    model's edges inside the recording on the lines compared (`model_of`)
    and the recording's edges that lie outside the comparison
    (`model_outside`). Empty for a row that is not compared (two tiles)."""
    last = bc.as_model.last
    if n is None or not last or last["compared"] != n:
        return {}
    return dict(model_of=last["of"], model_outside=last["outside"])


def judge_row(pid, r, path, case=None, mark=True):
    """One row's recording as the sweep judges it: the case's own check,
    then every line against the golden model (QA F18, F19, F25). Returns
    the edges compared; raises AssertionError on a fail. `mark`: False for
    a recording made before the reset mark existed (takes 1 and 2)."""
    case = case or case_of(pid)
    _, rate, mk, settle = row_settings(pid, r)
    bc.as_model.last = None
    rig = bc.judge_csv(case, path, int(case["clk_hz"]), dio=DIO, rate_hz=rate,     # the check's own clock
                       mark_dio=DIO[mk[1]] if (mk and mark) else None, settle_ns=settle)
    return rig.model_edges


def golden(case):
    rig = pj.Rig(pj.fw_path(case["fw"]), int(case["clk_hz"]), case.get("symbols"), host_gap=0,
                 max_words=case.get("max_words", 256))
    rig.send(case["inbox"])
    rig.run(cycles=int(case["cycles"]))
    return rig


def write_csv(path, edges_by_pin, t_end_cycles, rate, t0_cycles=0, lead_ns=0.0, clk=CLK, phase_ns=BENCH_PHASE_NS):
    """A WaveForms Logic CSV, one `DIO nn` column per pin (its channel on
    BENCH 8.1's wiring), sampled at `rate` from cycle t0 (minus lead_ns) to
    t_end; cycles of `clk`."""
    step = 1e9 / rate
    start_ns = t0_cycles * 1e9 / clk - lead_ns
    n = int((t_end_cycles * 1e9 / clk - start_ns) / step) + 1
    pins = sorted(edges_by_pin)
    pos = {p: [0, edges_by_pin[p][0][1]] for p in pins}
    with open(path, "w") as f:
        f.write("#Digilent WaveForms Logic Analyzer Acquisition\nTime (s),"
                + ",".join("DIO %2d" % DIO[p] for p in pins) + "\n")
        for k in range(n):
            t = start_ns + phase_ns % step + k * step
            c = t * clk / 1e9
            row = []
            for p in pins:
                e, s = edges_by_pin[p], pos[p]
                while s[0] < len(e) and e[s[0]][0] <= c:
                    s[1] = e[s[0]][1]
                    s[0] += 1
                row.append(str(s[1]))
            f.write("%.9f,%s\n" % (k * step / 1e9, ",".join(row)))


def classify(pid):
    """One survey row (a dict)."""
    row = dict(id=pid)
    try:
        case = case_of(pid)
    except Exception as e:  # noqa: BLE001
        row.update(mode="error", why="rtl_case(50 MHz): %s" % e)
        return row
    row.update(fw=case["fw"], cycles=int(case["cycles"]), clk_hz=int(case["clk_hz"]),
               run_s=round(case["cycles"] / case["clk_hz"], 4), inbox=len(case["inbox"]),
               pins={n: p for n, p in case["pins"].items()})
    if case["models"]:
        row.update(mode="model", why="needs the judge's model of the other side on the wire")
        return row
    out = [n for n, p in case["pins"].items() if p not in DIO]
    if out:
        row.update(mode="pins", why="pins %s have no AD3 line on BENCH 8.1's wiring" % out)
        return row
    if len(case["inbox"]) > 16:
        row.update(mode="inbox", why="message of %d bytes (the inbox holds 16)" % len(case["inbox"]))
        return row
    if case["cycles"] / case["clk_hz"] > RECORD_MAX_S:
        row.update(mode="long", why="the case runs %.1f s; the marathon's recordings are %d s at most"
                   % (case["cycles"] / case["clk_hz"], RECORD_MAX_S + 1))
        return row
    # a case whose rtl_case() takes no clock runs at its own (a slow one,
    # to keep the model short); the firmware on the board runs at 50 MHz
    # with the same waveform in time, so times here come from its clock
    cclk = int(case["clk_hz"])
    rig = golden(case)
    edges = {p: rig.edges(p) for p in case["pins"].values()}
    changes = sorted({c for e in edges.values() for c, _ in e[1:] if c >= SKIP})
    gaps = []
    for e in edges.values():
        ch = [c for c, _ in e[1:] if c >= SKIP]
        gaps += [b - a for a, b in zip(ch, ch[1:])]
    if not changes:
        row.update(mode="fast", why="no pin changes after start-up on the model")
        return row
    min_ns = min(gaps) * 1e9 / cclk if gaps else float("inf")
    span_ns = (changes[-1] - changes[0]) * 1e9 / cclk
    row.update(min_pulse_us=round(min_ns / 1e3, 3), active_us=round(span_ns / 1e3, 1))
    if min_ns * RECORD_RATE / 1e9 >= MIN_SAMPLES and case["cycles"] / cclk <= RECORD_MAX_S:
        row["mode"] = "record"
        row.update(predict(pid, edges, int(case["cycles"]), RECORD_RATE, 0, 2e6, cclk))
        return row
    trig = [c for c, v in edges.get(TRIG_PIN, [])[1:] if v == 0]          # the AD3 sees every fall
    tried = []
    for mode, (rate, _, pre_us) in BUFFERS.items():
        win_us = BUF_SAMPLES / rate * 1e6 - pre_us
        if not (trig and (changes[-1] - trig[0]) * 1e6 / cclk <= win_us):
            continue
        # a pulse under MIN_SAMPLES samples: the check decides, at three
        # sampling phases, so a lucky phase does not count
        phases = (BENCH_PHASE_NS,) if min_ns * rate / 1e9 >= MIN_SAMPLES else \
            tuple(int(1e9 / rate * k / 3) for k in range(3))
        t0 = trig[0] - int(pre_us * 1e-6 * cclk)
        before = [c for e in edges.values() for c, _ in e[1:] if c < trig[0]]
        r = dict(mode=mode, pre_max_us=round((trig[0] - max(before, default=0)) * 1e6 / cclk, 2))
        for ph in phases:
            r.update(predict(pid, edges, min(int(case["cycles"]), t0 + int(BUF_SAMPLES * cclk / rate)), rate, t0, 0,
                             cclk, ph))
            if r["prediction"] != "pass":
                break
        if len(phases) > 1:
            r["phases_ns"] = list(phases)
        tried.append(r)
        if r["prediction"] == "pass":
            break
    if not tried:
        row.update(mode="fast", why="shortest pulse %.3f us, active %.0f us%s: neither 1 MS/s Record mode "
                   "nor a buffer (100 MS/s for %.0f us, 10 MS/s for %.0f us)"
                   % (min_ns / 1e3, span_ns / 1e3, "" if trig else ", uo5 not used (no trigger)",
                      BUF_SAMPLES / 1e2 - BUFFERS["buffered"][2], BUF_SAMPLES / 1e1 - BUFFERS["buffered10"][2]))
        return row
    row.update(next((r for r in tried if r["prediction"] == "pass"), tried[0]))
    return row


def predict(pid, edges, end, rate, t0, lead_ns, clk, phase_ns=BENCH_PHASE_NS):
    """The case's check on the model's pads as the AD3 would record them."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "%s.csv" % pid)
        write_csv(path, edges, end, rate, t0, lead_ns=lead_ns, clk=clk, phase_ns=phase_ns)
        try:
            bc.judge_csv(case_of(pid), path, clk, dio=DIO, model=False)    # what sigrok would read
            return dict(prediction="pass")
        except AssertionError as e:
            return dict(prediction="fail", why=str(e)[:200])
        except Exception as e:  # noqa: BLE001
            return dict(prediction="fail", why="%s: %s" % (type(e).__name__, str(e)[:200]))


def survey(argv):
    ap = argparse.ArgumentParser(prog="bench_marathon.py survey")
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--out", default=PLAN)
    a = ap.parse_args(argv)
    rows = []
    for pid in a.ids or ids():
        t = time.time()
        r = classify(pid)
        r["survey_s"] = round(time.time() - t, 1)
        rows.append(r)
        print("%-22s %-9s %-5s %s" % (pid, r["mode"], r.get("prediction", ""),
                                      r.get("why", "") or "%s us shortest, %s us active"
                                      % (r.get("min_pulse_us"), r.get("active_us"))), flush=True)
    plan = dict(clock_hz=CLK, record_rate=RECORD_RATE, buffers={m: dict(rate=r, workspace=os.path.relpath(w, ROOT), pre_us=pre) for m, (r, w, pre) in BUFFERS.items()},
                buf_samples=BUF_SAMPLES, dio={str(k): v for k, v in DIO.items()},
                min_samples=MIN_SAMPLES, phase_ns=BENCH_PHASE_NS, rows=rows)
    with open(a.out, "w") as f:
        json.dump(plan, f, indent=1)
    runnable = [r for r in rows if r["mode"] == "record" or r["mode"] in BUFFERS]
    print("runnable on the bench: %d (record %d, buffered %d, buffered10 %d); predicted pass %d"
          % (len(runnable), sum(r["mode"] == "record" for r in runnable),
             sum(r["mode"] == "buffered" for r in runnable), sum(r["mode"] == "buffered10" for r in runnable),
             sum(r.get("prediction") == "pass" for r in runnable)))
    return 0


def done_ids(path):
    out = set()
    if os.path.exists(path):
        with open(path) as f:
            for ln in f:
                try:
                    out.add(json.loads(ln)["id"])
                except (ValueError, KeyError):
                    pass
    return out


class Count:
    """--board: the running count on the terminal's top line, plain text,
    for a phone's time-lapse, and the row running now under it; each
    row's own line scrolls below. Counted from
    the results file, so a run started again with --resume goes on from
    the same numbers. It only draws: the results and the plan are as
    without it."""

    def __init__(self, ids, results, out=sys.stdout, build=""):
        import shutil
        self.ids, self.out, self.build = list(ids), out, build
        self.res = {}
        if os.path.exists(results):
            with open(results) as f:
                for ln in f:
                    try:
                        d = json.loads(ln)
                    except ValueError:
                        continue
                    if d.get("id") in self.ids:
                        self.res[d["id"]] = d.get("result")
        self.t0 = time.time()
        rows = shutil.get_terminal_size((80, 30)).lines
        self.cols = shutil.get_terminal_size((80, 30)).columns
        out.write("\033[2J\033[5;%dr\033[5;1H" % rows)     # rows 5 and below scroll; 1 to 4 stay
        out.flush()

    def text(self):
        done = len(self.res)
        npass = sum(v == "pass" for v in self.res.values())
        return "%d of %d done   %d pass   %d fail" % (done, len(self.ids), npass, done - npass)

    def draw(self, now=""):
        el = int(time.time() - self.t0)
        small = "%sstarted %s, %s %d:%02d:%02d" % ("now: %s   " % now if now else "",
                                                   time.strftime("%H:%M", time.localtime(self.t0)),
                                                   "took" if getattr(self, "closed", False) else "elapsed",
                                                   el // 3600, el // 60 % 60, el % 60)
        t = self.text()
        when = "%s   %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), self.build)
        self.out.write("\0337\033[1;1H\033#5%s\033[K\033[2;1H\033#5%s\033[K\033[3;1H\033#5%s\033[K"
                       "\033[4;1H\033#5%s\033[K\0338" % (t, small, when, "-" * self.cols))
        self.out.flush()

    def add(self, pid, result):
        self.res[pid] = result
        self.draw()

    def close(self):
        self.closed = True
        self.draw()
        self.out.write("\033[r\n")
        self.out.flush()


class NoCapture(Exception):
    """The capture tool did not start: no recording, so no result (FB-052)."""


def run(argv):
    ap = argparse.ArgumentParser(prog="bench_marathon.py run")
    ap.add_argument("--serial", required=True)
    ap.add_argument("--build", required=True)
    ap.add_argument("--plan", default=PLAN)
    ap.add_argument("--only", default="")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--results", default=RESULTS)
    ap.add_argument("--board", action="store_true", help="the running count in large letters (Count)")
    ap.add_argument("--status", action="store_true",
                    help="after each protocol, the count on the OLED and the result on the stick (bench_status.py)")
    a = ap.parse_args(argv)
    with open(a.plan) as f:
        plan = json.load(f)
    rows = [r for r in plan["rows"] if r["mode"] == "record" or r["mode"] in BUFFERS]
    if a.only:
        want = a.only.split(",")
        rows = [r for r in rows if r["id"] in want]
    skip = done_ids(a.results) if a.resume else set()
    os.makedirs(os.path.dirname(a.results), exist_ok=True)
    n_pass = n_fail = 0
    os.environ["KEYER_WF_CLOSE_STALE"] = "1"     # unattended: a WaveForms left open is closed, not a fail (FB-052)
    count = Count([r["id"] for r in rows], a.results, build=a.build) if a.board else None
    def status(lines, color):
        if not a.status:
            return
        import bench_status
        msg = bench_status.draw(a.serial, lines, color)
        if "NOT" in msg or "not shown" in msg:
            print(msg, flush=True)
    status(["KEYER", "", "PROTOCOL SWEEP", "%d PROTOCOLS" % len(rows), "", time.strftime("%d %b %Y %H:%M")], "blue")
    for i, r in enumerate(rows):
        pid = r["id"]
        if pid in skip:
            continue
        if count:
            count.draw("%s (%s)" % (pid, r["mode"]))
        t = time.time()
        res = dict(id=pid, build=a.build, mode=r["mode"], prediction=r.get("prediction"),
                   date=time.strftime("%Y-%m-%d %H:%M:%S"))
        name = "cat_" + pid.replace("-", "_")
        try:
            case = case_of(pid)
            buffered = r["mode"] in BUFFERS
            if buffered:
                os.environ["KEYER_WF_WORKSPACE"] = BUFFERS[r["mode"]][1]
            else:
                os.environ.pop("KEYER_WF_WORKSPACE", None)      # the catalogue's Record-mode workspace
            mark = RESET_MARK if pid in FROM_RESET and not buffered else None
            if mark and mark[1] in case["pins"].values():
                raise bc.BenchError("the reset mark's pin %d is one of this protocol's" % mark[1])
            # a buffered row whose check needs what is on the wire before the workspace's window.
            # Named rows only: for flexray the edge before the window is the line going to idle,
            # and a recording that starts before it shows the line low from power-up (FB-054).
            pre = r.get("pre_max_us") or 0
            os.environ.pop("KEYER_WF_PRE_US", None)
            if buffered and pid in EARLY and pre > BUFFERS[r["mode"]][2]:
                want = 50 * int(pre * 1.5 / 50 + 1)
                if want + 1.1 * r["active_us"] <= BUF_SAMPLES * 1e6 / BUFFERS[r["mode"]][0]:
                    os.environ["KEYER_WF_PRE_US"] = str(want)
            _, rate, _, settle = row_settings(pid, r)
            args = argparse.Namespace(serial=a.serial, clock=CLK, core=0, buffered=buffered,
                                      seconds=int(8 + r["run_s"] + 3) if not buffered else 20,
                                      rate=RECORD_RATE, lead=8 if not buffered else 1, mark=mark)
            stale = os.path.join(ROOT, "captures", "wf", name + ".status")
            if os.path.exists(stale):           # an earlier take's: it must not pass for this capture's
                os.remove(stale)
            try:
                path, out = bc.run_board(case, args, name)
            except Exception:  # noqa: BLE001
                if os.path.exists(os.path.join(ROOT, "captures", "wf", name + ".status")):
                    raise                       # the capture ran and went wrong: this row's fail
                # the capture tool never started: not a result. Once more, then stop the sweep (FB-052)
                print("%s: the capture tool did not start, trying once more" % pid, flush=True)
                try:
                    path, out = bc.run_board(case, args, name)
                except Exception as e:  # noqa: BLE001
                    if os.path.exists(os.path.join(ROOT, "captures", "wf", name + ".status")):
                        raise
                    raise NoCapture("%s: %s" % (type(e).__name__, str(e)[:200]))
            res["capture"] = os.path.relpath(path, ROOT)
            res["outbox"] = " ".join("%02X" % b for b in out or [])
            res["model_edges"] = judge_row(pid, r, path, case)
            res.update(model_cover(res["model_edges"]))
            if settle:
                res["settle_ns"] = int(settle)
            if mark:
                res["reset_mark"] = "DIO %d" % DIO[mark[1]]
            if os.environ.get("KEYER_WF_PRE_US"):
                res["pre_us"] = int(os.environ["KEYER_WF_PRE_US"])
            res["result"] = "pass"
        except NoCapture as e:
            if count:
                count.close()
            print("stopped at %s: no recording, the capture tool did not start twice (%s). "
                  "Nothing is written for it; --resume goes on from here." % (pid, e), flush=True)
            return 3
        except AssertionError as e:
            res.update(result="fail", why=str(e)[:300])
        except Exception as e:  # noqa: BLE001: one row's trouble is that row's fail
            res.update(result="fail", why="%s: %s" % (type(e).__name__, str(e)[:300]),
                       trace=traceback.format_exc()[-600:])
        res["seconds"] = round(time.time() - t, 1)
        with open(a.results, "a") as f:
            f.write(json.dumps(res) + "\n")
        n_pass += res["result"] == "pass"
        n_fail += res["result"] != "pass"
        if count:
            count.add(pid, res["result"])
        tally = count.text().upper().replace("   ", "  ").split("  ") if count else []
        status(["SWEEP  %d OF %d" % (i + 1, len(rows)), "", pid.upper().replace("_", " "), "",
                res["result"].upper(), ""] + [" ".join(tally[1:3])] + [time.strftime("%H:%M")],
               "green" if res["result"] == "pass" else "red")
        print("[%d/%d] %-22s %-8s %s%s" % (i + 1, len(rows), pid, res["result"], r["mode"],
                                           "" if res["result"] == "pass" else ": " + res["why"][:120]),
              flush=True)
    if count:
        count.close()
    tally = count.text().upper().replace("   ", "  ").split("  ") if count else []
    status(["SWEEP DONE", ""] + tally + ["", time.strftime("%H:%M")],
           "green" if n_fail == 0 else "red")
    print("sweep: %d pass, %d fail" % (n_pass, n_fail))
    return 0 if n_fail == 0 else 1


def rejudge(argv):
    """`rejudge --dir DIR [--results FILE] [--out FILE] [--only ID,...] [--no-mark]`:
    the recordings a sweep kept (cat_<id>.vcd.gz, .vcd or .csv in DIR),
    judged again with today's checks and no board. One JSON line a row to
    --out, with the row's original result from --results beside it."""
    ap = argparse.ArgumentParser(prog="bench_marathon.py rejudge")
    ap.add_argument("--dir", required=True)
    ap.add_argument("--results", help="the take's own results file, for the original result of each row")
    ap.add_argument("--out")
    ap.add_argument("--plan", default=PLAN)
    ap.add_argument("--only", default="")
    ap.add_argument("--no-mark", action="store_true", help="recordings made before the reset mark (FB-051)")
    a = ap.parse_args(argv)
    with open(a.plan) as f:
        rows = [r for r in json.load(f)["rows"] if r["mode"] == "record" or r["mode"] in BUFFERS]
    if a.only:
        rows = [r for r in rows if r["id"] in a.only.split(",")]
    orig = {}
    if a.results and os.path.exists(a.results):
        with open(a.results) as f:
            for ln in f:
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                orig[d["id"]] = d
    n_pass = n_fail = changed = 0
    out = open(a.out, "w") if a.out else None
    for i, r in enumerate(rows):
        pid = r["id"]
        name = "cat_" + pid.replace("-", "_")
        path = next((os.path.join(a.dir, name + e) for e in (".vcd.gz", ".vcd", ".csv")
                     if os.path.exists(os.path.join(a.dir, name + e))), None)
        res = dict(id=pid, mode=r["mode"], original=(orig.get(pid) or {}).get("result"),
                   original_date=(orig.get(pid) or {}).get("date"), rejudged=time.strftime("%Y-%m-%d %H:%M:%S"))
        if path is None:
            res.update(result="no recording", why="no %s.vcd.gz, .vcd or .csv in %s" % (
                name, os.path.relpath(a.dir, ROOT)))     # no machine path in a kept row
        else:
            res["recording"] = os.path.relpath(path, ROOT) if os.path.abspath(path).startswith(ROOT) else path
            try:
                res["model_edges"] = judge_row(pid, r, path, mark=not a.no_mark)
                res.update(model_cover(res["model_edges"]))
                res["result"] = "pass"
            except AssertionError as e:
                res.update(result="fail", why=str(e)[:400])
            except Exception as e:  # noqa: BLE001
                res.update(result="fail", why="%s: %s" % (type(e).__name__, str(e)[:400]))
        n_pass += res["result"] == "pass"
        n_fail += res["result"] == "fail"
        diff = res["original"] is not None and res["result"] in ("pass", "fail") and res["original"] != res["result"]
        changed += diff
        print("[%d/%d] %-22s %-8s %s%s%s" % (i + 1, len(rows), pid, res["result"], r["mode"],
                                            "  (was %s)" % res["original"] if diff else "",
                                            "" if res["result"] == "pass" else ": " + res.get("why", "")[:200]), flush=True)
        if out:
            out.write(json.dumps(res) + "\n")
            out.flush()
    if out:
        out.close()
    print("rejudged: %d pass, %d fail, %d with no recording; %d differ from the original result"
          % (n_pass, n_fail, len(rows) - n_pass - n_fail, changed))
    return 0 if not n_fail else 1


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "rejudge":
        return rejudge(argv[1:])
    if not argv or argv[0] not in ("survey", "run"):
        print(__doc__.split("\n\n")[1])
        return 2
    return (survey if argv[0] == "survey" else run)(argv[1:])


if __name__ == "__main__":
    sys.exit(main())
