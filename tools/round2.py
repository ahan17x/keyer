#!/usr/bin/env python3
"""Round 2 (docs/ROUND2.md): the pool, the draw and the table.

The pool is the table of docs/ROUND2.md section 2, one row per protocol,
numbered. The draw is section 3's rule applied to one drand round. The
results are docs/round2_results.json, one entry per protocol worked, in the
order of the draw; `write` renders them into docs/ROUND2.md.

  python3 tools/round2.py pool             the numbered pool
  python3 tools/round2.py fetch            the round's value from both relays, checked
  python3 tools/round2.py draw [R]         the order for R (default: the recorded value)
  python3 tools/round2.py counts           the counts, from the results file
  python3 tools/round2.py write            render the draw and the results into ROUND2.md
"""

import hashlib
import json
import os
import re
import sys
import time
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "ROUND2.md")
RESULTS = os.path.join(ROOT, "docs", "round2_results.json")
CHAIN = "52db9ba70e0cc0f6eaf7803dd07447a1f5477735fd3f661792ba94600c84e971"   # drand quicknet (R1)
GENESIS, PERIOD = 1692803367, 3
RELAYS = ("https://api.drand.sh", "https://drand.cloudflare.com")
SIZE = 40
REASONS = ("memory", "rate", "crc", "coding", "pins", "judge", "other")      # F-004's list


def doc():
    with open(DOC) as f:
        return f.read()


def pool(text=None):
    """[{n, id, pyid, name}] from section 2's table."""
    sec = re.split(r"(?m)^## ", text or doc())
    sec = next(s for s in sec if s.startswith("2. "))
    out = [{"n": int(n), "id": i, "pyid": i.replace("-", "_"), "name": name.strip()}
           for n, i, name in re.findall(r"(?m)^\| (\d+) \| `([^`]+)` \| ([^|]+) \|", sec)]
    if [e["n"] for e in out] != list(range(1, len(out) + 1)):
        raise ValueError("the pool is not numbered 1 to %d" % len(out))
    return out


def the_round(text=None):
    return int(re.search(r"\| \*\*Round\*\* \| \*\*(\d+)\*\* \|", text or doc()).group(1))


def round_time(r):
    return GENESIS + (r - 1) * PERIOD


def key(R, n):
    return hashlib.sha256(("keyer-round2|%s|%d" % (R, n)).encode("ascii")).hexdigest()


def order(R, size):
    """Every pool number, in the order of section 3's rule."""
    if not re.fullmatch(r"[0-9a-f]{64}", R):
        raise ValueError("R must be 64 lowercase hex characters")
    return sorted(range(1, size + 1), key=lambda n: key(R, n))


def recorded(text=None):
    """(signature, R) as section 5 records them, or None before the round."""
    t = text or doc()
    s = re.search(r"\| Signature \| `([0-9a-f]{96})` \|", t)
    r = re.search(r"\| Randomness `R` \| `([0-9a-f]{64})` \|", t)
    return (s.group(1), r.group(1)) if s and r else None


def drawn(text=None):
    """The 40 protocols of the round, in order: pool()'s entries with `order`."""
    got = recorded(text)
    if got is None:
        raise ValueError("the round's value is not recorded in docs/ROUND2.md yet")
    p = pool(text)
    return [dict(p[n - 1], order=i) for i, n in enumerate(order(got[1], len(p))[:SIZE], 1)]


def fetch(r):
    """The round's (signature, randomness), equal at both relays and checked."""
    got = []
    for relay in RELAYS:
        # plain curl: a relay answers 403 to Python's urllib
        got.append(json.loads(subprocess.check_output(
            ["curl", "-sSf", "-m", "30", "%s/%s/public/%d" % (relay, CHAIN, r)])))
    a, b = got
    if any(a[k] != b[k] for k in ("round", "signature", "randomness")) or a["round"] != r:
        raise ValueError("the relays disagree: %r" % got)
    if hashlib.sha256(bytes.fromhex(a["signature"])).hexdigest() != a["randomness"]:
        raise ValueError("randomness is not SHA-256 of the signature")
    return a["signature"], a["randomness"]


