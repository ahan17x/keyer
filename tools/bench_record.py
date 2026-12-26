#!/usr/bin/env python3
"""What the bench videos leave behind, written by the commands themselves
(tools/evening.py) so that nothing waits for a session:

- captures/bench_1225/results.jsonl: one line a run (practice, film or
  neither; reruns kept), written as each run ends;
- docs/bench_1225.md: the one-page summary, made again from that file
  after each video: every test, what judged it, its result, its log;
- docs/BENCH.md 8.9: one row a run of the video, appended;
- docs/bench_marathon.md section 5: video 2's results against the
  prediction registered before the run (the prediction is not touched);
- the logs, the small files and every AD3 recording as an edge-only VCD
  (gzipped; it keeps every sample's level change), committed and pushed.

    .venv/bin/python tools/bench_record.py page          # the summary again
    .venv/bin/python tools/bench_record.py vcd X.csv     # one recording to X.vcd.gz

SPDX-License-Identifier: Apache-2.0
"""

import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LOGS = os.path.join(ROOT, "captures", "bench_1225")
LEDGER = os.path.join(LOGS, "results.jsonl")
PAGE = os.path.join(ROOT, "docs", "bench_1225.md")
BENCH = os.path.join(ROOT, "docs", "BENCH.md")
MARATHON_DOC = os.path.join(ROOT, "docs", "bench_marathon.md")
MARATHON_PLAN = os.path.join(ROOT, "docs", "bench_marathon.json")
MARATHON_RESULTS = os.path.join(ROOT, "captures", "bench", "marathon.jsonl")

# what decided each run's pass or fail
JUDGED = {
    "ready": "the bitstream's sha256 against the recorded build; MCID reads 3 tiles; the display ACKs every write",
    "lines": "an AD3 recording of all 16 lines: each driven line toggles at its own pin's rate (tools/bench_lines.py)",
    "8.2": "your eyes on the OLED at each I2C rate (y/n), and the display's own ACK of every write",
    "8.3": "your eyes on the stick at each WS2812 timing step (y/n)",
    "8.4": "the display after the replay (y/n), and sigrok reading the recorded and the replayed I2C as the same",
    "8.5-lin": "tile 2's capture of both copies against the golden model's prediction, entry for entry (tools/bench_faults.py)",
    "8.5-midi": "tile 2's capture of both copies against the golden model's prediction, entry for entry",
    "8.5-led": "the model's prediction, entry for entry, and your eyes on LED 2 (y/n)",
    "8.5-led-film": "the model's prediction, entry for entry, on every frame",
    "8.5-song": "the model's prediction, then song.py reading both MIDI copies from the AD3 against the plan",
    "8.5-delay": "the AD3's 100 MS/s buffer: every edge of the crossbar's copies 2 clocks after uo5's",
    "8.6": "each protocol's hidden-test check on its AD3 recording (sigrok's decoder, as on the RTL)",
    "8.7": "every byte received equal to the file sent; GarageBand playing",
    "8.8": "sigrok's CAN decoder on DIO 5 (frames ACKed, no warning) and song.py on the MIDI and the buzzer against the plan",
    "8.11": "sigrok on the AD3: every I2C byte ACKed by the display, the stick's four colours as sent, the tone within 0.1 % of 440.001 Hz",
    "8.10": "each protocol's own judge check on its AD3 recording, against the prediction registered on 2026-12-21",
    "sweep": "each protocol's own judge check on its AD3 recording, against the prediction registered on 2026-12-21",
    "marathon": "each protocol's own judge check on its AD3 recording, against the prediction registered on 2026-12-21",
    "video2": "each protocol's own judge check on its AD3 recording, against the prediction registered on 2026-12-21",
}


def ledger():
    out = []
    if os.path.exists(LEDGER):
        with open(LEDGER) as f:
            for ln in f:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    pass
    return out


def add(entry):
    os.makedirs(LOGS, exist_ok=True)
    with open(LEDGER, "a") as f:
        f.write(json.dumps(entry) + "\n")


def rel(path):
    return os.path.relpath(path, ROOT)


# ---------------------------------------------------------------- the recordings

