"""F13b: evening.py's run_8_8 when this run's recording has no DIO 5 at all and an
earlier run's n3_mine.vcd is still there (QA, Q-010). The board, the AD3 and
the capture are stand-ins; every step after them is evening.py's own.
    python3 stale_vcd_8_8.py FW_COPY FILM_CSV FILM_PLAN     (about 10 min; writes in FW_COPY/captures)
SPDX-License-Identifier: Apache-2.0"""
import os, shutil, subprocess, sys
os.chdir(sys.argv[1]); sys.path.insert(0, "tools")
import evening as ev, ad3_capture as a
W = "captures/wf"; os.makedirs(W, exist_ok=True); os.makedirs("captures/song", exist_ok=True)
if not os.path.exists(W + "/n3_mine.vcd"):                  # what last night's 8.8 left behind
    t, s = a.read_capture(sys.argv[2]); a.write_vcd(W + "/n3_mine.vcd", t, {5: a.signal(s, "5")}); del t, s
class R:
    notes, take = [], "film"
    def say(self, t=""): print(t, flush=True)
    step = say
    def sh(self, *c, env=None):
        if "tools/bench_multi.py" in c: return 0, "n3 OK"
        c = [sys.executable if c[0] == "python" else c[0]] + list(c[1:])
        p = subprocess.run(c, capture_output=True, text=True); print("  exit %d: %s" % (p.returncode, (p.stdout + p.stderr).strip()[-160:].replace("\n", " / ")), flush=True)
        return p.returncode, p.stdout + p.stderr
def capture(r, name, *k):                                   # today's recording: no DIO 5 column
    subprocess.run(["cut", "-d,", "-f1-11,13-17", sys.argv[2]], stdout=open(W + "/n3_mine.csv", "w"), check=True)
    shutil.copy(sys.argv[3], "captures/song/n3_mine_plan.json")
ev.build = ev.waveforms_closed = ev.workspaces = ev.board = lambda *k: None
ev.capture, ev.finish_capture, ev.port = capture, lambda *k: None, lambda: "none"
r = R(); print("run_8_8 returns", ev.run_8_8(r)); print("\n".join(r.notes))
