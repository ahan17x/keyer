#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Verification layer 10 (docs/VERIFICATION.md): sigrok's own protocol
decoders read the pad recordings of the cocotb tests and what they decode is
compared with what the test or the firmware meant to put on the wire.

    KEYER_SIGROK_DIR=$PWD/sigrok_out make -C test       # writes CASE.vcd + CASE.json
    python3 scripts/sigrok_check.py sigrok_out           # decodes and compares

The cases are data, not code: test/sigrok_cases.json lists for each one the
recording, the decoder stack with its options and channel map, the
annotation classes to read, the rules that turn sigrok's annotation text
into items, and the key of the recording's JSON that holds what was meant.
An option value written "=EXPR" is computed from the recording's JSON
(`clock_hz` and its `params`), e.g. "=clock_hz / baud_div".

Exit status 1 on any disagreement, a missing recording, or a decoder the
manifest requires that the installed sigrok lacks; 2 if sigrok-cli cannot
be run at all.
"""

import argparse
import ast
import json
import operator
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MANIFEST = os.path.join(HERE, "..", "test", "sigrok_cases.json")
LINE = re.compile(r"^(\d+)-(\d+) (\S+): (.*)$")

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.USub: operator.neg}


def evaluate(expr, names):
    """Arithmetic on numbers and the names given; nothing else."""
    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.Name):
            return names[n.id]
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("round", "int"):
            return {"round": round, "int": int}[n.func.id](*[ev(a) for a in n.args])
        raise ValueError("not allowed in an option expression: %s" % ast.dump(n))
    return ev(ast.parse(expr, mode="eval"))


def option_value(v, names):
    if isinstance(v, str) and v.startswith("="):
        x = evaluate(v[1:], names)
        return str(int(round(x))) if isinstance(x, float) and abs(x - round(x)) < 1e-6 else str(x)
    return str(v)


def installed_decoders(cli):
    out = subprocess.run([cli, "-L"], capture_output=True, text=True, check=True).stdout
    found, on = set(), False
    for line in out.splitlines():
        if line.startswith("Supported protocol decoders"):
            on = True
            continue
        if on:
            if not line.startswith("  "):
                break
            found.add(line.split()[0])
    return found


def sigrok_version(cli):
    out = subprocess.run([cli, "--version"], capture_output=True, text=True).stdout
    v = [l.strip() for l in out.splitlines() if l.startswith(("sigrok-cli", "- libsigrok"))]
    return "; ".join(v)


def decoder_args(stack, names):
    """-P argument for a stack: "uart:baudrate=...:tx=tx,midi"."""
    parts = []
    for d in stack:
        opts = ["%s=%s" % (k, option_value(v, names)) for k, v in d.get("options", {}).items()]
        parts.append(":".join([d["id"]] + opts))
    return ",".join(parts)


def run_sigrok(cli, vcd, pargs, annotations, skip=None):
    """Annotations as (start, end, text), start and end in timestamps of the
    VCD (1 ns in test/sigrok_dump.py's files). With `skip` the VCD input
    starts at that timestamp, the decoders start from their reset state, and
    sigrok numbers samples from there (libsigrok's vcd input, option skip)."""
    fmt = "vcd" if skip is None else "vcd:skip=%d" % skip
    cmd = [cli, "-i", vcd, "-I", fmt, "-P", pargs, "-A", annotations, "--protocol-decoder-samplenum"]
    p = subprocess.run(cmd, capture_output=True, text=True)
    anns, other = [], []
    off = skip or 0
    for line in p.stdout.splitlines():
        m = LINE.match(line)
        if m:
            anns.append((int(m.group(1)) + off, int(m.group(2)) + off, m.group(4)))
        elif line.strip():
            other.append(line)
    if p.returncode != 0 or p.stderr.strip():
        other += ["(stderr) " + l for l in p.stderr.splitlines() if l.strip()]
    return cmd, anns, other, p.returncode


def synthesize(spec, base):
    """Write base.vcd and base.json for a case marked "synthetic": a UART
    line (8N1, idle high) carrying spec["bytes"] at spec["baud"], made here
    and not by a test. It checks that the decoder stack and the case's rules
    work before a test records such a line (the MIDI case)."""
    bit = 1e9 / spec["baud"]
    t, level, ev = 0.0, 1, [(0, 1)]
    t += 10 * bit                                    # idle
    for b in spec["bytes"]:
        for v in [0] + [(b >> i) & 1 for i in range(8)] + [1]:
            if v != level:
                ev.append((int(round(t)), v))
                level = v
            t += bit
        t += spec.get("gap_bits", 0) * bit
    t += 10 * bit
    ch = spec["channel"]
    lines = ["$timescale 1 ns $end", "$scope module synthetic $end", "$var wire 1 ! %s $end" % ch,
             "$upscope $end", "$enddefinitions $end", "#0", "$dumpvars", "1!", "$end"]
    for when, v in ev[1:]:
        lines += ["#%d" % when, "%d!" % v]
    lines.append("#%d" % int(round(t)))
    with open(base + ".vcd", "w") as f:
        f.write("\n".join(lines) + "\n")
    with open(base + ".json", "w") as f:
        json.dump(dict(case=os.path.basename(base), synthetic=True, clock_hz=float(spec["baud"]),
                       timescale="1 ns", channels={ch: None}, params={"baud": spec["baud"]},
                       marks={}, meant=dict(spec["meant"], none=[])), f, indent=1, sort_keys=True)


def to_items(anns, rules):
    """Apply the case's rewrite rules: the first rule whose regex matches the
    whole text gives the item (None drops the annotation); text no rule
    matches becomes an item "?text", which can never agree."""
    items = []
    for ss, es, text in anns:
        for pat, rep in rules:
            m = re.fullmatch(pat, text)
            if m:
                if rep is not None:
                    items.append((ss, m.expand(rep)))
                break
        else:
            items.append((ss, "?" + text))
    return items


def meant_items(meant, fmt):
    return [fmt.format(x) if isinstance(x, int) else str(x) for x in meant]


def compare(exp, got):
    """Index of the first difference, or None."""
    for i, (a, b) in enumerate(zip(exp, got)):
        if a != b:
            return i
    return None if len(exp) == len(got) else min(len(exp), len(got))


def window(xs, i, n=4):
    lo = max(0, i - n)
    return ("... " if lo else "") + " | ".join(xs[lo:i + n + 1]) + (" ..." if i + n + 1 < len(xs) else "")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("dir", help="the directory KEYER_SIGROK_DIR pointed at")
    ap.add_argument("--manifest", default=MANIFEST)
    ap.add_argument("--sigrok-cli", default=os.environ.get("SIGROK_CLI", "sigrok-cli"))
    ap.add_argument("--decoders", help="a libsigrokdecode decoders/ directory to use before the "
                    "installed one (SIGROKDECODE_DIR); scripts/sigrok_decoders.sh fetches the pinned one")
    ap.add_argument("--report", help="also write the report to this file")
    ap.add_argument("-v", "--verbose", action="store_true", help="print every item of every check")
    a = ap.parse_args(argv)

    out = []

    def say(s=""):
        out.append(s)
        print(s)

    cli = shutil.which(a.sigrok_cli) or (a.sigrok_cli if os.path.exists(a.sigrok_cli) else None)
    if not cli:
        print("sigrok-cli not found (%s)" % a.sigrok_cli, file=sys.stderr)
        return 2
    with open(a.manifest) as f:
        man = json.load(f)
    if a.decoders:
        # libsigrokdecode puts SIGROKDECODE_DIR first on its search path
        # (srd.c, srd_init: srd_decoder_searchpath_add inserts at 0)
        os.environ["SIGROKDECODE_DIR"] = os.path.abspath(a.decoders)
    have = installed_decoders(cli)
    say("sigrok: %s" % sigrok_version(cli))
    say("decoders: %s" % (os.environ.get("SIGROKDECODE_DIR", "") or "the installed libsigrokdecode's"))
    say("manifest: %s" % os.path.relpath(a.manifest))
    failures = 0

    say()
    say("Decoders the manifest requires:")
    for d in man["required_decoders"]:
        ok = d in have
        failures += not ok
        say("  %-16s %s" % (d, "present" if ok else "MISSING"))
    for proto, why in man.get("no_decoder", {}).items():
        say("  %-16s no sigrok decoder: %s" % (proto, why))

    rows = []
    details = []
    for case in man["cases"]:
        base = os.path.join(a.dir, case["recording"])
        if "synthetic" in case:
            synthesize(case["synthetic"], base)
        if not (os.path.exists(base + ".vcd") and os.path.exists(base + ".json")):
            rows.append((case["name"], case["protocol"], "-", "-", "NO RECORDING"))
            details.append("%s: %s.vcd / .json not found (did the test run with KEYER_SIGROK_DIR?)"
                           % (case["name"], base))
            failures += 1
            continue
        with open(base + ".json") as f:
            rec = json.load(f)
        names = dict(rec.get("params", {}), **rec.get("marks", {}))
        names["clock_hz"] = rec["clock_hz"]
        stack = case["decoders"]
        missing = [d["id"] for d in stack if d["id"] not in have]
        if missing:
            rows.append((case["name"], case["protocol"], "-", "-", "NO DECODER " + ",".join(missing)))
            failures += 1
            continue
        pargs = decoder_args(stack, names)
        for chk in case["checks"]:
            label = "%s/%s" % (case["name"], chk["name"])
            if chk["meant"] not in rec["meant"]:
                rows.append((label, case["protocol"], "-", "-", "NO MEANT " + chk["meant"]))
                details.append("%s: %s.json has no meant[%r]" % (label, base, chk["meant"]))
                failures += 1
                continue
            try:
                skip = int(evaluate(chk["from"][1:], names)) if "from" in chk else None
                until = evaluate(chk["until"][1:], names) if "until" in chk else None
            except KeyError as e:
                rows.append((label, case["protocol"], "-", "-", "NO MARK %s" % e))
                failures += 1
                continue
            cmd, anns, other, rc = run_sigrok(cli, base + ".vcd", pargs, chk["annotations"], skip)
            if until is not None:                   # only what starts before the mark
                anns = [x for x in anns if x[0] < until]
            got_t = to_items(anns, [tuple(r) for r in chk["rewrite"]])
            if chk.get("upper"):
                got_t = [(t, x.upper()) for t, x in got_t]
            got = [x for _, x in got_t]
            exp = meant_items(rec["meant"][chk["meant"]], chk.get("format", "{}"))
            i = compare(exp, got)
            bad = i is not None or rc != 0
            failures += bad
            rows.append((label, case["protocol"], str(len(exp)), str(len(got)),
                         "DISAGREE" if bad else "agree"))
            if bad or a.verbose:
                d = ["%s: %s%s" % (label, " ".join(cmd[1:]),
                                   "" if until is None else "  (annotations starting before %d)" % until)]
                if rc != 0 or other:
                    d.append("  sigrok-cli exit %d; other output: %s" % (rc, " / ".join(other[:6])))
                if i is not None:
                    t = got_t[i][0] if i < len(got_t) else None
                    d.append("  first difference at item %d%s" % (
                        i, " (sigrok sample %d = %.3f us)" % (t, t / 1000.0) if t is not None else ""))
                    d.append("  meant : " + window(exp, i))
                    d.append("  sigrok: " + window(got, i))
                if a.verbose:
                    d.append("  meant (all) : " + " | ".join(exp))
                    d.append("  sigrok (all): " + " | ".join(got))
                details.append("\n".join(d))

    say()
    w = [max(len(r[k]) for r in rows + [("case/check", "protocol", "meant", "decoded", "result")])
         for k in range(5)]
    hdr = ("case/check", "protocol", "meant", "decoded", "result")
    say("| " + " | ".join(h.ljust(w[k]) for k, h in enumerate(hdr)) + " |")
    say("|" + "|".join("-" * (w[k] + 2) for k in range(5)) + "|")
    for r in rows:
        say("| " + " | ".join(r[k].ljust(w[k]) for k in range(5)) + " |")
    for d in details:
        say()
        say(d)
    say()
    say("%s: %d failure(s)" % ("FAIL" if failures else "PASS", failures))
    if a.report:
        with open(a.report, "w") as f:
            f.write("\n".join(out) + "\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
