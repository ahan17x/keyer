"""Build the project's web page (a draft for GitHub Pages, F-012 7) from the
repository's own files: every number on the page is computed here from a
file in the repo, and links to the line it comes from.

    python3 tools/build_site.py [--out site/index.html] [--base URL]

--base: where the links point, a GitHub "blob" URL ending in "/" (default:
this checkout's origin at its HEAD commit, so a number links to the file
it was read from, as it was). The page has no script and loads nothing
from elsewhere. The bench video and the write-up are Ahan's: until he
supplies them the page says so.

SPDX-License-Identifier: Apache-2.0
"""

import argparse
import glob
import html
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def git(*a):
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def default_base():
    url = git("remote", "get-url", "origin")
    m = re.match(r"(?:https://github\.com/|git@github\.com:)([^/]+)/(.+?)(?:\.git)?$", url)
    if not m:
        raise SystemExit("build_site.py: origin is not a GitHub URL; pass --base")
    return "https://github.com/%s/%s/blob/%s/" % (m.group(1), m.group(2), git("rev-parse", "HEAD"))


class Source:
    """A file of the repo, read once, with the line of a match for links."""

    def __init__(self, rel):
        self.rel = rel
        with open(os.path.join(ROOT, rel)) as f:
            self.lines = f.read().split("\n")

    def line_of(self, pattern, start=0):
        rx = re.compile(pattern)
        for i, ln in enumerate(self.lines[start:], start):
            if rx.search(ln):
                return i + 1
        raise SystemExit("build_site.py: %r not found in %s" % (pattern, self.rel))

    def section(self, heading):
        """The lines (number, text) under a heading up to the next heading of
        the same or a higher level."""
        i = self.line_of(r"^%s$" % re.escape(heading)) - 1
        level = len(heading) - len(heading.lstrip("#"))
        out = []
        for j in range(i + 1, len(self.lines)):
            ln = self.lines[j]
            m = re.match(r"^(#+) ", ln)
            if m and len(m.group(1)) <= level:
                break
            out.append((j + 1, ln))
        return out


def table_rows(lines):
    """The rows of the first markdown table in `lines` (number, cells)."""
    rows, seen = [], False
    for n, ln in lines:
        if ln.startswith("|"):
            seen = True
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if set("".join(cells)) <= set("-: "):
                continue
            rows.append((n, cells))
        elif seen:
            break
    return rows[1:]           # without the header


def uncode(s):
    return s.replace("`", "").replace("**", "")


