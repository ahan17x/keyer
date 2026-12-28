"""Video 1's checks on damaged copies of its film recordings (QA, Q-010).

    DMG_FW=<fw checkout> DMG_REC=<fw worktree with captures/> python3 video1.py [check ...] [--out FILE]

Each check is the one tools/evening.py runs, called in this process with the
recording handed over in memory; what it needs from the board (tile 2's
capture, the outbox, the song's flags) is not judged here. The control is
the recording as made. Prints one line a damage and writes JSON lines.

SPDX-License-Identifier: Apache-2.0
"""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
FW, REC = os.environ["DMG_FW"], os.environ["DMG_REC"]
os.chdir(FW)
for p in (HERE, os.path.join(FW, "tools"), os.path.join(FW, "tools", "judges")):
    sys.path.insert(0, p)

import ad3_capture  # noqa: E402
import bench_catalogue as bc  # noqa: E402
import bench_devices as bd  # noqa: E402
import bench_faults as bf  # noqa: E402
import bench_lines as bl  # noqa: E402
import bench_results as br  # noqa: E402
import bench_sle44xx as bs  # noqa: E402
import dmglib as d  # noqa: E402
import song  # noqa: E402

B = os.path.join(REC, "captures", "bench_1225")
SONG = "captures/song/final2_45.mid"
NOW = [None]                      # what read_capture returns: {path or None: (t_end, sigs)}
SAMPLE = [None]
_real_read = ad3_capture.read_capture


def _read(path):
    return NOW[0].get(path) or NOW[0].get(None) or _real_read(path)


ad3_capture.read_capture = _read


def quiet(fn, *a):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = fn(*a)
        except SystemExit as e:
            code = e.code
        except Exception as e:  # noqa: BLE001: a traceback is a non-zero exit
            print("%s: %s" % (type(e).__name__, e))
            code = 99
    return code, out.getvalue()


def rec(run, name):
    return os.path.join(B, run, "captures", "wf", name + ".csv")


def lines(x, sigs, t_end, k):
    rows, ok = bl.judge(t_end, sigs)
    return ok, "; ".join("DIO %d %s" % (r[0], r[4]) for r in rows if not r[3])


def fault(pid):
    def f(x, sigs, t_end, k):
        NOW[0] = {None: (t_end, sigs)}
        code, out = quiet(bf.main, [pid, "--csv", x["path"]])
        return code == 0, "\n".join(out.strip().splitlines()[-4:-1])
    return f


def flip_song(x, sigs, t_end, k):
    NOW[0] = {None: (t_end, sigs)}
    bf.csv_sample_ns = lambda p: x["sample_ns"] * k
    code, out = quiet(bf.main, ["--midi", SONG, "--csv", x["path"]])
    x["last"] = out
    a, o1 = quiet(song.main, ["check", x["path"], "--plan", "captures/song/flip_plan.json", "--midi-ch", "3"])
    b, o2 = quiet(song.main, ["check", x["path"], "--plan", "captures/song/flip_plan.json", "--midi-ch", "5"])
    clean = a == 0 and "NOT OK" not in o1
    changed = "NOT OK" in o2 and "first mismatch" in o2
    return code == 0 and clean and changed, "bench_faults %s, song.py clean %s, changed %s" % (code, clean, changed)


def song_step2(x, sigs, t_end, k):
    """run_8_5_song's own second half alone."""
    NOW[0] = {None: (t_end, sigs)}
    a, o1 = quiet(song.main, ["check", x["path"], "--plan", "captures/song/flip_plan.json", "--midi-ch", "3"])
    b, o2 = quiet(song.main, ["check", x["path"], "--plan", "captures/song/flip_plan.json", "--midi-ch", "5"])
    return (a == 0 and "NOT OK" not in o1) and ("NOT OK" in o2 and "first mismatch" in o2), o2.strip()[-200:]


