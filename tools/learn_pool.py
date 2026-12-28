#!/usr/bin/env python3
"""The pool and the draw of the learning test (docs/LEARN.md sections 3 and 4).

  learn_pool.py pool          the pool, one id a line, with the facts the rule reads
  learn_pool.py draw R        the 20 drawn ids and the development order for randomness R

The rule (docs/LEARN.md 3): a judge of tools/judges/ is in the pool when
its rtl_case(), at the judge's RTL_CLK_HZ (60 MHz without one),
- has no line model (`models` is empty: nothing outside the chip drives a
  pin, Keyer only transmits),
- has a host message (`inbox` is not empty),
- fits a 256-word tile (no `max_words` above 256),
- names one to four pins that a tile can drive (uio 0-7, uo 18-23), the
  width of one capture group,
and it is not `uart`, the reference judge the rig is built on.

This file reads the judges' rtl_case() dictionaries and nothing else of
them.

SPDX-License-Identifier: Apache-2.0
"""
import glob
import hashlib
import importlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (HERE, os.path.join(HERE, "judges")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

N_DRAW = 20
REFERENCE = "uart"
TAG = "keyer-learn"
DRAW_R = "c5b31224fc25f271199dd04e1d4494a803d1656b244b4d3ecd8cf9086a3e2f58"   # round 35095612's randomness (docs/LEARN.md 10)


def judges():
    return sorted(os.path.basename(p)[len("test_judge_"):-3]
                  for p in glob.glob(os.path.join(HERE, "judges", "test_judge_*.py")))


def facts(jid):
    """What the rule reads of a judge: (clk_hz, models, inbox bytes, max_words,
    driven pins, input pins), or None without an rtl_case()."""
    import proto_judge as pj
    mod = importlib.import_module("test_judge_" + jid)
    if not hasattr(mod, "rtl_case"):
        return None
    clk = getattr(mod, "RTL_CLK_HZ", pj.CLOCKS[0])
    case = mod.rtl_case(clk)
    pins = sorted(case["pins"].values())
    return dict(clk_hz=int(clk), models=len(case["models"]), inbox=len(case["inbox"]),
                max_words=case.get("max_words", 256),
                tx=[p for p in pins if p < 8 or p >= 18],
                rx=[p for p in pins if 8 <= p < 18])


def in_pool(jid, f=None):
    f = f or facts(jid)
    return bool(f) and jid != REFERENCE and f["models"] == 0 and f["inbox"] > 0 \
        and f["max_words"] <= 256 and 1 <= len(f["tx"]) <= 4


def pool():
    return [j for j in judges() if in_pool(j)]


def key(R, jid):
    return hashlib.sha256(("%s|%s|%s" % (TAG, R, jid)).encode("ascii")).hexdigest()


def order(R, ids=None):
    """The pool in key order: the first N_DRAW are the test, the rest the
    development protocols in the order they may be taken."""
    return sorted(ids if ids is not None else pool(), key=lambda j: key(R, j))


def draw(R, ids=None):
    return order(R, ids)[:N_DRAW]


def seed(R, what, jid, n=0):
    """A 64-bit seed for the payloads of one protocol: what is "train" or
    "test"; n is the trial or recording group."""
    h = hashlib.sha256(("%s-%s|%s|%s|%d" % (TAG, what, R, jid, n)).encode("ascii")).digest()
    return int.from_bytes(h[:8], "big")


def main(argv=None):
    a = (argv or sys.argv)[1:]
    if a[:1] == ["pool"]:
        p = pool()
        for j in p:
            f = facts(j)
            print("%-16s clk %9d  inbox %2d  tx pins %s%s" % (
                j, f["clk_hz"], f["inbox"], f["tx"], ("  inputs %s" % f["rx"]) if f["rx"] else ""))
        print("%d in the pool of %d judges" % (len(p), len(judges())))
        return 0
    if a[:1] == ["draw"] and len(a) == 2:
        o = order(a[1])
        print("test (%d): %s" % (N_DRAW, ", ".join(o[:N_DRAW])))
        print("development order (%d): %s" % (len(o) - N_DRAW, ", ".join(o[N_DRAW:])))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
