# Red team 6 note (a): SERCFG from thread 1 at every slot of a mode-3 frame
# sent by thread 0 on tile 0, model against RTL (tools/qa/fuzz.py replay).
# Run from the repo root: python3 test/qa/redteam_06/sercfg_sweep.py HARNESS OUTDIR LO HI

import json, sys, subprocess, itertools
sys.path.insert(0, "tools/qa"); sys.path.insert(0, "tools")
import fuzz, keyerasm
H = sys.argv[1]; OUT = sys.argv[2]; lo, hi = int(sys.argv[3]), int(sys.argv[4])
def prog(T, cfg, d, cpol):
    t0 = ["    ldi r0, %d" % T, "    sett r0", "    ldi r1, %d" % cfg, "    sercfg r1",
          "    %s uio0" % ("set" if cpol else "clr"), "    oen uio0", "    oen uio1",
          "    seri 165", "    seri 90", "    seri 255", "    serwt", "    serst r3", "    pushnb r3",
          "    serrxt r4" if False else "    serst r3", "    pushnb r3", "    halt"]
    t1 = ["    ldi r1, %d" % cfg, "    delay %d" % d, "    sercfg r1", "    serst r6", "    pushnb r6",
          "    serrx r5", "    pushnb r5", "    serst r6", "    pushnb r6", "    halt"]
    a, _, _ = keyerasm.assemble("\n".join(t0)); b, _, _ = keyerasm.assemble("\n".join(t1))
    return keyerasm.to_list(a, max(a) + 1), keyerasm.to_list(b, max(b) + 1)
found = []
for T, cpol, cpha, d in itertools.product([1, 2, 3], [0, 1], [0, 1], range(lo, hi)):
    cfg = 3 | cpol << 2 | cpha << 3 | 1 << 4 | 0 << 6          # mode 3, k = 0 (bit meanings per 15.8 as the generator uses them)
    w0, w1 = prog(T, cfg, d, cpol)
    G = fuzz.Gen(0, 1000); G.ev = [["r", 5]]
    G.coresel(1); G.load(0, w0); G.load(0x100, w1)
    G.wr(fuzz.R_PC0 + 1, [0x00, 1])
    G.wr(fuzz.R_CTRL, [3]); G.gap(1500)
    G.rd(fuzz.R_OUTBOX0, 4); G.rd(fuzz.R_OUTBOX1, 6)
    run = {"seed": 0, "xinit": None, "prefix": 0, "events": G.ev, "noise": [[0, 0, 255]], "allow": list(fuzz.KNOWN)}
    p = "%s/sc_%d_%d_%d_%d.json" % (OUT, T, cpol, cpha, d)
    json.dump(run, open(p, "w"))
    r = subprocess.run(["python3", "tools/qa/fuzz.py", "replay", p, "--harness", H], capture_output=True, text=True)
    try:
        dv = json.loads(r.stdout).get("divergence")
    except Exception:
        dv = "error " + r.stderr[-200:]
    if dv:
        print(T, cpol, cpha, d, dv, flush=True)