def multi(x, sigs, t_end, k):
    with tempfile.TemporaryDirectory() as t:
        v = os.path.join(t, "n3.vcd")
        # evening.py writes 1 ns units (sigrok then takes minutes: 45 s at 1 GS/s); the same
        # edges in 1 us units, the recording's step being 2 us, take seconds
        e = [(t // 1000, w) for t, w in ad3_capture.signal(sigs, "5")]
        with open(v, "w") as f:
            f.write("$timescale 1 us $end\n$scope module ad3 $end\n$var wire 1 ! dio5 $end\n"
                    "$upscope $end\n$enddefinitions $end\n")
            f.write("".join("#%d\n%d!\n" % x for x in e) + "#%d\n" % (t_end // 1000))
        p = subprocess.run(["sigrok-cli", "-i", v, "-P", "can:can_rx=dio5:nominal_bitrate=250000:sample_point=87.5",
                            "-A", "can=id:data:ack-slot:warnings"], capture_output=True, text=True)
    out = p.stdout + p.stderr
    ids = {h for _, h in re.findall(r"Identifier: (\d+) \((0x[0-9a-f]+)\)", out)}
    acks = out.count("ACK slot: ACK")
    warn = len(re.findall(r"(?i)warning|must be|error", out))
    can = p.returncode == 0 and acks > 0 and warn == 0 and ids == {"0x244", "0x245"}
    x["can"] = out
    NOW[0] = {None: (t_end, sigs)}
    c, o = quiet(song.main, ["check", x["path"], "--plan", x["plan"], "--midi-ch", "0", "--buz-ch", "1"])
    s = c == 0 and "NOT OK" not in o
    return can and s, "CAN %s: %d frames, %d warnings; song %s" % (can, acks, warn, s)


def table(r, sigs, k):
    """The recording as bench_results.Table, on its own sample grid."""
    t = br.Table()
    t.comments, t.header, t.names = list(r["comments"]), r["header"], list(sigs)
    t.rate, t.n, t.t_first = r["rate"] / k, r["n"], r["t_first"]
    p = 1e9 / t.rate
    t.edges = {n: [(int(round(x / p)), v) for x, v in e] for n, e in sigs.items()}
    return t


def devices(x, sigs, t_end, k):
    a = table(x["r"], sigs, k)
    b = x.get("stick_now") or x["stick_table"]
    old = br.read_any
    br.read_any = lambda p: a if p == "rec" else b
    try:
        code, out = quiet(lambda: 0 if bd.judge_files("rec", "stick", x["p"])[0] else 1)
    finally:
        br.read_any = old
    return code == 0, out.strip()


def catalogue(pid):
    def f(x, sigs, t_end, k):
        NOW[0] = {None: (t_end, sigs)}
        code, out = quiet(bc.main, [pid, "--csv", x["path"]])
        return code == 0 and "PASS" in out, out.strip()[-160:]
    return f


def sle(x, sigs, t_end, k):
    NOW[0] = {None: (t_end, sigs)}
    code, out = quiet(bs.main, ["--csv", x["path"]])
    return code == 0 and "PASS" in out, out.strip()[-160:]


S = "8_6_20261225_183304_film"
# check: (recording, function, the lines it reads, flips a line)
CHECKS = {
    "lines": (rec("lines_20261225_235848_film", "lines"), lines, list(range(13)), 4),
    "8.5-lin": (rec("8_5-lin_20261225_181525_film", "fault_lin"), fault("lin"), [3, 5, 6], 12),
    "8.5-midi": (rec("8_5-midi_20261225_181710_film", "fault_midi"), fault("midi"), [3, 5, 6], 12),
    "8.5-song": (rec("8_5-song_20261225_181831_film", "flip_song"), flip_song, [1, 3, 5, 6], 6),
    "8.5-song-step2": (rec("8_5-song_20261225_181831_film", "flip_song"), song_step2, [1, 3, 5], 0),
    "8.8": (rec("8_8_20261225_182319_film", "n3_mine"), multi, [0, 1, 5], 8),
    "8.11": (rec("8_11_20261225_183158_film", "devices_rec"), devices, [1, 2, 3, 4], 8),
    "8.6-ir_rc6": (rec(S, "cat_ir_rc6"), catalogue("ir_rc6"), None, 12),
    "8.6-tdm_audio": (rec(S, "cat_tdm_audio"), catalogue("tdm_audio"), None, 12),
    "8.6-wiegand": (rec(S, "cat_wiegand"), catalogue("wiegand"), None, 12),
    "8.6-flexray": (rec(S, "cat_flexray"), catalogue("flexray"), None, 12),
    "8.6-sle44xx": (rec(S, "cat_sle44xx_loop"), sle, None, 12),
}
RATES = (0.5, 2.0, 0.9, 1.1, 0.98, 1.02)


def pins_of(name):
    if name == "8.6-sle44xx":
        c = bs.loop_case(50_000_000)
    else:
        c = bc.get_case(bc.load_judge(name[4:]), 50_000_000)
    return [bc.BENCH_DIO[p] for p in c["pins"].values()]


def damages(sigs, t_end, used, nflip, seed):
    """(kind, what, sigs, t_end, time scale)."""
    yield "control", "as recorded", sigs, t_end, 1
    for v in (0, 1):
        yield "flat", "every line %d" % v, d.flat(sigs, range(16), v), t_end, 1
        for x in used:
            yield "flat", "DIO %d stuck at %d" % (x, v), d.flat(sigs, [x], v), t_end, 1
    seen = set()
    for x in used:
        for y in range(16):
            ex, ey = sigs[d.name_of(sigs, x)], sigs[d.name_of(sigs, y)]
            if x == y or ex == ey or len(ey) == 1:
                continue
            yield "wrong pin", "DIO %d carries DIO %d's line" % (x, y), d.move(sigs, x, y), t_end, 1
            if y in used and (y, x) not in seen:
                seen.add((x, y))
                yield "wrong pin", "DIO %d and DIO %d swapped" % (x, y), d.swap(sigs, x, y), t_end, 1
    for x in used:
        n = d.name_of(sigs, x)
        for i, (a, b) in enumerate(d.flips(sigs[n], nflip, "%s/%d" % (seed, x))):
            s = dict(sigs)
            s[n] = d.invert(sigs[n], a, b)
            yield "one bit", "DIO %d inverted %.2f to %.2f us" % (x, a / 1e3, b / 1e3), s, t_end, 1
        for y in used if nflip else ():
            if y == x:
                continue
            for a, b, pol in d.across(sigs[n], sigs[d.name_of(sigs, y)], 4, "%s/%d/%d" % (seed, x, y)):
                s = dict(sigs)
                s[n] = d.invert(sigs[n], a, b)
                yield "clocked bit", "DIO %d inverted across a %s of DIO %d, %.2f to %.2f us" % (
                    x, "rise" if pol else "fall", y, a / 1e3, b / 1e3), s, t_end, 1
    for k in RATES:
        te, s = d.scale(sigs, t_end, k)
        yield "wrong rate", "all lines, time x%g" % k, s, te, k
    es = sorted(t for x in used for t, _ in sigs[d.name_of(sigs, x)][1:])
    for q in (0.25, 0.5, 0.9, 0.99):
        t = es[int(len(es) * q)]
        yield "cut", "ends after %d %% of the edges, then nothing" % (q * 100), d.cut(sigs, t), t_end, 1
    for x in used:
        e = [t for t, _ in sigs[d.name_of(sigs, x)][1:]]
        for q in (0.1, 0.5, 0.9):
            if len(e) > 3:
                yield "line dies", "DIO %d stops after %d %% of its edges" % (x, q * 100), \
                    d.cut(sigs, e[int(len(e) * q)], x), t_end, 1


def main(argv):
    out = open(argv[argv.index("--out") + 1], "a") if "--out" in argv else None
    want = [a for a in argv if a in CHECKS] or list(CHECKS)
    for name in want:
        path, fn, used, nflip = CHECKS[name]
        used = used or pins_of(name)
        r = d.load(path)
        x = dict(path=path, r=r, sample_ns=r["sample_ns"], plan="captures/song/n3_mine_plan.json")
        if name == "8.8":
            x["plan"] = os.path.join(os.path.dirname(os.path.dirname(path)), "song", "n3_mine_plan.json")
        if name == "8.11":
            x["p"] = bd.plan()
            sr = d.load(path.replace("devices_rec", "devices_stick"))
            x["stick_table"] = table(sr, sr["sigs"], 1)
        n = bad = 0
        for kind, what, s, te, k in damages(r["sigs"], r["t_end"], used, nflip, name):
            ok, text = fn(x, s, te, k)
            n += 1
            if kind == "control":
                print("%-15s control %s  (%s)" % (name, "pass" if ok else "FAIL", " / ".join(text.splitlines())[:150]), flush=True)
            elif ok:
                bad += 1
                print("%-15s STILL PASSES  %-10s %s" % (name, kind, what), flush=True)
            if out:
                out.write(json.dumps(dict(check=name, kind=kind, damage=what, passed=bool(ok), text=text[-400:])) + "\n")
                out.flush()
        print("%-15s %d damages, %d still pass" % (name, n - 1, bad), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