def results():
    if not os.path.exists(RESULTS):
        return []
    with open(RESULTS) as f:
        return json.load(f)


def counts(res=None):
    res = results() if res is None else res
    fails = {}
    for e in res:
        if e["status"] != "pass":
            fails[e["reason"]] = fails.get(e["reason"], 0) + 1
    return {
        "worked": len(res),
        "first_landed": sum(e["first"] == "pass" for e in res),
        "first_corrected": sum((e.get("first_corrected") or e["first"]) == "pass" for e in res),
        "passed": sum(e["status"] == "pass" for e in res),
        "fails": fails,
    }


def table(res=None):
    res = {e["order"]: e for e in (results() if res is None else res)}
    out = ["| Order | No. | Protocol | First try | After fixes | Hand-ins | Reason | Words 60 / 50 | RTL | Gate level | SDF, 3 corners |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for d in drawn():
        e = res.get(d["order"], {})
        first = e.get("first", "")
        if e.get("first_corrected") and e["first_corrected"] != first:
            first += " (judge at fault; the same hand-in then: %s)" % e["first_corrected"]
        out.append("| %d | %d | `%s` | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            d["order"], d["n"], d["id"], first, e.get("status", ""), e.get("handins", ""),
            e.get("reason", ""), e.get("words", ""), e.get("rtl", ""), e.get("gl", ""), e.get("sdf", "")))
    return "\n".join(out)


def count_lines(res=None):
    c = counts(res)
    f = ", ".join("%s %d" % (k, c["fails"][k]) for k in REASONS if c["fails"].get(k)) or "none"
    return "\n".join([
        "| Count | |", "|---|---|",
        "| Protocols worked | %d of %d |" % (c["worked"], SIZE),
        "| Passed on the first try, as it landed | %d |" % c["first_landed"],
        "| First hand-in passes once a faulty judge is corrected | %d |" % c["first_corrected"],
        "| Passed after fixes | %d |" % c["passed"],
        "| Not passed, by reason | %s |" % f])


def _between(text, tag, body):
    a, b = "<!-- %s -->" % tag, "<!-- /%s -->" % tag
    i, j = text.index(a) + len(a), text.index(b)
    return text[:i] + "\n" + body + "\n" + text[j:]


def render(text=None):
    text = text or doc()
    lst = ["| Order | No. | Id | Protocol |", "|---|---|---|---|"]
    lst += ["| %d | %d | `%s` | %s |" % (d["order"], d["n"], d["id"], d["name"]) for d in drawn(text)]
    text = _between(text, "order", "\n".join(lst))
    text = _between(text, "counts", count_lines())
    return _between(text, "table", table())


def main(argv):
    cmd = argv[0] if argv else ""
    if cmd == "pool":
        for e in pool():
            print("%3d %-16s %s" % (e["n"], e["id"], e["name"]))
    elif cmd == "fetch":
        r = the_round()
        if time.time() < round_time(r):
            print("round %d starts at %s" % (r, time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(round_time(r)))))
            return 1
        sig, R = fetch(r)
        print("fetched %s\nround %d\nsignature %s\nR %s" % (
            time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()), r, sig, R))
    elif cmd == "draw":
        p = pool()
        R = argv[1] if len(argv) > 1 else recorded()[1]
        o = order(R, len(p))
        print(o)
        for i, n in enumerate(o[:SIZE], 1):
            print("%2d  %3d  %-16s %s" % (i, n, p[n - 1]["id"], p[n - 1]["name"]))
    elif cmd == "counts":
        print(count_lines())
    elif cmd == "write":
        t = render()
        with open(DOC, "w") as f:
            f.write(t)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
