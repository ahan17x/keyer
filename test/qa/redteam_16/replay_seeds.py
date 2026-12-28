"""RT16: recompute LATENCY.md's sample statistics from the harness's seeds
(test/test_latency.py, read after the sweep) and the rule the sweep measured
on the RTL: pass-through delay = 2P - phase; answer delay = nP - phase with
n = 5 if e + 2 is the thread's slot else 6. P = 16666 ps (the harness's).
The answer rows need the parity of the first run's cycle e, which depends on
the harness's set-up; both are computed."""
import random

P = 16666
RUNS = 10000


def stats(d):
    m = sum(d) / len(d)
    sd = (sum((x - m) ** 2 for x in d) / len(d)) ** 0.5
    return round(min(d) / P, 4), round(max(d) / P, 4), round(m / P, 4), round(sd / P, 4)


def passrow(seed):
    r = random.Random(seed)
    d = []
    for _ in range(RUNS):
        r.randrange(3, 9)
        ph = r.randrange(1, P)
        d.append(2 * P - ph)
    return stats(d)


def answer(seed, tid, e0par):
    r = random.Random(seed)
    d, hist, e = [], {5: 0, 6: 0}, e0par
    first = True
    for _ in range(RUNS):
        g = r.randrange(8, 20)
        e = e + g if not first else e0par + g
        first = False
        ph = r.randrange(1, P)
        n = 5 if (e + 2) % 2 == tid else 6
        hist[n] += 1
        d.append(n * P - ph)
        e = e + n          # the output edge R_{e+n}; the next gap counts from it
    return hist, stats(d)


print("pass      seed 18001:", passrow(18001), " doc: (1.0002, 1.9996, 1.4948, 0.2868)")
print("pass_flip seed 18002:", passrow(18002), " doc: (1.0001, 1.9999, 1.5001, 0.2870)")
for tid, seed, doc in ((0, 18003, "5: 4,993, 6: 5,007; (4.0001, 5.9999, 5.0025, 0.5783)"),
                       (1, 18004, "5: 5,005, 6: 4,995; (4.0001, 5.9999, 5.0025, 0.5821)")):
    for p in (0, 1):
        print(f"answer t{tid} seed {seed} start parity {p}:", *answer(seed, tid, p), " doc:", doc)
