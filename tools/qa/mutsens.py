#!/usr/bin/env python3
"""Mutation sensitivity of the QA fuzz farm: how many cycles of the farm's
generator it takes to see a single-line fault of the RTL at the pads.

The mutants are the hardware session's (tools/mutate.py: all_mutants(),
DEFAULT_FILES, applied by its prepare()). Each sampled mutant is applied
to a scratch copy of src/, the farm's Verilator harness is built from that
copy, and the farm's generator (tools/qa/fuzz.py: Gen, render, the model
through compare) is run on it with a FIXED list of run seeds, the same for
every mutant, until the first divergence of the pads or the budget.

    mutsens.py sample --n N --seed S --out list.json     (or --ids ID,... for chosen ones)
    mutsens.py run --list list.json [--shard I/N] [--budget-cycles C] [--budget-secs T]
                   --out results.jsonl [-j N] [--build-jobs N] [--run-seed R] [--run-cycles C]
                   [--work DIR] [--save-catches K] [--stop-after SECONDS] [--yield-cmd CMD]
    mutsens.py report results.jsonl... [--md FILE] [--list list.json]
    mutsens.py build ID --out DIR        (a mutant's harness, to replay a saved catch)

How the build is pointed at the mutated copy: build.sh finds src/ as
../../../src from its own directory, so `run` makes a mirror tree per
mutant (mutate.prepare() writes WORK/src with the mutant applied; the
tree gets copies of test/Makefile, test/qa/fuzz/build.sh and harness.cpp
and a link to macro/) and runs the mirror's build.sh. build.sh itself is
not edited and the repo's src/ is never written.

The run seeds: run k is seed R * 1,000,000 + k with the farm's own length
rule (fuzz.py _worker: a quarter, half or all of --run-cycles, chosen by
the seed), taken in order while the cycles generated so far are under
--budget-cycles. The list depends only on R, --run-cycles and the budget.

The model is the same for every mutant, and it is about 95 % of a fuzz
run's time (Python, about 19,000 cycles/s against the harness's 400,000).
So `run` first steps the model once per seed through fuzz.compare itself
(stop_at_first off, a trace and a recording Watch: the cycles compared,
the uo_out mask, the cycles left undefined) against the UNMUTATED
harness's pads, which is also the baseline: a seed on which the unmutated
design diverges is dropped from the list for every mutant. Each mutant's
pads are then compared with that stored expectation (the same rule as
compare: reset cycles and undefined cycles skipped, MISO masked where
compare masks it). A catch is confirmed by fuzz.check (the farm's own
compare, model and all) on the diverging run; a catch it does not confirm
is status `unconfirmed` (a fault of this tool), not `caught`.

Status: caught (the pads diverged; cycles = compared cycles up to the
first divergence, over the seed list in order), missed (no divergence in
the budget), timeout (--budget-secs ran out first; cycles = compared so
far), build_error (the mutant does not build: not caught), sim_error (the
harness failed on it), unconfirmed (above).

Mutants not sampled: those tools/mutate_equivalents.md lists, those
docs/mutation_full.jsonl records as proved `equivalent`, and those under
`ifdef KEYER_IMEM_FLOPS (the harness builds the macro configuration, as the
chip does, so their line is not in it).
"""

import argparse
import collections
import hashlib
import json
import multiprocessing as mp
import os
import pickle
import random
import shutil
import subprocess
import sys
import tempfile
import time
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import mutate as MU  # noqa: E402
import fuzz as F  # noqa: E402

FULL_JSONL = os.path.join(ROOT, "docs", "mutation_full.jsonl")


# ---------------------------------------------------------------- sample

def candidates():
    """mutate.py's mutants minus the excluded ones; (list, excluded counts)."""
    ms = MU.all_mutants(MU.DEFAULT_FILES)
    eq_doc = set(MU.documented_equivalents())
    eq_proved = set()
    if os.path.exists(FULL_JSONL):
        for line in open(FULL_JSONL):
            r = json.loads(line)
            if r.get("status") == "equivalent":
                eq_proved.add(r["id"])
    keep, ex = [], {"equivalents_md": 0, "proved_equivalent": 0, "define": 0}
    for m in ms:
        if m["id"] in eq_doc:
            ex["equivalents_md"] += 1
        elif m["id"] in eq_proved:
            ex["proved_equivalent"] += 1
        elif m["define"]:
            ex["define"] += 1
        else:
            keep.append(m)
    return ms, keep, ex