def csv_to_vcd_gz(src, dst=None):
    """A WaveForms Logic CSV (time in s, one column a DIO) to an edge-only
    VCD, gzipped, line by line (a 45 s recording at 500 kS/s is 22.5 M
    rows: too many to hold). Every level change of every line is kept."""
    dst = dst or re.sub(r"\.csv$", "", src) + ".vcd.gz"
    head, names, prev, t_ns, t0 = [], None, None, 0, 0
    with open(src) as f, gzip.open(dst, "wt") as out:
        for ln in f:
            if ln.startswith("#"):
                head.append(ln[1:].strip())
                continue
            if names is None:
                if not ln.strip():
                    continue
                names = [n.strip() for n in ln.rstrip("\n").split(",")[1:]]
                out.write("$comment %s $end\n" % " | ".join(head + ["from %s" % os.path.basename(src)]))
                out.write("$timescale 1 ns $end\n$scope module ad3 $end\n")
                for i, n in enumerate(names):
                    out.write("$var wire 1 %s %s $end\n" % (chr(33 + i), "dio%d" % int(n.split()[-1])))
                out.write("$upscope $end\n$enddefinitions $end\n")
                continue
            parts = ln.rstrip("\n").split(",")
            if len(parts) != len(names) + 1:
                continue
            t_ns = int(round(float(parts[0]) * 1e9))
            vals = parts[1:]
            if prev is None:
                # VCD times cannot be negative: the first sample is time 0; the
                # CSV's own time of it is kept in a comment
                t0 = t_ns
                out.write("$comment time 0 here is %d ns in the CSV's time column $end\n" % t0)
            t_ns -= t0
            if prev is None:
                out.write("#%d\n" % t_ns + "".join("%s%s\n" % (v.strip(), chr(33 + i)) for i, v in enumerate(vals)))
            else:
                ch = [i for i, (a, b) in enumerate(zip(prev, vals)) if a != b]
                if ch:
                    out.write("#%d\n" % t_ns + "".join("%s%s\n" % (vals[i].strip(), chr(33 + i)) for i in ch))
            prev = vals
        out.write("#%d\n" % t_ns)
    return dst


# ---------------------------------------------------------------- the pages

def _row_text(e):
    bits = [e["result"]]
    if e.get("why") and e["result"] != "pass":
        bits.append(e["why"])
    bits += e.get("notes") or []
    return "; ".join(b.replace("|", "/") for b in bits if b)


def page():
    """docs/bench_1225.md from the ledger."""
    import evening as ev
    es = ledger()
    lines = ["# Keyer on the bench, 2026-12-25", "",
             "Hardware validation of the three-core Keyer build (%s) on the Tang Primer 25K Dock: "
             "every result below, practice runs, repeats and fails included, as the bench "
             "commands (`tools/evening.py`) wrote them when each run ended. Each log line carries its "
             "wall-clock time, so it lines up with the time-lapse. Written by "
             "`tools/bench_record.py`; `docs/BENCH.md` 8.9 has the same runs." % ev.BUILDS["keyer.fs"][1], "",
             "| Time | Test | Take | What judged it | Result | Log |",
             "|---|---|---|---|---|---|"]
    for e in es:
        log = e.get("log", "")
        lines.append("| %s | %s %s | %s | %s | **%s**%s | [%s](../%s) |" % (
            e.get("start", "")[11:16], e["run"], ev.TITLES.get(e["run"], ""), e.get("take") or "not filmed",
            JUDGED.get(e["run"], ""), e["result"],
            ((": " + e["why"].replace("|", "/")) if e.get("why") and e["result"] != "pass" else "") +
            ((" (note added after the run: %s)" % e["annotation"].replace("|", "/")) if e.get("annotation") else ""),
            os.path.basename(log), log + (".gz" if os.path.isfile(os.path.join(ROOT, log)) and
                                          os.path.getsize(os.path.join(ROOT, log)) > BIG else "")))
    lines += ["", "The files kept next to a log: each run's log and its AD3 recording are that run's own. "
              "For runs before 17:20, the small side files (`.app.log`, `.json`, `.status`) of a test that was "
              "run again are the later run's (FACTORY_LOG FB-047, fixed from 17:20: they are copied when the "
              "run ends)."]
    m = marathon_counts()
    if m:
        lines += ["", "## The protocol sweep", "",
                  "%d of %d protocols run: %d pass, %d fail; predicted %d pass. Each against its own "
                  "prediction: %d as predicted, %d not. Every row with its recording: "
                  "`docs/bench_marathon.md` section 5, `captures/bench/marathon.jsonl`." % (
                      m["done"], m["listed"], m["pass"], m["fail"], m["predicted_pass"], m["as_predicted"],
                      m["done"] - m["as_predicted"])]
    lines += ["", "Repeats: a test run again keeps both rows; the later row's log says why it was run again "
              "when it was (a `why` line), and practice rows are marked so.", ""]
    with open(PAGE, "w") as f:
        f.write("\n".join(lines))
    return PAGE