def build(base):
    link = lambda src, n, text: '<a href="%s%s#L%d">%s</a>' % (base, src.rel, n, html.escape(str(text)))  # noqa: E731
    info = Source("info.yaml")
    prot = Source("docs/PROTOCOLS.md")
    faults = Source("docs/faults.md")
    verif = Source("docs/VERIFICATION.md")
    m3 = Source("docs/SPI_MODE3.md")

    title = re.search(r'title:\s*"(.*)"', "\n".join(info.lines)).group(1)
    desc = re.search(r'description:\s*"(.*)"', "\n".join(info.lines)).group(1)
    tiles_n = info.line_of(r"^\s*tiles:")
    tiles = re.search(r'"(.*)"', info.lines[tiles_n - 1]).group(1)

    t1 = table_rows(prot.section("## Tier 1: the pool (heldout.md section 1.1), in the order of the draw"))
    t2 = table_rows(prot.section("## Tier 2: sigrok's stacked decoders (counted separately)"))
    mode3 = table_rows(prot.section("## Serializer mode 3: three SPI masters again, on tile 0 (F-013 4)"))
    t1_pass = [r for r in t1 if r[1][3] == "pass"]
    t2_pass = [r for r in t2 if r[1][4] == "pass"]
    t2_fail = [r for r in t2 if r[1][4] == "fail"]
    # the Clock column names an RTL run (tier 1 column 6, tier 2 column 7); passes only
    rtl = [r for r in t1 if r[1][3] == "pass" and "RTL" in r[1][6]] + \
          [r for r in t2 if r[1][4] == "pass" and "RTL" in r[1][7]]

    frows = table_rows(faults.section("### 6.3 Every row"))
    outcomes = {}
    for n, c in frows:
        o = uncode(c[2])
        outcomes.setdefault(o, []).append((n, uncode(c[0])))

    judges = sorted(glob.glob(os.path.join(ROOT, "tools", "judges", "test_judge_*.py")))
    sby = sorted(os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "formal", "*.sby")))
    mut_n = verif.line_of(r"^\| 8 \| Mutation")
    mut = re.search(r"campaign of ([\d,]+) mutants on GitHub \(([\d-]+).*?([\d,]+) killed, ([\d,]+) equivalent",
                    verif.lines[mut_n - 1])

    first_t1 = t1[0][0]
    first_t2 = t2[0][0]
    p = []
    w = p.append
    w("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
      "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
      "<title>%s</title>\n<style>\n" % html.escape(title))
    w("body{font:16px/1.55 -apple-system,Helvetica,Arial,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem;color:#1d1d1f}"
      "h1{font-size:2rem;margin-bottom:.2rem}h2{margin-top:2.4rem;border-bottom:1px solid #ddd;padding-bottom:.2rem}"
      ".draft{background:#fff4d6;border:1px solid #e6c46a;padding:.5rem .8rem;border-radius:6px}"
      "table{border-collapse:collapse;font-size:.85rem;width:100%}td,th{border-bottom:1px solid #eee;padding:.2rem .4rem;text-align:left}"
      ".num{font-variant-numeric:tabular-nums}a{color:#0b5cad}.big{font-size:1.25rem}code{font-size:.9em}\n</style>\n</head>\n<body>\n")
    w("<p class=\"draft\">Draft: not published. Every number below is computed from a file in the "
      "repository and links to the line it comes from (built by <code>tools/build_site.py</code>).</p>\n")
    w("<h1>Keyer</h1>\n<p class=\"big\">%s.</p>\n" % html.escape(desc))

    w("<h2>What Keyer is</h2>\n")
    readme, sem = Source("README.md"), Source("docs/SEMANTICS.md")
    w("<p>A small processor for pins, not for arithmetic: two hardware threads, a timer that paces "
      "every edge, and a serializer, built to make one chip speak many wire protocols from firmware "
      "alone. It is a Tiny Tapeout design in %s, %s tiles, with %s behind one host interface and a "
      "crossbar between their pins.</p>\n"
      % (link(readme, readme.line_of(r"IHP 130 nm"), "IHP 130 nm CMOS"), link(info, tiles_n, tiles),
         link(sem, sem.line_of(r"the chip has N = 3"), "three cores")))

    w("<h2>Breaking a bit on purpose</h2>\n")
    w("<p>One core sends a frame, a second core flips exactly one bit of it on the way out through the "
      "crossbar, and the third records the clean and the broken copy side by side. Then the protocol's "
      "own decoder (sigrok) reads both. Either it notices (<em>caught</em>), or it reads a different "
      "message and says nothing (<em>silent</em>). Over the %s rows of the fault matrix:</p>\n<ul>\n"
      % link(faults, frows[0][0], len(frows)))
    for o in ("caught", "silent", "masked", "crash", "n/a"):
        if o in outcomes:
            n0 = outcomes[o][0][0]
            w("<li>%s %s</li>\n" % (link(faults, n0, len(outcomes[o])), html.escape(o)))
    w("</ul>\n<p>A silent row says the protocol has no check that covers that bit: the wire was wrong "
      "and nothing on it could tell. Masked: the flip changed nothing anyone samples; n/a: the line is "
      "shared by two drivers or too fast for the crossbar.</p>\n")

    w("<h2>The bench video</h2>\n<p>To come: filmed on the FPGA board on the bench evening "
      "(<a href=\"%sdocs/VIDEO.md\">the shot list</a>).</p>\n" % base)

    w("<h2>The protocols</h2>\n")
    w("<p>Each protocol's firmware was written blind, by a writer who saw only the task sheet and the "
      "processor's manual, and judged by a hidden test that decodes the pins with sigrok. "
      "Tier 1: %s of %s pass. Tier 2 (sigrok's stacked decoders): %s of %s pass, %s out of the entry.</p>\n"
      % (link(prot, first_t1, len(t1_pass)), link(prot, first_t1, len(t1)),
         link(prot, first_t2, len(t2_pass)), link(prot, first_t2, len(t2)),
         link(prot, t2_fail[0][0], len(t2_fail)) if t2_fail else "0"))
    for name, rows, idc, stc in (("Tier 1", t1, 2, 3), ("Tier 2", t2, 2, 4)):
        w("<details><summary>%s: every row</summary>\n<table>\n<tr><th>#</th><th>Protocol</th><th>Status</th></tr>\n" % name)
        for n, c in rows:
            w("<tr><td class=\"num\">%s</td><td>%s</td><td>%s</td></tr>\n"
              % (html.escape(c[0]), html.escape(uncode(c[idc])), link(prot, n, c[stc] or "not started")))
        w("</table>\n</details>\n")
    if mode3:
        n, c = mode3[0]
        if c[2] == "pass":
            w("<p>The same SPI flash master written again, blind, for the chip's hardware SPI master "
              "(<a href=\"%s%s\">serializer mode 3</a>): SCK %s, against %s bit-banged.</p>\n"
              % (base, m3.rel, link(prot, n, c[6].split(" (")[0]), link(prot, n, c[7])))

    w("<h2>Verification</h2>\n<ul>\n")
    w("<li>A cycle-exact golden model and the RTL are written from one specification by sessions that "
      "cannot read each other's side, and run in lockstep: the rows of %s protocols record a pass of their "
      "judge's check on the RTL.</li>\n"
      % link(prot, rtl[0][0], len(rtl)))
    w("<li>%s hidden judges, one per protocol (<code>tools/judges/</code>).</li>\n" % len(judges))
    w("<li>%s formal proof setups (<code>formal/</code>: %s).</li>\n" % (len(sby), html.escape(", ".join(sby))))
    if mut:
        w("<li>Mutation testing (the full campaign of %s, on the design of that day): %s single-line "
          "faults in the RTL, %s killed by the tests and proofs, %s equivalent.</li>\n"
          % (link(verif, mut_n, mut.group(2)), link(verif, mut_n, mut.group(1)), link(verif, mut_n, mut.group(3)),
             link(verif, mut_n, mut.group(4))))
    w("</ul>\n")

    w("<h2>The write-up</h2>\n<p>To come.</p>\n</body>\n</html>\n")
    return "".join(p)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", default=os.path.join(ROOT, "site", "index.html"))
    ap.add_argument("--base")
    a = ap.parse_args(argv)
    page = build(a.base or default_base())
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w") as f:
        f.write(page)
    print("wrote %s (%d bytes)" % (os.path.relpath(a.out, ROOT), len(page)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