def stratified(mutants, n, seed):
    """n mutants, strata (file, operator), proportional allocation by largest
    remainder with at least one per stratum when n allows."""
    rng = random.Random(seed)
    strata = {}
    for m in mutants:
        strata.setdefault((m["file"], m["op"]), []).append(m)
    keys = sorted(strata)
    n = min(n, len(mutants))
    total = len(mutants)
    if n < len(keys):
        # fewer picks than strata: strata drawn by size, one mutant each
        pool = list(keys)
        chosen = []
        while len(chosen) < n:
            k = rng.choices(pool, weights=[len(strata[x]) for x in pool])[0]
            pool.remove(k)
            chosen.append(k)
        alloc = {k: (1 if k in chosen else 0) for k in keys}
    else:
        alloc = {k: 1 for k in keys}
        left = n - len(keys)
        rest = total - len(keys)
        quota = {k: left * (len(strata[k]) - 1) / rest if rest else 0 for k in keys}
        for k in keys:
            alloc[k] += int(quota[k])
        short = n - sum(alloc.values())
        for k in sorted(keys, key=lambda k: -(quota[k] - int(quota[k])))[:short]:
            alloc[k] += 1
    out = []
    for k in keys:
        out += rng.sample(strata[k], min(alloc[k], len(strata[k])))
    return sorted(out, key=lambda m: (m["file"], m["line"], m["col"], m["id"]))


def cmd_sample(a):
    allm, keep, ex = candidates()
    if a.ids:
        want = a.ids.split(",")
        byid = {m["id"]: m for m in allm}
        pick = [dict(byid[i]) for i in want]
    else:
        pick = [dict(m) for m in stratified(keep, a.n, a.seed)]
    # stratum sizes, for a catch rate weighted back to the whole population
    size, got = {}, {}
    for m in keep:
        size[(m["file"], m["op"])] = size.get((m["file"], m["op"]), 0) + 1
    for m in pick:
        got[(m["file"], m["op"])] = got.get((m["file"], m["op"]), 0) + 1
    for m in pick:
        k = (m["file"], m["op"])
        m["weight"] = size.get(k, 0) / got[k]
    meta = {"n": len(pick), "seed": a.seed, "mutants_total": len(allm), "eligible": len(keep),
            "excluded": ex, "files": MU.DEFAULT_FILES,
            "commit": _git("rev-parse", "HEAD"), "src_tree": _git("rev-parse", "HEAD:src")}
    with open(a.out, "w") as f:
        json.dump({"meta": meta, "mutants": pick}, f, indent=1)
    by = {}
    for m in pick:
        by[(m["file"], m["op"])] = by.get((m["file"], m["op"]), 0) + 1
    print(json.dumps(meta))
    for k in sorted(by):
        print("  %-24s %-6s %d" % (k[0], k[1], by[k]))
    return 0


