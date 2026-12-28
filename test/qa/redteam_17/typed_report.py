import json, os
names = json.load(open("typed_names.json"))
def short(r):
    if r is None: return "MISSING"
    if "error" in r: return "error: " + r["error"].replace("\n", " ")[:90]
    if "_unparsed" in r or r.get("_exit") not in (None, 0): return "exit %s stderr: %s" % (r.get("_exit"), r.get("_stderr", "").strip().splitlines()[-1][:90] if r.get("_stderr") else "")
    f = r.get("flip"); 
    return "ok runs=%s flip=%s recv=%s caught=%s outcome=%s" % (r.get("runs"), f and (f.get("start"), f.get("width")), r.get("received") and bytes(r["received"])[:16], r.get("caught"), r.get("outcome"))
for n in names:
    print("==", n)
    p = "out_t_%s.json" % n
    if os.path.exists(p):
        r = json.load(open(p))["results"][0]; print("  pyodide :", short(r))
    else:
        log = open("log_t_%s.txt" % n).read()
        print("  pyodide : NO OUTPUT;", "FATAL (Pyodide fatal error: %s)" % ("Maximum call stack" if "Maximum call stack" in log else "?") if "fatal error" in log else log[-200:])
    for v in ("39", "313", "314"):
        p = "cli%s_t_%s.json" % (v, n)
        r = json.load(open(p))[0] if os.path.exists(p) else None
        print("  cli %-4s:" % v, short(r), "| exit", r and r["_exit"])
