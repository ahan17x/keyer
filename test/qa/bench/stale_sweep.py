"""F23: a filmed sweep that runs one row and passes on 59 rows of an earlier run
(QA, Q-010). bench_marathon.py's own run(), evening.py's own verdict; the
board and the AD3 replaced by the last recording of the row.
    python3 stale_sweep.py FW_COPY WF_DIR TMP
SPDX-License-Identifier: Apache-2.0"""
import io, json, os, sys, contextlib
os.chdir(sys.argv[1]); sys.path.insert(0, "tools"); wf, tmp = sys.argv[2:4]
import bench_marathon as bm, bench_record as br, evening as ev, types
plan = json.load(open(bm.PLAN)); ids = [r["id"] for r in plan["rows"] if r["mode"] == "record" or r["mode"] in bm.BUFFERS]
res = os.path.join(tmp, "marathon.jsonl")
with open(res, "w") as f:                       # an earlier day's practice on another build, all but wiegand
    for i in ids:
        if i != "wiegand": f.write(json.dumps(dict(id=i, build="another build", date="2026-12-20 10:00:00", result="pass")) + "\n")
bm.RESULTS = br.MARATHON_RESULTS = res
bm.bc.run_board = lambda case, args, name: (os.path.join(wf, name + ".csv"), [])
class R:
    notes = []
    def say(self, t=""): print(t)
    def sh(self, *c, env=None):
        a = [x for x in c[c.index("run") + 1:] if x not in ("--board", "--status")]
        b = io.StringIO()
        with contextlib.redirect_stdout(b): code = bm.run(a + ["--results", res])
        print(b.getvalue()); return code, b.getvalue()
ev.build = lambda *k: "keyer-s5-97-g24b0e02 N=3"; ev.waveforms_closed = ev.workspaces = ev.board = lambda *k: None; ev.port = lambda: "none"
ev.subprocess = types.SimpleNamespace(run=lambda *a, **k: types.SimpleNamespace(returncode=1))
r = R(); print("run_8_10 (bench sweep film) returns", ev.run_8_10(r)); print("\n".join(r.notes))
