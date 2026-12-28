"""Round 5 on the other fixed checks (QA, 2026-12-28): F12, F13, F14, F15,
F23, F24, with damage their fixes and tests have not seen.

    python3 test/qa/bench/round5_video1.py REC PART    (REC: the fw worktree, which has
    captures/bench_1225 with the full recordings; PART: logic, lines, delay, lin, midi)

SPDX-License-Identifier: Apache-2.0
"""
import contextlib, io, json, os, sys
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
REC, PART = os.path.abspath(sys.argv[1]), sys.argv[2]
ROOT = os.environ.get("ROOT", ROOT); os.chdir(ROOT); sys.path[:0] = [HERE, ROOT + "/tools", ROOT + "/tools/judges"]
import ad3_capture, bench_faults as bf, bench_lines as bl, bench_replay as brp, dmglib as d, evening as ev
B = REC + "/captures/bench_1225/"
def say(check, what, ok, want=False, note=""):
    print("%-6s %-8s %-66s %s %s" % ("ok" if bool(ok) == want else "WRONG", check, what, "pass" if ok else "fail", str(note)[:110]), flush=True)
def dio(s, n): return d.name_of(s, n)

if PART == "logic":
    for name in ("lin", "midi"):
        p = json.load(open(REC + "/captures/bench/faults_%s_model.json" % name)); e = [list(x) for x in p["capture"]]; n = len(e)
        t = lambda w, x, want=False: say("F12 " + name, w, bf.capture_verdict(x, p)[0], want)
        t("as captured", e, True)
        x = [list(q) for q in e]; x[2][0] += 1; t("one entry 1 cycle long", x)
        x = [list(q) for q in e]; x[1], x[2] = x[2], x[1]; t("two entries swapped", x)
        t("idle entry of the other level at the end", e + [[4095, e[-1][1] ^ 1]])
        t("the capture sent twice", e + e)
        t("the last entry missing", e[:-1])
        x = [list(q) for q in e]
        for q in x[:-1]: q[1] ^= 4
        t("a third line's bit wrong all along", x)
    run = "tile 0: 31 frames of 0x244 pushed, 31 sent\ntile 1: 31 frames of 0x245 pushed, 31 sent\n"
    def sig(fr): return "".join("can-1: Identifier: 580 (%s)\ncan-1: Data byte 0: 0x%02x\ncan-1: ACK slot: %s\n" % (i, b, a) for i, b, a in fr)
    good = [(i, k, "ACK") for k in range(1, 32) for i in ("0x244", "0x245")]
    t = lambda w, fr, r=run, want=False: say("F13", w, ev.can_verdict(sig(fr) if isinstance(fr, list) else fr, r)[0], want)
    t("62 frames as sent", good, want=True)
    t("one frame in the middle missing", good[:30] + good[31:]); t("one frame twice", good[:30] + good[29:])
    t("two frames of a tile in the wrong order", good[:10] + [good[12], good[11], good[10]] + good[13:])
    t("last frame NACKed", good[:-1] + [("0x245", 31, "NACK")]); t("one byte wrong", good[:5] + [("0x245", 9, "ACK")] + good[6:])
    t("a foreign frame", good + [("0x123", 1, "ACK")])
    t("no frame on the wire, the run says 0 sent by both", [], run.replace("31 sent", "0 sent"))
    t("no frame on the wire, 31 pushed and 0 sent", "", run.replace("31 sent", "0 sent"))
    t("the run says more sent than pushed frames exist", good, run.replace("31 sent", "32 sent"))
    w = [("Address write: 3C", "Write", "ACK", "Data write: %02X" % k, "ACK") for k in range(5)]
    t = lambda x, a, b, want=w, exp=False: say("F24", x, brp.compare_verdict(a, b, a == b, want)[0], exp)
    t("as written", w, w, exp=True); t("both lack the last write", w[:-1], w[:-1]); t("both have an extra write", w + w[:1], w + w[:1])
    t("same wrong byte in both", w[:2] + [w[3]] + w[3:], w[:2] + [w[3]] + w[3:]); t("nothing was to be written, nothing was", [], [], [])
