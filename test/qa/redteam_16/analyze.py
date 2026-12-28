"""RT16: summarise lat_tb.v sweeps and compare with docs/LATENCY.md.

Each R line: dir e phi delay_ps cycles nchg. The prediction from SEMANTICS:
pass-through delay = 2T - phi exactly; answer delay = nT - phi with n = 5
when e + 2 is a slot of the answering thread (e = thread mod 2), else 6.
"""
import glob
import math
import os
import re
import statistics as st

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")


def load(name):
    runs, hdr, bad = [], None, []
    for line in open(os.path.join(OUT, name)):
        if line.startswith("# MODE"):
            hdr = dict(kv.split("=") for kv in line[2:].split())
        elif line.startswith("R "):
            d, e, phi, dl, n, nchg = map(int, line.split()[1:])
            runs.append((d, e, phi, dl, n, nchg))
        elif line.startswith("BAD"):
            bad.append(line.strip())
    return hdr, runs, bad


def summarise(name, thread=None):
    hdr, runs, bad = load(name)
    T = int(hdr["T"])
    mode = int(hdr["MODE"])
    th = int(hdr["THREAD"]) if thread is None else thread
    mism = 0
    hist = {}
    for d, e, phi, dl, n, nchg in runs:
        if mode == 0:
            want = 2
        else:
            want = 5 if (e + 2) % 2 == th else 6
        if dl != want * T - phi or nchg != 1:
            mism += 1
        hist[n] = hist.get(n, 0) + 1
    x = [dl / T for (_, _, _, dl, _, _) in runs]
    by_dir = {}
    for d, e, phi, dl, n, nchg in runs:
        by_dir.setdefault(d, []).append((e % 2, phi, dl))
    # rising and falling edges with the same (parity, phase) give the same delay?
    rf_diff = 0
    if 0 in by_dir and 1 in by_dir:
        r = {(p, phi): dl for p, phi, dl in by_dir[1]}
        f = {(p, phi): dl for p, phi, dl in by_dir[0]}
        rf_diff = sum(1 for k in r if k in f and r[k] != f[k])
    return dict(name=name, T=T, n=len(runs), hist=hist, mism=mism, bad=bad,
                min=min(x), max=max(x), mean=st.fmean(x), sd=st.pstdev(x),
                rf_diff=rf_diff, runs=runs)


def fmt(s):
    h = ", ".join(f"{k} cycles {v}" for k, v in sorted(s["hist"].items()))
    T = s["T"] / 1000
    return (f"{s['name']}: T={s['T']} ps, {s['n']} runs: {h}; mismatches vs "
            f"SEMANTICS prediction {s['mism']}; BAD {len(s['bad'])}; rise/fall differ {s['rf_diff']}\n"
            f"   clocks min {s['min']:.5f} max {s['max']:.5f} mean {s['mean']:.5f} sd {s['sd']:.5f}"
            f" | ns min {s['min']*T:.3f} max {s['max']*T:.3f} mean {s['mean']*T:.3f} sd {s['sd']*T:.3f}")


def z_sd(doc_sd, pop_sd, n=10000, width=1.0):
    # uniform: Var(s^2) ~ (mu4 - sigma^4)/n, mu4 = w^4/80, sigma^2 = w^2/12
    mu4 = width ** 4 / 80
    var_s2 = (mu4 - pop_sd ** 4) / n
    sd_s = math.sqrt(var_s2) / (2 * pop_sd)
    return (doc_sd - pop_sd) / sd_s


def main():
    doc = {  # LATENCY.md lines 45-48
        "pass_x0.txt": (1.0002, 1.9996, 1.4948, 0.2868, 1.0),
        "pass_x1.txt": (1.0001, 1.9999, 1.5001, 0.2870, 1.0),
        "answer_t0.txt": (4.0001, 5.9999, 5.0025, 0.5783, 2.0),
        "answer_t1.txt": (4.0001, 5.9999, 5.0025, 0.5821, 2.0),
    }
    for name, (dmin, dmax, dmean, dsd, w) in doc.items():
        s = summarise(name)
        print(fmt(s))
        pm, psd = s["mean"], s["sd"]
        print(f"   doc: min {dmin} max {dmax} mean {dmean} sd {dsd}; "
              f"doc mean z = {(dmean - pm) / (psd / 100):+.2f}, doc sd z = {z_sd(dsd, psd, width=w):+.2f}; "
              f"doc min inside (sweep min, 1+...)? {dmin >= s['min']}; doc max <= sweep max? {dmax <= s['max']}")
        if name.startswith("answer"):
            th = int(name[-5])
            par = {0: {}, 1: {}}
            for d, e, phi, dl, n, nchg in s["runs"]:
                par[e % 2][n] = par[e % 2].get(n, 0) + 1
            print(f"   thread {th}: e even -> {par[0]}, e odd -> {par[1]}")
    print()
    for f in sorted(glob.glob(os.path.join(OUT, "answer_tile*.txt")) + glob.glob(os.path.join(OUT, "*T16666.txt"))):
        print(fmt(summarise(os.path.basename(f))))
    print()
    tot = mism = badn = 0
    odd = []
    for f in sorted(glob.glob(os.path.join(OUT, "pins_*.txt"))):
        s = summarise(os.path.basename(f))
        tot += s["n"]; mism += s["mism"]; badn += len(s["bad"])
        if s["mism"] or s["bad"] or set(s["hist"]) != {2}:
            odd.append(fmt(s))
    print(f"pins: {len(glob.glob(os.path.join(OUT, 'pins_*.txt')))} (src, dst, xor) cases, {tot} runs, "
          f"mismatches {mism}, BAD {badn}")
    for o in odd:
        print("  ", o)
    print()
    for f in ("pulses_t0.txt", "pulses_t1.txt"):
        p = os.path.join(OUT, f)
        if not os.path.exists(p):
            continue
        ok = {}
        for line in open(p):
            m = re.match(r"P W=(\d+) L=(\d+) par=(\d) answers=(\d+)", line)
            if m:
                W, L, par, a = map(int, m.groups())
                ok.setdefault((W, L), []).append(a == 8)
        always = sorted(k for k, v in ok.items() if all(v))
        never_all = sorted(k for k, v in ok.items() if not all(v))
        print(f"{f}: (high W, low L) cycles answered for both parities: {always}")
        print(f"   some edge missed: {never_all}")


if __name__ == "__main__":
    main()