def _git(*args):
    try:
        return subprocess.check_output(["git"] + list(args), cwd=ROOT, text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


# ---------------------------------------------------------------- build

def mirror(work, mt):
    """A tree for build.sh: WORK/src (mutate.prepare: src/ with the mutant
    applied), copies of the files build.sh reads, macro/ linked."""
    work = os.path.abspath(work)
    if os.path.commonpath([work, os.path.join(ROOT, "src")]) == os.path.join(ROOT, "src"):
        raise SystemExit("refusing to work inside src/")
    MU.prepare(work, mt)
    shutil.rmtree(os.path.join(work, "formal"), ignore_errors=True)
    fz = os.path.join(work, "test", "qa", "fuzz")
    os.makedirs(fz)
    shutil.copy(os.path.join(ROOT, "test", "Makefile"), os.path.join(work, "test", "Makefile"))
    for f in ("build.sh", "harness.cpp"):
        shutil.copy(os.path.join(ROOT, "test", "qa", "fuzz", f), os.path.join(fz, f))
    os.symlink(os.path.join(ROOT, "macro"), os.path.join(work, "macro"))
    return work


def build(work, mt, jobs, timeout=900):
    """(harness path or None, seconds, log tail)."""
    t0 = time.time()
    mirror(work, mt)
    obj = os.path.join(work, "obj")
    cmd = ["bash", os.path.join(work, "test", "qa", "fuzz", "build.sh"), obj, "-j", str(jobs)]
    st, out = MU.run_cmd(cmd, work, timeout, env=dict(os.environ))
    h = os.path.join(obj, "harness")
    secs = round(time.time() - t0, 1)
    if st != "ok" or not os.path.exists(h):
        log = ""
        if os.path.exists(obj + ".log"):
            log = open(obj + ".log", errors="replace").read()
        return None, secs, (st + ": " + (out + log)[-1500:])
    return h, secs, ""


# ---------------------------------------------------------------- seeds and expectations

def seed_list(run_seed, run_cycles, budget):
    """[(k, run seed, target cycles)] while the targets so far are under budget."""
    out, tot, k = [], 0, 0
    while tot < budget:
        rs = run_seed * 1_000_000 + k
        cyc = random.Random(rs).choice([run_cycles // 4, run_cycles // 2, run_cycles])
        out.append((k, rs, cyc))
        tot += cyc
        k += 1
    return out


def gen(rs, cyc):
    run = F.Gen(rs, cyc).build()
    return run, F.render(run)


class _Rec:
    w = None


class _RecWatch(F.Watch):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        _Rec.w = self


class _Trace(list):
    """compare() appends one entry per cycle out of reset, after its check
    and before the model steps, so the Watch's state here is the state the
    check saw: record the mask the check used (0 when undefined)."""

    def __init__(self, n):
        super().__init__()
        self.care = bytearray(3 * n)
        self.exp = bytearray(3 * n)

    def append(self, item):
        c, _seg, _ui, _ext, exp, _got = item
        w = _Rec.w
        if w.undefined is None:
            mask = 0xFE if w.miso_masked() else 0xFF
            self.care[3 * c:3 * c + 3] = bytes((mask, 0xFF, 0xFF))
            self.exp[3 * c:3 * c + 3] = bytes((exp[0] & mask, exp[1], exp[2]))


def expectation(rs, cyc, orig_harness):
    """Model pads, care masks and the baseline verdict for one seed, through
    fuzz.compare itself."""
    run, stim = gen(rs, cyc)
    out = F.run_rtl(stim, run.get("xinit"), orig_harness)
    n = len(stim) // 3
    tr = _Trace(n)
    saved = F.Watch
    F.Watch = _RecWatch
    try:
        res = F.compare(run, out, stim, stop_at_first=False, trace=tr)
    finally:
        F.Watch = saved
    exp, care = bytes(tr.exp), bytes(tr.care)
    div = _first_div(out, exp, care)
    assert care[1::3].count(0xFF) == res["compared"], "trace and compare disagree"
    return {"rs": rs, "cyc": cyc, "cycles": n, "exp": zlib.compress(exp, 1), "care": zlib.compress(care, 1),
            "compared": res["compared"],
            "baseline_div": div}


def _first_div(out, exp, care):
    """First cycle where (out & care) != exp, or None."""
    if len(out) != len(exp):
        return -1
    x = (int.from_bytes(out, "big") & int.from_bytes(care, "big")) ^ int.from_bytes(exp, "big")
    if x == 0:
        return None
    byte = len(exp) - 1 - (x.bit_length() - 1) // 8
    return byte // 3


def _cache_path(cache, rs, cyc):
    return os.path.join(cache, "exp_%d_%d.pkl" % (rs, cyc))


def _warm_one(args):
    rs, cyc, orig, cache = args
    p = _cache_path(cache, rs, cyc)
    if os.path.exists(p):
        e = pickle.load(open(p, "rb"))
        return rs, e["compared"], e["baseline_div"], 0.0
    t0 = time.time()
    e = expectation(rs, cyc, orig)
    with open(p + ".tmp", "wb") as f:
        pickle.dump(e, f, protocol=4)
    os.replace(p + ".tmp", p)
    return rs, e["compared"], e["baseline_div"], time.time() - t0


def _mut_one(args):
    """One seed on one mutant's harness: (rs, compared before the first
    divergence or all, divergence dict or None, error or None)."""
    rs, cyc, harness, cache = args
    e = pickle.load(open(_cache_path(cache, rs, cyc), "rb"))
    e["exp"], e["care"] = zlib.decompress(e["exp"]), zlib.decompress(e["care"])
    run, stim = gen(rs, cyc)
    try:
        out = F.run_rtl(stim, run.get("xinit"), harness)
    except (subprocess.CalledProcessError, OSError) as ex:
        return rs, 0, None, repr(ex)
    c = _first_div(out, e["exp"], e["care"])
    if c is None:
        return rs, e["compared"], None, None
    if c < 0:
        return rs, 0, None, "harness wrote %d bytes for %d" % (len(out), len(stim))
    care = e["care"]
    before = care[1:3 * c:3].count(0xFF)
    d = {"cycle": c, "model": ["%02X" % x for x in e["exp"][3 * c:3 * c + 3]],
         "rtl": ["%02X" % (out[3 * c + i] & care[3 * c + i]) for i in range(3)]}
    return rs, before, d, None


def src_key():
    """A key for the expectation cache: src/, the model (tools/keyer*.py,
    tools/legacy/), the farm and its harness. The workflow's actions/cache
    key hashes the same files."""
    import glob
    h = hashlib.sha256()
    pats = ["src/*", "tools/keyer*.py", "tools/legacy/*", "tools/qa/fuzz.py",
            "test/qa/fuzz/harness.cpp", "test/qa/fuzz/build.sh"]
    for pat in pats:
        for p in sorted(glob.glob(os.path.join(ROOT, pat))):
            if os.path.isfile(p):
                h.update(p[len(ROOT):].encode())
                h.update(open(p, "rb").read())
    return h.hexdigest()[:12]


# ---------------------------------------------------------------- run

def cmd_run(a):
    data = json.load(open(a.list))
    mutants = data["mutants"]
    if a.shard:
        i, n = (int(x) for x in a.shard.split("/"))
        mutants = [m for k, m in enumerate(mutants) if k % n == i]
    if a.only:
        want = set(a.only.split(","))
        mutants = [m for m in mutants if m["id"] in want]
    done = set()
    if a.resume and os.path.exists(a.out):
        for line in open(a.out):
            r = json.loads(line)
            if not r.get("meta"):
                done.add(r["id"])
    t_start = time.time()
    work = os.path.abspath(a.work or tempfile.mkdtemp(prefix="mutsens_"))
    os.makedirs(work, exist_ok=True)
    cache = os.path.abspath(a.cache or os.path.join(work, "cache_" + src_key()))
    os.makedirs(cache, exist_ok=True)
    catches = os.path.join(os.path.dirname(os.path.abspath(a.out)), "catches")
    yflag = os.path.join(work, "YIELD")
    if a.yield_cmd:
        F._yield_watch(a.yield_cmd, a.yield_every, work)

    seeds = seed_list(a.run_seed, a.run_cycles, a.budget_cycles)
    print("%d mutants, %d run seeds (%d to %d, %d target cycles)" % (
        len(mutants), len(seeds), seeds[0][1], seeds[-1][1], sum(s[2] for s in seeds)), flush=True)

    # the unmutated harness and the expectations (the baseline too)
    orig, bsecs, blog = build(os.path.join(work, "orig"), None, a.build_jobs)
    if orig is None:
        raise SystemExit("the unmutated design does not build:\n" + blog)
    t0 = time.time()
    base = {}
    model_secs = 0.0
    with mp.Pool(a.j) as p:
        for rs, comp, bdiv, secs in p.imap_unordered(_warm_one, [(rs, cyc, orig, cache) for _, rs, cyc in seeds]):
            base[rs] = (comp, bdiv)
            model_secs += secs
    bad = sorted(rs for rs, (_, d) in base.items() if d is not None)
    seeds = [s for s in seeds if s[1] not in bad]
    meta = {"meta": True, "shard": a.shard, "mutants": len(mutants), "run_seed": a.run_seed,
            "run_cycles": a.run_cycles, "budget_cycles": a.budget_cycles, "budget_secs": a.budget_secs,
            "seeds": len(seeds), "seed_compared": sum(base[s[1]][0] for s in seeds),
            "baseline_diverged": [[rs, base[rs][1]] for rs in bad], "orig_build_secs": bsecs,
            "expectation_wall_secs": round(time.time() - t0, 1), "model_cpu_secs": round(model_secs, 1),
            "jobs": a.j, "commit": _git("rev-parse", "HEAD"), "src_tree": _git("rev-parse", "HEAD:src")}
    print(json.dumps(meta), flush=True)
    log = open(a.out, "a")
    log.write(json.dumps(meta) + "\n")
    log.flush()
    if bad:
        print("WARNING: the unmutated design diverges on %d seeds (dropped): %s" % (len(bad), bad), flush=True)

    saved = len([f for f in os.listdir(catches)]) if os.path.isdir(catches) else 0
    with mp.Pool(a.j) as pool:
        for mt in mutants:
            if mt["id"] in done:
                continue
            if a.stop_after and time.time() - t_start > a.stop_after:
                print("stop-after reached; %s and the rest not run" % mt["id"], flush=True)
                break
            if os.path.exists(yflag):
                print("yielding (another branch's job waits); %s and the rest not run" % mt["id"], flush=True)
                break
            r = one_mutant(mt, a, work, cache, seeds, base, pool)
            if r["status"] == "caught" and saved < a.save_catches:
                os.makedirs(catches, exist_ok=True)
                run, _ = gen(r["div_seed"], r["div_run_cycles"])
                run["mutant"] = {k: mt[k] for k in ("id", "file", "line", "op", "before", "after", "text")}
                run["divergence"] = r["divergence"]
                run["replay"] = ("python3 tools/qa/mutsens.py build %s --out DIR && "
                                 "python3 tools/qa/fuzz.py replay THIS --harness DIR/obj/harness" % mt["id"])
                with open(os.path.join(catches, "catch_%s.json" % mt["id"]), "w") as f:
                    json.dump(run, f)
                saved += 1
            log.write(json.dumps(r) + "\n")
            log.flush()
            print("%-18s %-24s %4d %-5s %-11s %12s cycles %6.1f s" % (
                r["id"], r["file"], r["line"], r["op"], r["status"], "{:,}".format(r["cycles"]), r["secs"]),
                flush=True)
    log.close()
    if not a.keep_work:
        shutil.rmtree(os.path.join(work, "orig"), ignore_errors=True)
        if not a.work and not a.cache:
            shutil.rmtree(work, ignore_errors=True)
    return 0


def one_mutant(mt, a, work, cache, seeds, base, pool):
    r = {k: mt[k] for k in ("id", "file", "line", "col", "op", "before", "after")}
    r["mutated_line"] = mt["text"].strip()
    r["weight"] = mt.get("weight", 1.0)
    t0 = time.time()
    mwork = os.path.join(work, "m")
    harness, bsecs, blog = build(mwork, mt, a.build_jobs)
    r["build_secs"] = bsecs
    r.update(status=None, cycles=0, runs=0, div_seed=None, div_cycle=None, divergence=None, error=None)
    if harness is None:
        r.update(status="build_error", error=blog[-600:], secs=round(time.time() - t0, 1))
        shutil.rmtree(mwork, ignore_errors=True)
        return r
    t1 = time.time()
    status = "missed"
    # at most j runs in flight, taken in seed order; on a stop only those
    # already started are waited for
    window = collections.deque()
    todo = iter(seeds)

    def fill():
        while len(window) < a.j:
            s = next(todo, None)
            if s is None:
                return
            window.append((s, pool.apply_async(_mut_one, ((s[1], s[2], harness, cache),))))

    fill()
    while window:
        if time.time() - t1 > a.budget_secs:
            status = "timeout"
            break
        (k, rs, cyc), ar = window.popleft()
        rs2, comp, d, err = ar.get()
        assert rs2 == rs
        if err:
            r.update(error=err)
            status = "sim_error"
            break
        r["cycles"] += comp
        r["runs"] += 1
        if d:
            r.update(div_seed=rs, div_cycle=d["cycle"], divergence=d, div_run_cycles=cyc)
            status = "caught"
            break
        fill()
    for _, ar in window:
        ar.wait()
    if status == "caught" and not a.no_confirm:
        run, _ = gen(r["div_seed"], r["div_run_cycles"])
        res = F.check(run, harness)
        dv = res["divergence"]
        r["confirmed"] = bool(dv and dv["cycle"] == r["div_cycle"])
        if not r["confirmed"]:
            status = "unconfirmed"
            r["error"] = "fuzz.check: %s" % json.dumps(dv)
    r["status"] = status
    r["secs"] = round(time.time() - t0, 1)
    r["sim_secs"] = round(time.time() - t1, 1)
    shutil.rmtree(mwork, ignore_errors=True)
    return r


def cmd_build(a):
    ms = {m["id"]: m for m in MU.all_mutants(MU.DEFAULT_FILES)}
    if a.id not in ms:
        raise SystemExit("no mutant %s" % a.id)
    h, secs, log = build(a.out, ms[a.id], a.build_jobs)
    if h is None:
        print(log)
        return 1
    print(h)
    return 0


# ---------------------------------------------------------------- report

def _pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, int(round(q * (len(xs) - 1)))))]


