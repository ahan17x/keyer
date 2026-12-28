"""F12's other half: bench_faults.py's verdict on damaged copies of the chip's
own capture (QA, Q-010). The captures are the model's, which the board's equalled.
    python3 chip_capture.py FW_COPY
SPDX-License-Identifier: Apache-2.0"""
import json, os, sys
os.chdir(sys.argv[1]); sys.path.insert(0, "tools"); sys.path.insert(0, "tools/judges")
import bench_faults as b
def tries(ent):
    n = len(ent); e = [list(x) for x in ent]
    yield "as captured", e
    yield "empty", []
    for k in (1, n // 2, n - 2): yield "entry %d gone" % k, e[:k] + e[k + 1:]
    for k in (1, n // 2): yield "entry %d twice" % k, e[:k + 1] + e[k:]
    for i in (0, 1):
        for k in (1, n // 2, n - 2):
            x = [list(q) for q in e]; x[k][i] ^= 1; yield "entry %d field %d low bit inverted (%s -> %s)" % (k, i, e[k], x[k]), x
    x = [list(q) for q in e]; x[1][0] = max(0, x[1][0] - 40); x[2][0] += 40; yield "one edge 40 cycles early", x
    x = [[min(4095, q[0] * 11 // 10), q[1]] for q in e]; yield "every time 10 % longer", x
    yield "first half only", e[:n // 2]
    yield "second half only", e[n // 2:]
for name, f, fn in (("8.5-lin", "faults_lin_model.json", b.capture_verdict), ("8.5-midi", "faults_midi_model.json", b.capture_verdict), ("8.5-song", "midi_flip_model.json", b.midi_capture_verdict)):
    p = json.load(open("captures/bench/" + f))
    print("==", name, len(p["capture"]), "entries", p["capture"][:3])
    for w, ent in tries(p["capture"]):
        try: ok, line = fn(ent, p)
        except Exception as ex: ok, line = False, "%s: %s" % (type(ex).__name__, ex)
        print("%-8s %-58s %s" % ("PASS" if ok else "fail", w, line[-75:]))
