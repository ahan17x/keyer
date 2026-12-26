import sys; sys.path.insert(0,"QA/test/qa/bench")
import sweep_decoded as z, sweep as sw, dmglib as d, round3 as r3, json, collections
bm=sw.bm; S="SCRATCH"
rows={r["id"]:r for r in json.load(open(bm.PLAN))["rows"]}
P=collections.defaultdict(set)
for f in "ab":
    for l in open(S+"/r3%s.jsonl"%f):
        r=json.loads(l)
        if r["passed"] and r["kind"]!="control" and (r["kind"]!="one line" or "2 u" in r["damage"] or "upside" in r["damage"]): P[r["check"]].add(r["damage"])
for pid in sorted(P):
    pins={bm.DIO[p]:n for n,p in bm.case_of(pid)["pins"].items()}
    r=d.load(sw.path_of(pid)); used=sorted(pins)
    ok,base=z.seen(rows[pid],r["t_end"],r["sigs"])
    for kind,what,s,te in r3.damages(r["sigs"],r["t_end"],used):
        if what in P[pid]:
            ok,now=z.seen(rows[pid],te,s)
            x=[t for t in base if t not in now]; y=[t for t in now if t not in base]
            w=what
            for k,n in pins.items(): w=w.replace("DIO %d "%k,"DIO %d (%s) "%(k,n))
            print("%-14s %-60s %s"%(pid,w,"same" if now==base else "%d texts for %d; gone %s; new %s"%(len(now),len(base),x[:2],y[:2]))[:330],flush=True)
print("finished")