def add_89(entries):
    """Append one row a run to the table of BENCH 8.9."""
    import evening as ev
    with open(BENCH) as f:
        text = f.read()
    start = text.index("### 8.9 Results")
    table = text.index("\n|", start)
    end = text.find("\n\n", table)
    end = len(text) if end < 0 else end
    rows = "".join("\n| %s %s (%s, %s) | %s | %s | %s; log `%s` | %s |" % (
        e["run"], ev.TITLES.get(e["run"], ""), e.get("video") or "single run", e.get("take") or "not filmed",
        e.get("start", "")[:16], ev.BUILDS["keyer.fs"][1], _row_text(e), e.get("log", ""),
        "yes" if e.get("take") == "film" else "no") for e in entries)
    with open(BENCH, "w") as f:
        f.write(text[:end] + rows + text[end:])


def marathon_counts():
    if not (os.path.exists(MARATHON_RESULTS) and os.path.exists(MARATHON_PLAN)):
        return None
    with open(MARATHON_PLAN) as f:
        plan = json.load(f)
    rows = {r["id"]: r for r in plan["rows"]}
    last = {}
    with open(MARATHON_RESULTS) as f:
        for ln in f:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            last[d["id"]] = d
    listed = [i for i, r in rows.items() if r.get("mode") in ("record", "buffered", "buffered10")]
    done = [last[i] for i in listed if i in last]
    if not done:
        return None
    pred = lambda i: rows[i].get("prediction")                              # noqa: E731
    return dict(listed=len(listed), done=len(done), last=last, rows=rows,
                **{"pass": sum(d["result"] == "pass" for d in done)},
                fail=sum(d["result"] != "pass" for d in done),
                predicted_pass=sum(pred(i) == "pass" for i in listed),
                as_predicted=sum(d["result"] == pred(d["id"]) for d in done))


def marathon_section():
    """docs/bench_marathon.md section 5: one row a protocol, its prediction
    beside its result. Sections 1 to 4 (the rule, the list, the prediction)
    are left as registered."""
    m = marathon_counts()
    if not m:
        return False
    with open(MARATHON_DOC) as f:
        text = f.read()
    i = text.index("## 5. Results")
    body = ["## 5. Results", "",
            "Written by `tools/bench_record.py` from `captures/bench/marathon.jsonl` on %s; the list "
            "and the prediction above are unchanged. %d of %d run: %d pass, %d fail; %d as predicted." % (
                time.strftime("%Y-%m-%d %H:%M"), m["done"], m["listed"], m["pass"], m["fail"], m["as_predicted"]),
            "", "| Protocol | Predicted | Result | When | Why (a fail) |", "|---|---|---|---|---|"]
    for pid, d in sorted(m["last"].items()):
        if pid not in m["rows"]:
            continue
        body.append("| `%s` | %s | **%s** | %s | %s |" % (pid, m["rows"][pid].get("prediction") + (
            "; %s after 4.4" % m["rows"][pid]["expected"] if m["rows"][pid].get("expected") else ""), d["result"],
                                                          d.get("date", ""), (d.get("why") or "").replace("|", "/")[:160]))
    with open(MARATHON_DOC, "w") as f:
        f.write(text[:i] + "\n".join(body) + "\n")
    return True


# ---------------------------------------------------------------- git

def git(*args):
    r = subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True, text=True)
    return r.returncode, (r.stdout + r.stderr).strip()


