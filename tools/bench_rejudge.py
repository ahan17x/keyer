#!/usr/bin/env python3
"""The filmed bench runs judged again, without the board (QA F12 to F25).

    python3 tools/bench_rejudge.py [--only RUN,...] [--out FILE]

Every run of captures/bench_1225/results.jsonl marked `film` is judged
again with today's checks on the recordings that run kept next to its log
(captures/bench_1225/<run>_<stamp>_film/). One JSON line a run goes to
captures/bench_1225/rejudge.jsonl: the original result, the result now,
and what could not be judged again because the run did not keep it (tile
2's capture entries, the outboxes, the song's flags: those come from the
board, and the log's own line is read instead). docs/bench_1225.md shows
the two side by side (tools/bench_record.py page).

The full recordings (CSV) are on the bench machine only; git has each as
an edge-only .vcd.gz, which is what the sweep rows and the wire checks are
read from. 8.5-song and 8.8 need the melody file, which is not in the
repository (DECISIONS D-060); without it they are reported as not judged.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for _p in (HERE, os.path.join(HERE, "judges")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bench_record  # noqa: E402

OUT = os.path.join(bench_record.LOGS, "rejudge.jsonl")
SWEEP_ROWS = os.path.join(bench_record.LOGS, "rejudge_sweep_%s.jsonl")
SONG = os.path.join(ROOT, "captures", "song", "final2_45.mid")
ANSI = re.compile(r"\x1b[\[#][0-9;?]*[A-Za-z0-9]")


def sh(*argv):
    p = subprocess.run([sys.executable if argv[0] == "python" else argv[0]] + list(argv[1:]), cwd=ROOT,
                       capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def log_text(entry):
    with open(os.path.join(ROOT, entry["log"]), errors="replace") as f:
        return ANSI.sub("", f.read())


def kept(entry, *parts):
    return os.path.join(ROOT, entry["log"][:-len(".log")], *parts)


def recording(entry, name):
    """A kept recording: the CSV when this machine has it, else the edge-only copy in git."""
    for ext in (".csv", ".vcd.gz", ".vcd"):
        p = kept(entry, "captures", "wf", name + ext)
        if os.path.exists(p):
            return p
    return None


def last(out, n=1):
    return " / ".join(x.strip() for x in out.strip().splitlines()[-n:])[:400]


def j_ready(e):
    return None, "nothing recorded: the build's sha256, the tile count and the display's ACKs are in the log only"


def j_lines(e):
    import ad3_capture
    import bench_lines as bl
    path = kept(e, "captures", "wf", "lines.vcd.gz")
    path = path if os.path.exists(path) else recording(e, "lines")
    if not path:
        return None, "no recording kept"
    t_end, sigs = ad3_capture.read_capture(path)
    rows, ok = bl.judge(t_end, sigs)
    bad = ["DIO %d: %s" % (r[0], r[4]) for r in rows if not r[3]]
    return ok, ("16 lines, each toggling at its own rate from the start of the recording to its end (F14)" if ok
                else "; ".join(bad)[:400])


def _fault(e, pid):
    path = recording(e, "fault_%s" % pid)
    if not path or not path.endswith(".csv"):
        return None, "the full recording is not on this machine"
    code, out = sh("python", "tools/bench_faults.py", pid, "--csv", path)
    text = log_text(e)
    cap = "equal to the model's, entry for entry" in text and "NOT equal" not in text
    ok = code == 0 and cap
    return ok, ("AD3: %s. Tile 2's capture entries were not kept: the log's line says %s (F12)" % (
        last(out.replace("saved captures/bench/faults_%s.json" % pid, ""), 1),
        "equal to the model's, entry for entry" if cap else "NOT equal to the model's"))


def j_lin(e):
    return _fault(e, "lin")


def j_midi(e):
    return _fault(e, "midi")


def j_song(e):
    path = recording(e, "flip_song")
    plan = kept(e, "captures", "song", "flip_plan.json")
    if not path or not path.endswith(".csv") or not os.path.exists(SONG) or not os.path.exists(plan):
        return None, "needs the full recording and the melody file, which are on the bench machine only"
    code, out = sh("python", "tools/bench_faults.py", "--midi", SONG, "--csv", path)
    c1, o1 = sh("python", "tools/song.py", "check", path, "--plan", plan, "--midi-ch", "3")
    c2, o2 = sh("python", "tools/song.py", "check", path, "--plan", plan, "--midi-ch", "5")
    clean = c1 == 0 and "NOT OK" not in o1
    changed = "NOT OK" in o2 and "first mismatch" in o2
    text = log_text(e)
    cap = "equal to the model's, entry for entry" in text and "NOT equal" not in text
    flags = "song flags: none (all on time)" in text
    ok = code == 0 and clean and changed and cap and flags
    return ok, ("AD3: %s; clean copy %s; flipped copy %s. From the log, not kept: tile 2's capture %s, the song's "
                "flags %s" % ("one note changed, as the model's" if code == 0 else "NOT as the model's",
                              "as the plan" if clean else "NOT as the plan",
                              "one message changed" if changed else "not as predicted",
                              "equal to the model's" if cap else "NOT equal", "none" if flags else "NOT none"))


def j_delay(e):
    paths = [recording(e, "flip_delay_%d" % i) for i in range(1, 9)]
    paths = [p for p in paths if p]
    if not paths or not all(p.endswith(".csv") for p in paths):
        return None, "the full recordings are not on this machine"
    code, out = sh("python", "tools/bench_faults.py", "--delay-csv", *paths)
    m = re.search(r"each of the (\d+) recordings: .*?\(([\d, ]+) edges\)", out)
    return code == 0, ("%s recordings, uo5's edges %s, every one answered on DIO 3 and DIO 5 at 40 ns (F15)"
                       % m.groups() if code == 0 and m else last(out, 2))


def j_8_8(e):
    import evening as ev
    path = recording(e, "n3_mine")
    plan = kept(e, "captures", "song", "n3_mine_plan.json")
    if not path or not path.endswith(".csv") or not os.path.exists(plan):
        return None, "the full recording is not on this machine"
    text = log_text(e)
    vcd = os.path.join(bench_record.LOGS, "rejudge_n3.vcd")
    try:
        ev.can_vcd(path, vcd)
        code, out = sh("sigrok-cli", "-i", vcd, "-P", ev.CAN_DECODE[0], "-A", ev.CAN_DECODE[1])
    finally:
        if os.path.exists(vcd):
            os.remove(vcd)
    can_ok, can_note = ev.can_verdict(out, text)
    c2, o2 = sh("python", "tools/song.py", "check", path, "--plan", plan, "--midi-ch", "0", "--buz-ch", "1")
    song_ok = c2 == 0 and "NOT OK" not in o2
    board = "n3 OK" in text
    return (can_ok and code == 0 and song_ok and board,
            "%s (F13); song.py: %s (F17). From the log, not kept: the board run's own verdict, %s"
            % (can_note, ev.song_note(o2) if song_ok else "NOT as the plan", "n3 OK" if board else "NOT OK"))


def j_8_11(e):
    d = kept(e, "bench_results", "devices")
    if not os.path.isdir(d):
        return None, "no recording kept"
    code, out = sh("python", "tools/bench_devices.py", "--judge", d)
    return code == 0 and "devices OK" in out, last(out, 1) + " (the check is unchanged)"


def j_8_6(e):
    res = []
    for pid in ("ir_rc6", "tdm_audio", "wiegand", "flexray"):
        path = recording(e, "cat_%s" % pid)
        if not path or not path.endswith(".csv"):
            return None, "the full recordings are not on this machine"
        code, out = sh("python", "tools/bench_catalogue.py", pid, "--csv", path)
        m = re.search(r"\((\d+) edges\)", out)
        res.append((pid, code == 0 and "PASS" in out, "%s edges as the model's" % m.group(1) if m else last(out)))
    path = recording(e, "cat_sle44xx_loop")
    code, out = sh("python", "tools/bench_sle44xx.py", "--csv", path) if path else (1, "no recording")
    res.append(("sle44xx", code == 0 and "PASS" in out, "its check is unchanged (two tiles: no one-chip model run)"))
    return all(r[1] for r in res), "; ".join("%s %s (%s)" % (p, "pass" if ok else "FAIL", why) for p, ok, why in res) \
        + " (F18, F19)"


def j_sweep(e):
    import bench_marathon as bm
    d = kept(e, "captures", "wf")
    if not os.path.isdir(d):
        return None, "no recording kept (the run was interrupted and its files were recorded over)"
    stamp = os.path.basename(e["log"])[len("sweep_"):-len(".log")]
    rows_out = SWEEP_ROWS % stamp
    orig = kept(e, "captures", "bench", "marathon.jsonl")
    code = bm.rejudge(["--dir", d, "--results", orig, "--out", rows_out])
    rows = [json.loads(ln) for ln in open(rows_out)]
    n = dict(p=sum(r["result"] == "pass" for r in rows), f=sum(r["result"] == "fail" for r in rows),
             none=sum(r["result"] == "no recording" for r in rows))
    op = sum(r.get("original") == "pass" for r in rows)
    diff = ["%s %s, was %s" % (r["id"], r["result"], r["original"]) for r in rows
            if r["result"] in ("pass", "fail") and r.get("original") not in (None, r["result"])]
    with open(os.path.join(ROOT, "docs", "bench_marathon.json")) as f:
        pred = {x["id"]: x.get("expected") or x.get("prediction") for x in json.load(f)["rows"]}
    off = [r["id"] for r in rows if r["result"] != pred.get(r["id"])]
    ok = not off and n["none"] == 0 and len(rows) == 60
    cmp_rows = [r for r in rows if r.get("model_of")]
    cover = ("%d edges compared on %d rows, where the model has %d inside the recordings; %d edges of those "
             "recordings lie outside the comparison") % (
        sum(r["model_edges"] for r in cmp_rows), len(cmp_rows), sum(r["model_of"] for r in cmp_rows),
        sum(r["model_outside"] for r in cmp_rows))
    detail = ("%d rows judged again from their kept recordings: %d pass, %d fail%s (the run itself: %d pass, %d fail); "
              "%s. Each row has the case's own check and every line against the golden model, edge for edge "
              "(F18, F19, F25): %s. Rows: %s" % (
                  n["p"] + n["f"], n["p"], n["f"], "; %d rows have no recording" % n["none"] if n["none"] else "",
                  op, len(rows) - op, "rows that differ from the run: " + "; ".join(diff) if diff
                  else "no row differs from the run", cover, os.path.relpath(rows_out, ROOT)))
    return ok, detail


JUDGES = {"ready": j_ready, "lines": j_lines, "8.5-lin": j_lin, "8.5-midi": j_midi, "8.5-song": j_song,
          "8.5-delay": j_delay, "8.8": j_8_8, "8.11": j_8_11, "8.6": j_8_6, "sweep": j_sweep}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", default="", help="run names, comma separated (lines, 8.8, sweep, ...)")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args(argv)
    only = [x for x in a.only.split(",") if x]
    done = {}
    if only and os.path.exists(a.out):                  # a partial run keeps the other rows
        with open(a.out) as f:
            done = {d["log"]: d for d in map(json.loads, f)}
    changed = 0
    for e in bench_record.ledger():
        if e.get("take") != "film" or e["run"] not in JUDGES or (only and e["run"] not in only):
            continue
        t = time.time()
        try:
            ok, detail = JUDGES[e["run"]](e)
        except Exception as x:  # noqa: BLE001: one run's trouble is that run's line
            ok, detail = False, "%s: %s" % (type(x).__name__, str(x)[:300])
        res = "not judged again" if ok is None else "pass" if ok else "fail"
        row = dict(run=e["run"], start=e["start"], log=e["log"], original=e["result"], rejudged=res, detail=detail,
                   date=time.strftime("%Y-%m-%d %H:%M:%S"), seconds=round(time.time() - t, 1))
        done[e["log"]] = row
        diff = ok is not None and res != e["result"]
        changed += diff
        print("%s %-9s original %-4s now %-16s%s %s" % (e["start"][5:16], e["run"], e["result"], res,
                                                       " CHANGED" if diff else "", detail[:200]), flush=True)
    order = [e["log"] for e in bench_record.ledger()]
    with open(a.out, "w") as f:
        for k in sorted(done, key=order.index):
            f.write(json.dumps(done[k]) + "\n")
    print("%d runs; %d filmed results differ when judged again" % (len(done), changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