def cmd_report(a):
    rows, metas = {}, []
    for fn in a.files:
        for line in open(fn):
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if r.get("meta"):
                metas.append(r)
            else:
                rows[r["id"]] = r
    rs = sorted(rows.values(), key=lambda r: (r["file"], r["line"], r["col"]))
    L = []
    L.append("# Fuzz farm mutation sensitivity\n")
    for m in metas:
        L.append("- shard %s: %d run seeds from %d (%s cycles compared on the unmutated design), budget %s cycles / "
                 "%s s per mutant; expectations %s s wall; unmutated design diverged on %d seeds; src %s" % (
                     m.get("shard"), m["seeds"], m["run_seed"] * 1_000_000,
                     "{:,}".format(m["seed_compared"]), "{:,}".format(m["budget_cycles"]), m["budget_secs"],
                     m["expectation_wall_secs"], len(m["baseline_diverged"]), (m.get("src_tree") or "?")[:10]))
    st = {}
    for r in rs:
        st[r["status"]] = st.get(r["status"], 0) + 1
    caught = [r for r in rs if r["status"] == "caught"]
    missed = [r for r in rs if r["status"] == "missed"]
    k = len(caught) + len(missed)
    L.append("\n**%d mutants**: %s. Caught %d of %d decided (%.1f %%).\n" % (
        len(rs), ", ".join("%s %d" % kv for kv in sorted(st.items())), len(caught), k,
        100.0 * len(caught) / k if k else 0))
    wc, wm = sum(r.get("weight", 1) for r in caught), sum(r.get("weight", 1) for r in missed)
    if wc + wm:
        L.append("Weighted by stratum (file, operator) size, the estimate for all eligible mutants: %.1f %% caught.\n"
                 % (100.0 * wc / (wc + wm)))
    cyc = [r["cycles"] for r in caught]
    if cyc:
        L.append("Compared cycles to the first divergence (caught): median %s, 90th percentile %s, max %s, min %s.\n"
                 % tuple("{:,}".format(x) for x in (_pct(cyc, 0.5), _pct(cyc, 0.9), max(cyc), min(cyc))))
        edges = [10_000, 100_000, 1_000_000, 10_000_000, 100_000_000]
        L.append("| caught within | mutants |\n|---|---|")
        for e in edges:
            L.append("| %s cycles | %d |" % ("{:,}".format(e), sum(1 for x in cyc if x <= e)))
        L.append("")
    for key, title in (("file", "File"), ("op", "Operator")):
        L.append("| %s | caught | missed | other | caught / decided | median cycles |\n|---|---|---|---|---|---|" % title)
        groups = {}
        for r in rs:
            groups.setdefault(r[key], []).append(r)
        for g in sorted(groups):
            c = [r for r in groups[g] if r["status"] == "caught"]
            m = [r for r in groups[g] if r["status"] == "missed"]
            o = len(groups[g]) - len(c) - len(m)
            L.append("| %s | %d | %d | %d | %s | %s |" % (
                g, len(c), len(m), o, "%.0f %%" % (100.0 * len(c) / (len(c) + len(m))) if c or m else "-",
                "{:,}".format(_pct([r["cycles"] for r in c], 0.5)) if c else "-"))
        L.append("")
    L.append("## Missed\n")
    if not missed:
        L.append("None.\n")
    for r in missed:
        L.append("- `%s` %s:%d (%s, %s -> %s, %s cycles): `%s`" % (
            r["id"], r["file"], r["line"], r["op"], r["before"], r["after"] or "(removed)",
            "{:,}".format(r["cycles"]), r["mutated_line"]))
    if a.list:
        notrun = [m for m in json.load(open(a.list))["mutants"] if m["id"] not in rows]
        if notrun:
            L.append("\n## Not run (stop-after, yield or a cancelled shard)\n")
            for m in notrun:
                L.append("- `%s` %s:%d %s" % (m["id"], m["file"], m["line"], m["op"]))
    other = [r for r in rs if r["status"] not in ("caught", "missed")]
    if other:
        L.append("\n## Not decided\n")
        for r in other:
            L.append("- `%s` %s:%d %s (%s cycles): %s" % (r["id"], r["file"], r["line"], r["status"],
                                                        "{:,}".format(r["cycles"]),
                                                        (r.get("error") or "").replace("\n", " ")[:200]))
    L.append("\n## Caught\n\n| id | file:line | op | cycles | run seed | cycle in run | secs |\n|---|---|---|---|---|---|---|")
    for r in sorted(caught, key=lambda r: r["cycles"]):
        L.append("| `%s` | %s:%d | %s | %s | %d | %d | %.1f |" % (
            r["id"], r["file"], r["line"], r["op"], "{:,}".format(r["cycles"]), r["div_seed"], r["div_cycle"],
            r["secs"]))
    text = "\n".join(L) + "\n"
    if a.md:
        with open(a.md, "w") as f:
            f.write(text)
    print(text)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample")
    s.add_argument("--n", type=int, default=60)
    s.add_argument("--ids", help="these ids instead of a sample (comma-separated)")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--out", required=True)
    r = sub.add_parser("run")
    r.add_argument("--list", required=True)
    r.add_argument("--shard")
    r.add_argument("--only", help="comma-separated ids from the list")
    r.add_argument("--budget-cycles", type=int, default=20_000_000)
    r.add_argument("--budget-secs", type=float, default=600)
    r.add_argument("--out", required=True)
    r.add_argument("-j", type=int, default=2)
    r.add_argument("--build-jobs", type=int, default=2)
    r.add_argument("--run-seed", type=int, default=1)
    r.add_argument("--run-cycles", type=int, default=400_000, help="as the cloud farm's rtl shards")
    r.add_argument("--work")
    r.add_argument("--cache", help="expectation cache (default under --work, keyed by src/ and the model)")
    r.add_argument("--keep-work", action="store_true")
    r.add_argument("--resume", action="store_true")
    r.add_argument("--save-catches", type=int, default=5)
    r.add_argument("--no-confirm", action="store_true")
    r.add_argument("--stop-after", type=float, default=0, help="start no mutant after this many seconds")
    r.add_argument("--yield-cmd")
    r.add_argument("--yield-every", type=float, default=300)
    rp = sub.add_parser("report")
    rp.add_argument("files", nargs="+")
    rp.add_argument("--md")
    rp.add_argument("--list", help="the sample, to list mutants with no result")
    b = sub.add_parser("build")
    b.add_argument("id")
    b.add_argument("--out", required=True)
    b.add_argument("--build-jobs", type=int, default=2)
    a = p.parse_args(argv)
    return {"sample": cmd_sample, "run": cmd_run, "report": cmd_report, "build": cmd_build}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