elif PART == "lines":
    r = d.load(B + "lines_20261225_235848_film/captures/wf/lines.csv"); s, te = r["sigs"], r["t_end"]
    j = lambda w, s2, t2=te, want=False: say("F14", w, bl.judge(t2, s2)[1], want)
    j("as recorded", s, want=True)
    for x in (0, 5, 12):
        n = dio(s, x); e = s[n]; k = len(e) // 2; g = e[k + 1][0] - e[k][0]
        j("DIO %d: one edge lost (one gap doubled, the next level wrong)" % x, dict(s, **{n: d.norm(e[:k] + e[k + 1:])}))
        j("DIO %d: one runt pulse, 3 samples" % x, dict(s, **{n: d.invert(e, e[k][0] + g // 3, e[k][0] + g // 3 + 3 * r["sample_ns"])}))
        j("DIO %d: dead for the last 1 %%" % x, dict(s, **{n: [q for q in e if q[0] < te * .99]}))
        j("DIO %d: upside down" % x, dict(s, **{n: [(t, v ^ 1) for t, v in e]}))
    j("DIO 3 and DIO 5 crossed", d.swap(s, 3, 5)); j("DIO 7 carries DIO 6", d.move(s, 7, 6))
    j("the recording is only 1 ms long", {n: [q for q in e if q[0] < 1e6] for n, e in s.items()}, 1e6)
elif PART == "delay":
    f = [B + "8_5-delay_20261225_182259_film/captures/wf/flip_delay_%d.csv" % i for i in (1, 2, 3, 4)]
    real = {p: ad3_capture.read_capture(p) for p in f}; now = dict(real); ad3_capture.read_capture = lambda p: now[p]
    def j(w, want=False, files=f):
        with contextlib.redirect_stdout(io.StringIO()): ok = bf.midi_delay_judge(files, 50_000_000)[0]
        say("F15", w, ok, want)
    j("as recorded", True)
    def one(i, fn): now.clear(); now.update(real); t, s = real[f[i]]; now[f[i]] = (t, fn({k: list(v) for k, v in s.items()}))
    n3, n5, n6 = (dio(real[f[0]][1], x) for x in (3, 5, 6))
    one(1, lambda s: dict(s, **{n3: s[n3][:-1]})); j("recording 2: DIO 3 without its last edge")
    one(2, lambda s: dict(s, **{n5: s[n5][:1] + [(t + 30, v) for t, v in s[n5][1:]]})); j("recording 3: DIO 5 three samples late")
    one(2, lambda s: dict(s, **{n3: s[n6], n5: s[n6]})); j("recording 3: DIO 3 and 5 carry uo5 itself, no delay")
    one(0, lambda s: dict(s, **{n6: s[n6][:1], n3: s[n3][:1], n5: s[n5][:1]})); j("recording 1 flat on all three")
    one(0, lambda s: d.swap(s, 3, 6)); j("recording 1: DIO 3 and DIO 6 crossed")
    one(3, lambda s: dict(s, **{n3: d.invert(s[n3], s[n3][2][0] + 2000, s[n3][2][0] + 4000)})); j("recording 4: an extra pulse on DIO 3 that uo5 did not make")
    now.clear(); now.update(real); j("the same recording four times", files=[f[0]] * 4); j("one recording only", files=f[:1])
else:
    import glob
    p = glob.glob(B + "8_5-%s_2026*_film/captures/wf/fault_%s.csv" % (PART, PART))[0]
    r = d.load(p); s, te = r["sigs"], r["t_end"]; st = r["sample_ns"]; cur = [None]
    ad3_capture.read_capture = lambda q: cur[0]; os.makedirs(ROOT + "/captures/bench", exist_ok=True)
    def j(w, s2, want=False):
        cur[0] = (te, s2); o = io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(o):
            try: c = bf.main([PART, "--csv", p])
            except SystemExit as x: c = x.code
            except Exception as x: c = 99; print(x)
        say("F12 " + PART, w, c == 0, want, " / ".join(o.getvalue().strip().splitlines()[-3:-1])[-110:])
    n3, n5 = dio(s, 3), dio(s, 5); a, b = s[n3], s[n5]
    j("as recorded", s, True)
    dif = sorted(set(a) ^ set(b)); lo, hi = dif[0][0], dif[-1][0]
    j("DIO 5 upside down", dict(s, **{n5: [(t, v ^ 1) for t, v in b]}))
    j("DIO 3 and DIO 5 swapped: the clean copy is the flipped one", d.swap(s, 3, 5))
    j("the flip half as long", dict(s, **{n5: d.invert(a, lo, (lo + hi) / 2)}))
    j("the flip 5 samples late", dict(s, **{n5: d.invert(a, lo + 5 * st, hi + 5 * st)}))
    j("a second flip of 3 samples, 1 ms later", dict(s, **{n5: d.invert(b, hi + 1e6, hi + 1e6 + 3 * st)}))
    j("both copies equally wrong 1 ms later", dict(s, **{n3: d.invert(a, hi + 1e6, hi + 1.05e6), n5: d.invert(b, hi + 1e6, hi + 1.05e6)}))
print("done", PART)