def publish(message, paths, say=print):
    """git add -f the paths, commit, push to origin (this branch). Says
    what happened; never stops the video over it."""
    paths = [p for p in paths if os.path.exists(os.path.join(ROOT, p))]
    for i in range(0, len(paths), 200):
        git("add", "-f", "--", *paths[i:i + 200])
    code, out = git("commit", "-q", "-m", message)
    if code:
        say("nothing to commit" if "nothing" in out else "commit failed: %s" % out[-200:])
        return False
    code, out = git("push", "-q", "origin", "HEAD")
    say("pushed" if code == 0 else "push failed, commit kept locally: %s" % out[-200:])
    return code == 0


BIG = 10_000_000      # a file larger than this is committed gzipped (GitHub refuses 100 MB)


def committed(path):
    """The path as committed: itself, or a gzipped copy next to it when big."""
    full = os.path.join(ROOT, path)
    if os.path.isfile(full) and os.path.getsize(full) > BIG and not full.endswith(".gz"):
        if not os.path.exists(full + ".gz"):
            with open(full, "rb") as src, gzip.open(full + ".gz", "wb") as dst:
                shutil.copyfileobj(src, dst)
        return path + ".gz"
    return path


def files_of(entries):
    """Each run's log and the small files kept next to it (not the CSVs);
    a big one gzipped."""
    out = [rel(LEDGER), rel(PAGE), rel(BENCH)]
    for e in entries:
        log = os.path.join(ROOT, e.get("log", ""))
        out.append(committed(rel(log)))
        folder = log[:-4]
        for d, _, fs in os.walk(folder):
            out += [committed(rel(os.path.join(d, f))) for f in fs if not f.endswith((".csv", ".gz"))]
    return sorted(set(out))


def csvs_of(entries):
    out = []
    for e in entries:
        for d, _, fs in os.walk(os.path.join(ROOT, e.get("log", ""))[:-4]):
            out += [os.path.join(d, f) for f in fs if f.endswith(".csv")]
    return out


def finish(video, entries, say=print):
    """After a video: the pages, then a commit and push of the logs, then
    the recordings as VCDs in a second commit and push."""
    say("")
    say("results: docs/bench_1225.md, docs/BENCH.md 8.9")
    page()
    add_89(entries)
    extra = []
    if video == "video 2" and marathon_section():
        extra = [rel(MARATHON_DOC), rel(MARATHON_RESULTS)]
    n_pass = sum(e["result"] == "pass" for e in entries)
    take = entries[0].get("take") if entries else ""
    label = {"video 1": "hardware validation", "video 2": "protocol sweep"}.get(video, video)   # in the commit messages
    # the first push skips CI; the second (always made, below) runs it once on the end state
    publish("BENCH 8.9, %s (%s): %d pass, %d fail. Written by the bench commands as each run ended; "
            "docs/bench_1225.md is the summary. Logs in captures/bench_1225. [skip ci]" % (
                label, take or "not filmed", n_pass, len(entries) - n_pass),
            files_of(entries) + extra + ["bench_results"], say)
    csvs = csvs_of(entries)
    if video == "video 2":
        m = marathon_counts() or {}
        csvs += [os.path.join(ROOT, d["capture"]) for d in (m.get("last") or {}).values() if d.get("capture")]
    seen, one_each = set(), []
    for c in csvs:                     # the run's folder keeps a hard link of each: convert one
        if os.path.basename(c) not in seen:
            seen.add(os.path.basename(c))
            one_each.append(c)
    csvs = one_each
    vcds = []
    for i, c in enumerate(csvs):
        if not os.path.exists(c):
            continue
        say("vcd %d/%d %s" % (i + 1, len(csvs), os.path.basename(c)))
        try:
            vcds.append(rel(csv_to_vcd_gz(c)))
        except Exception as e:  # noqa: BLE001
            say("  not converted: %s" % e)
    if not publish("%s: the AD3 recordings as edge-only VCDs (gzipped; every level change of every line)." % label,
                   vcds, say):
        git("commit", "-q", "--allow-empty", "-m", "%s: results written (no recordings to add)." % label)
        code, out = git("push", "-q", "origin", "HEAD")
        say("pushed" if code == 0 else "push failed, commit kept locally: %s" % out[-200:])


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["page"]:
        print(rel(page()))
        return 0
    if argv[:1] == ["vcd"] and len(argv) == 2:
        print(rel(csv_to_vcd_gz(argv[1])))
        return 0
    print(__doc__.split("\n\n")[-2])
    return 2


if __name__ == "__main__":
    sys.exit(main())
