"""Build the project's web page (a draft for GitHub Pages, F-012 7) from the
repository's own files: every number on the page is computed here from a
file in the repo, and links to the line it comes from.

    python3 tools/build_site.py [--out site/index.html] [--base URL]

--base: where the links to this branch's files point, a GitHub "blob" URL
ending in "/" (default: this checkout's origin at its HEAD commit, so a
number links to the file it was read from, as it was).

QA's files (docs/QA.md, docs/NUMBERS.md) are read from this tree like the
others. Every number the page shows that NUMBERS.md inventories is shown as
NUMBERS.md gives it today (tools/test_build_site.py checks it).

The page has no script and loads nothing from elsewhere. The bench video
and the write-up are Ahan's: until he supplies them the page says so.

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

# The frozen chip's src/ tree, as QA's fuzz table names it.
FROZEN_SRC = "11695fed"


def plain(s):
    """A cell of a repo file as the page shows it: without the project's
    internal ledger ids (the linked line still carries them)."""
    s = re.sub(r" \((?:FACTORY_LOG )?FB?-\d+[^)]*\)", "", s)
    return s


def git(*a):
    return subprocess.run(["git", *a], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()


def github_blob(rev):
    url = git("remote", "get-url", "origin")
    m = re.match(r"(?:https://github\.com/|git@github\.com:)([^/]+)/(.+?)(?:\.git)?$", url)
    if not m:
        raise SystemExit("build_site.py: origin is not a GitHub URL; pass --base")
    return "https://github.com/%s/%s/blob/%s/" % (m.group(1), m.group(2), rev)


def default_base():
    return github_blob(git("rev-parse", "HEAD"))


class Source:
    """A file of the repo, read once, with the line of a match for links."""

    def __init__(self, rel):
        self.rel = rel
        with open(os.path.join(ROOT, rel)) as f:
            text = f.read()
        self.lines = text.split("\n")
        self.text = text

    def line_of(self, pattern, start=0):
        rx = re.compile(pattern)
        for i, ln in enumerate(self.lines[start:], start):
            if rx.search(ln):
                return i + 1
        raise SystemExit("build_site.py: %r not found in %s" % (pattern, self.rel))

    def match(self, pattern, start=0):
        """(line number, match) of the first line matching `pattern`."""
        n = self.line_of(pattern, start)
        return n, re.search(pattern, self.lines[n - 1])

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


class Fact:
    """A value read from a file, with the file and line it comes from."""

    def __init__(self, src, n, value):
        self.src, self.n, self.value = src, n, value

    def __repr__(self):
        return "Fact(%s:%d, %r)" % (self.src.rel, self.n, self.value)


def cells(ln):
    """The cells of a markdown table line; an escaped pipe stays in its cell."""
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", ln.strip().strip("|"))]


def tables(lines):
    """Every markdown table in `lines`: a list of tables, each a list of
    rows (number, cells), without the header and the rule."""
    out, cur = [], None
    for n, ln in lines:
        if ln.startswith("|"):
            cs = cells(ln)
            if cur is None:
                cur = []
                out.append(cur)
            if set("".join(cs)) <= set("-: "):
                continue
            cur.append((n, cs))
        else:
            cur = None
    return [t[1:] for t in out]


def table_rows(lines):
    """The rows of the first markdown table in `lines` (number, cells)."""
    return tables(lines)[0]


def uncode(s):
    return s.replace("`", "").replace("**", "")


def num(s):
    return int(s.replace(",", ""))


def rows_frozen_with_reports(qa):
    """The fuzz table's rows on the frozen chip that report a divergence."""
    return [(i + 1, cells(ln)) for i, ln in enumerate(qa.lines)
            if ln.startswith("| qa_fuzz") and FROZEN_SRC in ln and not cells(ln)[5].startswith("0")]


def gather():
    """Every value the page shows, as Facts (or lists and dicts of them)."""
    v = {}
    info = Source("info.yaml")
    prot = Source("docs/PROTOCOLS.md")
    faults = Source("docs/faults.md")
    outside = Source("docs/outside_cores.md")
    readme, sem = Source("README.md"), Source("docs/SEMANTICS.md")
    nums = Source("docs/NUMBERS.md")
    qa = Source("docs/QA.md")
    v["src"] = dict(info=info, prot=prot, faults=faults, outside=outside, readme=readme, sem=sem,
                    nums=nums, qa=qa, m3=Source("docs/SPI_MODE3.md"))

    # -- what Keyer is
    v["title"] = re.search(r'title:\s*"(.*)"', info.text).group(1)
    v["desc"] = re.search(r'description:\s*"(.*)"', info.text).group(1)
    n = info.line_of(r"^\s*tiles:")
    v["tiles"] = Fact(info, n, re.search(r'"(.*)"', info.lines[n - 1]).group(1))
    v["process"] = Fact(readme, readme.line_of(r"IHP(?:'s)? 130 nm"), "IHP 130 nm CMOS")
    v["cores"] = Fact(sem, sem.line_of(r"the chip has N = 3"), "three cores")

    # -- QA's NUMBERS.md: what it read, its tally, the rows the page follows
    n0 = nums.line_of(r"^\*\*Sources read\*\*")
    srcs = table_rows([(i + 1, ln) for i, ln in enumerate(nums.lines) if i >= n0])
    v["qa_sources"] = {}
    for n, c in srcs:
        rev = re.search(r"at (\w+)", c[1]).group(1)
        for f in re.findall(r"`([^`]+)`", c[0]):
            v["qa_sources"][f] = Fact(nums, n, rev)
    tn = nums.line_of(r"^\*\*Tally\*\*") - 1
    para = " ".join(nums.lines[tn:tn + 5])
    m = re.search(r"\((\d+) rows;.*?(\d+) wholly\s+confirmed.*?(\d+) stale.*?(\d+) needing a cloud run.*?"
                  r"(\d+) with no reproducer", para)
    v["qa_tally"] = dict(rows=Fact(nums, tn + 1, num(m.group(1))),
                         confirmed=Fact(nums, nums.line_of(r"\d+ wholly", tn), num(m.group(2))),
                         stale=Fact(nums, nums.line_of(r"\d+ stale", tn), num(m.group(3))),
                         needs_run=Fact(nums, nums.line_of(r"\d+ needing a cloud run", tn), num(m.group(4))),
                         no_repro=Fact(nums, nums.line_of(r"\d+ with no reproducer", tn), num(m.group(5))))

    def nrow(rid):
        n = nums.line_of(r"^\| %s \|" % re.escape(rid))
        return n, cells(nums.lines[n - 1])

    v["n_R1"] = nrow("R1")
    v["n_PG5"] = nrow("PG5")
    n, c = v["n_PG6"] = nrow("PG6")
    m = re.search(r"confirmed for (\d+) of the (\d+) pass rows", c[5])
    v["iss_confirmed"] = Fact(nums, n, num(m.group(1)))
    v["iss_rows"] = Fact(nums, n, num(m.group(2)))
    v["iss_needs_run"] = Fact(nums, n, re.search(r"needs run \(([\w_]+)\)", c[6]).group(1))
    n, c = v["n_PG7"] = nrow("PG7")
    m = re.search(r"confirmed \((\d+) rows on keyer-s3, (\d+) cases on s3b's RTL\); "
                  r"needs run \((T\d+)-(T\d+) on the RTL", c[6])
    v["rtl_rows"] = Fact(nums, n, num(m.group(1)))
    v["rtl_cases_cand"] = Fact(nums, n, num(m.group(2)))
    v["rtl_missing"] = Fact(nums, n, "%s to %s" % (m.group(3), m.group(4)))
    n, c = v["n_V23"] = nrow("V23")
    v["mut_status"] = Fact(nums, n, c[6])
    # the campaign on the frozen RTL, from docs/EVIDENCE.md's row
    ev = Source("docs/EVIDENCE.md")
    n = ev.line_of(r"^\| Mutation testing of the suite on the frozen RTL \|")
    m = re.search(r"([\d,]+) mutants .*?: ([\d,]+) killed, (\d+) survived; (\d+) equivalent, of which "
                  r"(\d+) proved by Yosys and (\d+) on a written reason.*?; (\d+) do not compile", ev.lines[n - 1])
    v["mut_frozen"] = Fact(ev, n, num(m.group(1)))
    v["mut_frozen_words"] = ("%s killed, %s survived, %s proved equivalent, %s judged equivalent on a written "
                             "reason, %s that do not compile" % (m.group(2), m.group(3), m.group(5), m.group(6), m.group(7)))
    # the catalogue on the frozen RTL, from docs/GATELEVEL.md's row
    gl = Source("docs/GATELEVEL.md")
    n = gl.line_of(r"^\| The RTL catalogue on the frozen tree \|")
    m = re.search(r"(\d+) of (\d+) passed", gl.lines[n - 1])
    v["rtl_frozen"] = Fact(gl, n, num(m.group(1)))
    v["rtl_frozen_all"] = num(m.group(2))

    # -- the protocols
    t1 = table_rows(prot.section("## Tier 1: the pool (heldout.md section 1.1), in the order of the draw"))
    t2 = table_rows(prot.section("## Tier 2: sigrok's stacked decoders (counted separately)"))
    v["t1"], v["t2"] = t1, t2
    v["t1_pass"] = Fact(prot, t1[0][0], len([r for r in t1 if r[1][3] == "pass"]))
    v["t1_n"] = Fact(prot, t1[0][0], len(t1))
    v["t2_pass"] = Fact(prot, t2[0][0], len([r for r in t2 if r[1][4] == "pass"]))
    v["t2_n"] = Fact(prot, t2[0][0], len(t2))
    t2_fail = [r for r in t2 if r[1][4] == "fail"]
    v["t2_fail"] = Fact(prot, t2_fail[0][0] if t2_fail else t2[0][0], len(t2_fail))

    judges = sorted(os.path.basename(p) for p in glob.glob(os.path.join(ROOT, "tools", "judges", "test_judge_*.py")))
    v["judges_m3"] = [j for j in judges if j.endswith("_m3.py")]
    v["judges_cat"] = Fact(nums, v["n_PG5"][0], len(judges) - len(v["judges_m3"]))
    v["judges_qa"] = Fact(nums, v["n_PG5"][0], num(re.search(r"(\d+) judge files", v["n_PG5"][1][5]).group(1)))

    # -- serializer mode 3
    m3h = "## Serializer mode 3: three SPI masters again, on tile 0 (F-013 4)"
    v["m3_heading"] = Fact(prot, prot.line_of(r"^%s$" % re.escape(m3h)), m3h)
    v["mode3"] = []
    for n, c in table_rows(prot.section(m3h)):
        v["mode3"].append(dict(base=Fact(prot, n, uncode(c[0])), id=Fact(prot, n, uncode(c[1])),
                               status=Fact(prot, n, c[2]), words=Fact(prot, n, c[5]),
                               sck_m3=Fact(prot, n, c[6].split(" (")[0]), sck_bb=Fact(prot, n, c[7])))

    # -- the fault matrix
    frows = table_rows(faults.section("### 6.3 Every row"))
    v["frows"] = frows
    v["f_total"] = Fact(faults, frows[0][0], len(frows))
    outcomes = {}
    for n, c in frows:
        outcomes.setdefault(uncode(c[2]), []).append(n)
    v["f_outcomes"] = {o: Fact(faults, ns[0], len(ns)) for o, ns in outcomes.items()}
    why = {"rule 2": [], "too fast": [], "clean copy": []}
    for n, c in frows:
        if uncode(c[2]) == "n/a":
            keys = [k for k in why if k in c[6]]
            if len(keys) != 1:
                raise SystemExit("build_site.py: faults.md n/a row at line %d gives no single reason" % n)
            why[keys[0]].append(n)
    v["f_na_why"] = {k: Fact(faults, ns[0], len(ns)) for k, ns in why.items() if ns}
    n, m = faults.match(r"^Run on the golden model with `tools/faults.py`")
    v["f_model"] = Fact(faults, n, "the golden model")
    n, m = faults.match(r"^(\d+) of the (\d+) rows came out as predicted\. The (\d+) that did not")
    v["f_pred_ok"], v["f_pred_n"], v["f_pred_bad"] = (Fact(faults, n, num(m.group(i))) for i in (1, 2, 3))
    v["f_crash"] = Fact(faults, faults.line_of(r"\*\*Crash: none\.\*\*"), "none")

    # -- outside cores
    pa = table_rows(outside.section("### Part A (2026-12-21)"))
    v["oa_rows"] = pa
    v["oa_n"] = Fact(outside, pa[0][0], len(pa))
    a_pass = [r for r in pa if uncode(r[1][2]) == "pass"]
    a_fail = [r for r in pa if uncode(r[1][2]) != "pass"]
    v["oa_pass"] = Fact(outside, a_pass[0][0], len(a_pass))
    v["oa_fail"] = [Fact(outside, n, c[0]) for n, c in a_fail]
    n, m = outside.match(r"\*\*Part A: (\d+) of (\d+) pairs pass\.\*\*")
    v["oa_pred"] = Fact(outside, n, "%s of %s" % (m.group(1), m.group(2)))
    v["oa_why_n"] = outside.line_of(r"^\*\*Against the prediction: \d+ of \d+, not")
    bugs, pb = tables(outside.section("### Part B (2026-12-21)"))[:2]
    v["ob_rows"] = pb
    v["ob_n"] = Fact(outside, pb[0][0], len(pb))
    v["ob_faults"] = Fact(outside, pb[0][0], len({c[0] for n, c in pb}))
    ok = [r for r in pb if uncode(r[1][7]) == "pass"]
    bad = [r for r in pb if uncode(r[1][7]) != "pass"]
    v["ob_pass"] = Fact(outside, ok[0][0], len(ok))
    v["ob_fail"] = [Fact(outside, n, "%s on pair %s" % (c[0], c[1])) for n, c in bad]
    v["ob_fail_keyer"] = all(uncode(c[7]) == "fail: Keyer bug" for n, c in bad)
    hung = [r for r in pb if r[1][5] == "no"]
    nxt = [r for r in pb if r[1][6] == "pass"]
    v["ob_not_hung"] = Fact(outside, hung[0][0], len(hung))
    v["ob_next_ok"] = Fact(outside, nxt[0][0], len(nxt))
    v["ob_bugs"] = [dict(bug=Fact(outside, n, uncode(c[0])), row=Fact(outside, n, c[1]),
                         found=Fact(outside, n, c[2]), fixed=Fact(outside, n, c[3]), rerun=Fact(outside, n, c[4]))
                    for n, c in bugs]

    # -- QA's results (docs/QA.md on qa)
    tot_n, m = qa.match(r"^\| \*\*total\*\* \|.*\*\*([\d,]+) cycles\*\*")
    v["qa_cycles"] = Fact(qa, tot_n, num(m.group(1)))
    fr_n, m = qa.match(r"^\| \*\*final candidate\*\*.*\*\*([\d,]+) of [\d,]+ cycles\*\* \| (\d+) \|")
    v["qa_frozen_cycles"] = Fact(qa, fr_n, num(m.group(1)))
    v["qa_frozen_div"] = Fact(qa, fr_n, num(m.group(2)))
    fuzz = tables(qa.section("## Fuzz farm: running total"))[0]
    v["qa_fuzz"] = [dict(runs=Fact(qa, n, c[0]), frozen=FROZEN_SRC in c[1], dut=Fact(qa, n, c[2]),
                         model=Fact(qa, n, c[3]), cycles=Fact(qa, n, c[4]), div=Fact(qa, n, c[5].split(" (")[0]))
                    for n, c in fuzz if not c[0].startswith("**")]
    # what the farm reported on the frozen chip: a row either has none, or says the harness was at fault
    v["qa_frozen_harness"] = 0
    if v["qa_frozen_div"].value:
        v["qa_frozen_harness"] = v["qa_frozen_div"].value
        for n, c in rows_frozen_with_reports(qa):
            if "a fault of the harness, not of the chip" not in c[5]:
                raise SystemExit("build_site.py: docs/QA.md:%d reports a divergence on the frozen chip that "
                                 "is not marked as the harness's" % n)
        v["qa_frozen_why"] = Fact(qa, qa.line_of(r"^### The two divergences on the frozen tree"), "QA.md")
    v["qa_fuzz_heading"] = Fact(qa, qa.line_of(r"^## Fuzz farm: running total$"), "QA.md")
    cov = tables(qa.section("## Coverage"))[0]
    n, c = [r for r in cov if r[1][0] == "**all**"][0]
    v["qa_cov"] = dict(line_suite=Fact(qa, n, c[1]), toggle_suite=Fact(qa, n, c[2]),
                       line=Fact(qa, n, c[3]), toggle=Fact(qa, n, c[4]), left=Fact(qa, n, num(c[5])))
    # a run id, or its name and date where the pages carry no ids of another repository
    n, m = qa.match(r"^Coverage: .*\(([^()]*\d[^()]*)\): line")
    v["qa_cov_run"] = Fact(qa, n, uncode(m.group(1)) if not m.group(1).isdigit() else "CI run " + m.group(1))
    n, m = qa.match(r"^\s+(\d+) unreachable \(failing formal covers\), (\d+) reached by a directed run")
    v["qa_cov_unreach"] = Fact(qa, n, num(m.group(1)))
    v["qa_cov_directed"] = Fact(qa, n, num(m.group(2)))
    n, m = qa.match(r"^\s+tests rewritten to [\d.]+: (\d+) of (\d+) pass;")
    v["qa_rt_tests"] = Fact(qa, n, "%s of %s" % (m.group(1), m.group(2)))
    rt = table_rows(qa.section("## Red team"))
    v["qa_rt_rows"] = []
    for n, c in rt:
        ids = re.findall(r"\*\*([HS]\d+[a-z]?)\*\*", c[3])
        v["qa_rt_rows"].append(dict(n=Fact(qa, n, c[0]), date=Fact(qa, n, c[1]), found=len(ids),
                                    chip=bool(ids) or c[3].lower().lstrip("*").startswith("nothing"),
                                    cell=Fact(qa, n, c[3])))
    v["qa_rt_found"] = len([r for r in v["qa_rt_rows"] if r["found"]])
    v["qa_rt_findings"] = sum(r["found"] for r in v["qa_rt_rows"])
    # a row with neither a finding id of the chip nor "nothing" tried the project's evidence or tools
    v["qa_rt_nothing"] = [r["n"].value for r in v["qa_rt_rows"] if r["chip"] and not r["found"]]
    v["qa_rt_chip"] = len([r for r in v["qa_rt_rows"] if r["chip"]])
    v["qa_rt_evidence"] = [r["n"].value for r in v["qa_rt_rows"] if not r["chip"]]
    v["qa_rt_n"] = Fact(qa, rt[-1][0], len(rt))
    n, m = qa.match(r"^Open bugs: (?:chip )?(none)\b")
    v["qa_open"] = Fact(qa, n, m.group(1))
    # the open firmware rows are named on the same line ("firmware F10 low.")
    n, m = qa.match(r"^Open bugs: .*?\bfirmware ((?:F\d+[^;.]*)|0|none)\b")
    v["qa_open_fw"] = Fact(qa, n, len(re.findall(r"\bF\d+", m.group(1))))
    n, m = qa.match(r"^\s+(\d+) settled in the spec\b")
    v["qa_settled"] = Fact(qa, n, num(m.group(1)))
    return v


def build(base):
    v = gather()
    S = v["src"]

    def href(src, n=None):
        return "%s%s%s" % (base, src.rel, "#L%d" % n if n else "")

    def L(f, text=None):
        """A Fact as a link to its line."""
        t = f.value if text is None else text
        if isinstance(t, int):
            t = "{:,}".format(t) if t >= 10000 else str(t)
        return '<a href="%s">%s</a>' % (href(f.src, f.n), html.escape(str(t)))

    def at(src, n, text):
        return '<a href="%s">%s</a>' % (href(src, n), html.escape(text))

    nums, qa, prot, faults, outside = S["nums"], S["qa"], S["prot"], S["faults"], S["outside"]

    def inventory_note(rel):
        """Whether QA's NUMBERS.md read this file, said plainly."""
        if rel in v["qa_sources"]:
            f = v["qa_sources"][rel]
            return ("<p>QA's inventory of figures (%s) read this file at %s.</p>\n"
                    % (at(nums, 1, "NUMBERS.md"), L(f)))
        first = min(f.n for f in v["qa_sources"].values())
        return ("<p>Not yet checked by QA: its inventory of figures (%s) does not read "
                "<code>%s</code>.</p>\n" % (at(nums, first, "NUMBERS.md, sources read"), html.escape(rel)))

    p = []
    w = p.append
    w("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
      "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
      "<title>%s</title>\n<style>\n" % html.escape(v["title"]))
    w("body{font:16px/1.55 -apple-system,Helvetica,Arial,sans-serif;max-width:52rem;margin:2rem auto;padding:0 1rem;color:#1d1d1f}"
      "h1{font-size:2rem;margin-bottom:.2rem}h2{margin-top:2.4rem;border-bottom:1px solid #ddd;padding-bottom:.2rem}"
      "h3{margin-top:1.6rem}"
      ".draft{background:#fff4d6;border:1px solid #e6c46a;padding:.5rem .8rem;border-radius:6px}"
      "table{border-collapse:collapse;font-size:.85rem;width:100%}td,th{border-bottom:1px solid #eee;padding:.2rem .4rem;text-align:left;vertical-align:top}"
      ".num{font-variant-numeric:tabular-nums}a{color:#0b5cad}.big{font-size:1.25rem}code{font-size:.9em}\n</style>\n</head>\n<body>\n")
    w("<p class=\"draft\">Draft: not published. Every number below is computed from a file in the "
      "repository and links to the line it comes from (built by <code>tools/build_site.py</code>).</p>\n")
    w("<h1>Keyer</h1>\n<p class=\"big\">%s.</p>\n" % html.escape(v["desc"]))

    # ---------------------------------------------------------------- what
    w("<h2>What Keyer is</h2>\n")
    w("<p>A small processor for pins, not for arithmetic: two hardware threads, a timer that paces "
      "every edge, and a serializer, built to make one chip speak many wire protocols from firmware "
      "alone. It is a Tiny Tapeout design in %s, %s tiles, with %s behind one host interface and a "
      "crossbar between their pins.</p>\n" % (L(v["process"]), L(v["tiles"]), L(v["cores"])))

    w("<h2>Breaking a bit on purpose</h2>\n")
    w("<p>One core sends a frame, a second core flips exactly one bit of it on the way out through the "
      "crossbar, and the third records the clean and the broken copy side by side. Then the protocol's "
      "own decoder (sigrok) reads both. Either it notices (<em>caught</em>), or it reads a different "
      "message and says nothing (<em>silent</em>). A silent row says the decoder noticed nothing: in "
      "most of them the protocol has no check that covers that bit, in four the check never ran or the decoder shows it without checking it. The results are in "
      "<a href=\"#faults\">the fault matrix</a> below.</p>\n")

    w("<h2>Try it</h2>\n<p><a href=\"playground/\">The playground</a> runs the repository's own "
      "assembler and golden model in the browser: pick a catalogue program, run it, and flip one bit of "
      "its signal as it passes through the crossbar. On the command line, with Python alone: "
      "<code>python3 tools/quickstart.py</code> sends a line of UART from one core, and "
      "<code>python3 tools/quickstart.py flip</code> has a second core flip its stop bit and a third "
      "core catch it (<a href=\"%stools/quickstart.py\">tools/quickstart.py</a>).</p>\n" % base)

    w("<h2>The bench video</h2>\n<p>To come: filmed on the FPGA board on the bench evening "
      "(<a href=\"%sdocs/VIDEO.md\">the shot list</a>).</p>\n" % base)

    # ---------------------------------------------------------------- protocols
    w("<h2>The protocols</h2>\n")
    w("<p>Each protocol's firmware was written blind, by a writer who saw the task sheet and the "
      "processor's manual and nothing else, and judged by a hidden test that decodes the pins with sigrok. "
      "Tier 1: %s of %s pass. Tier 2 (sigrok's stacked decoders): %s of %s pass, %s out of the entry.</p>\n"
      % (L(v["t1_pass"]), L(v["t1_n"]), L(v["t2_pass"]), L(v["t2_n"]), L(v["t2_fail"])))
    w("<p>QA has confirmed %s of the %s passes (the two tiers and the USB keyboard) from a completed CI "
      "run of the judges. Not yet confirmed: <code>%s</code>, whose run had not finished when QA "
      "wrote.</p>\n" % (L(v["iss_confirmed"]), L(v["iss_rows"]), L(v["iss_needs_run"])))
    pending = v["iss_needs_run"].value
    for name, rows, idc, stc in (("Tier 1", v["t1"], 2, 3), ("Tier 2", v["t2"], 2, 4)):
        w("<details><summary>%s: every row</summary>\n<table>\n<tr><th>#</th><th>Protocol</th><th>Status</th></tr>\n" % name)
        for n, c in rows:
            proto = uncode(c[idc])
            note = (" (QA: %s)" % L(v["iss_needs_run"], "not yet confirmed")) if proto == pending else ""
            w("<tr><td class=\"num\">%s</td><td>%s</td><td>%s%s</td></tr>\n"
              % (html.escape(c[0]), html.escape(proto), at(prot, n, c[stc] or "not started"), note))
        w("</table>\n</details>\n")

    # ---------------------------------------------------------------- mode 3
    w("<h2>Serializer mode 3: SPI in hardware</h2>\n")
    w("<p>The %s SPI masters below, from tier 2, were written a second time, blind, by fresh writers, with every "
      "SCK and MOSI edge made by the chip's hardware SPI master (%s, <a href=\"%s%s\">the writers' "
      "guide</a>) instead of by firmware. Each has its own hidden judge, which also measures the SCK "
      "reached. Not counted in the tiers.</p>\n"
      % (L(Fact(prot, v["m3_heading"].n, len(v["mode3"]))), L(v["m3_heading"], "serializer mode 3"),
         base, S["m3"].rel))
    w("<table>\n<tr><th>Protocol</th><th>Status</th><th>SCK, mode 3 (at 60 / 50 MHz)</th>"
      "<th>SCK, bit-banged</th><th>Words (60 / 50 MHz)</th></tr>\n")
    for r in v["mode3"]:
        w("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td class=\"num\">%s</td></tr>\n"
          % (L(r["base"]), L(r["status"]), L(r["sck_m3"]), L(r["sck_bb"]), L(r["words"])))
    w("</table>\n")
    f = v["qa_sources"].get(prot.rel)
    if f and not re.search(r"(?i)mode 3", nums.text):
        w("<p>Not yet checked by QA: its inventory (%s) read <code>docs/PROTOCOLS.md</code> at %s "
          "and has no row for this table.</p>\n" % (at(nums, f.n, "NUMBERS.md"), L(f)))

    # ---------------------------------------------------------------- faults
    fo = v["f_outcomes"]
    w("<h2 id=\"faults\">The fault matrix</h2>\n")
    w("<p>Every transmit protocol, with one bit of its line flipped where the crossbar can carry the "
      "line, by the rule <code>docs/faults.md</code> fixed before the run. Run on %s. Over the %s "
      "rows:</p>\n<ul>\n"
      % (L(v["f_model"]), L(v["f_total"])))
    for o, meaning in (("caught", "the decoder flagged the broken copy"),
                       ("silent", "the decoder read something else and flagged nothing"),
                       ("masked", "the flipped span reached no bit the decoder reads"),
                       ("crash", "a decoder failed"),
                       ("n/a", "not applicable")):
        if o in fo:
            w("<li>%s %s: %s</li>\n" % (L(fo[o]), html.escape(o), meaning))
    w("</ul>\n")
    why = v["f_na_why"]
    parts = []
    if "rule 2" in why:
        parts.append("%s because the line is a shared open-drain line that the other device also pulls"
                     % L(why["rule 2"]))
    if "too fast" in why:
        parts.append("%s because the line is too fast for the crossbar" % L(why["too fast"]))
    if "clean copy" in why:
        parts.append("%s because the pass-through broke the clean copy" % L(why["clean copy"]))
    w("<p>Not applicable: %s. %s.</p>\n" % ("; ".join(parts), L(v["f_crash"], "No decoder crashed")))
    w("<p>Each row was predicted before it ran. Of the %s rows counted against the prediction, %s came "
      "out as predicted; faults.md says why for each of the %s others.</p>\n"
      % (L(v["f_pred_n"]), L(v["f_pred_ok"]), L(v["f_pred_bad"])))
    w("<details><summary>Every row</summary>\n<table>\n<tr><th>Protocol</th><th>Line</th><th>Outcome</th>"
      "<th>Predicted</th><th>Why not applicable</th></tr>\n")
    for n, c in v["frows"]:
        o = uncode(c[2])
        w("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>\n"
          % (html.escape(uncode(c[0])), html.escape(c[1]), at(faults, n, o), html.escape(uncode(c[3])),
             html.escape(c[6]) if o == "n/a" else ""))
    w("</table>\n</details>\n")
    w(inventory_note(faults.rel))

    # ---------------------------------------------------------------- outside cores
    w("<h2>Outside cores</h2>\n")
    w("<p>Keyer against widely used open-source I2C, SPI, UART and CAN cores, in RTL simulation, with "
      "Keyer as the thing under test. On Keyer's side runs its own firmware for each protocol (CAN in "
      "firmware: <code>fw/can.s</code>). The list, the rules and a prediction were committed before "
      "any test ran (<code>docs/outside_cores.md</code>).</p>\n")
    w("<h3>Part A: does Keyer talk to them?</h3>\n")
    fail_txt = ", ".join(L(f, "pair " + f.value) for f in v["oa_fail"])
    w("<p>Twenty seeded transfers each way per pair. %s of %s pairs pass, against a predicted %s."
      % (L(v["oa_pass"]), L(v["oa_n"]), L(v["oa_pred"])))
    if [f.value for f in v["oa_fail"]] == ["6"]:
        w(" The fail (%s, with <code>fw/spi_master.s</code>) the file traces to the core: %s."
          % (fail_txt, at(outside, v["oa_why_n"], "its TX bit counter sends the first bit twice, so a "
                          "master that samples on SCK's rising edge reads one bit late; Keyer's serializer "
                          "master reads the same core correctly")))
    elif v["oa_fail"]:
        w(" Failed: %s (%s)." % (fail_txt, at(outside, v["oa_why_n"], "why")))
    w("</p>\n")
    w("<details><summary>Every pair</summary>\n<table>\n<tr><th>#</th><th>Pair (core / Keyer)</th>"
      "<th>Result</th><th>Passed</th></tr>\n")
    for n, c in v["oa_rows"]:
        w("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>\n"
          % (html.escape(c[0]), html.escape(uncode(c[1])), at(outside, n, uncode(c[2])), html.escape(uncode(c[3]))))
    w("</table>\n</details>\n")
    w("<h3>Part B: does Keyer recover?</h3>\n")
    w("<p>%s kinds of fault put on the line under test, over %s rows (a fault on a pair). First run: "
      "%s of %s rows pass. The %s that failed (%s) were %s. No row hung (%s of %s), and the next clean "
      "transfer passed after every fault (%s of %s), with no reset.</p>\n"
      % (L(v["ob_faults"]), L(v["ob_n"]), L(v["ob_pass"]), L(v["ob_n"]), len(v["ob_fail"]),
         ", ".join(L(f) for f in v["ob_fail"]),
         "bugs in Keyer's firmware" if v["ob_fail_keyer"] else "failures",
         L(v["ob_not_hung"]), L(v["ob_n"]), L(v["ob_next_ok"]), L(v["ob_n"])))
    w("<p>The method caught %d bugs in Keyer. Both are fixed, and the rows were run again:</p>\n<ul>\n"
      % len(v["ob_bugs"]))
    for b in v["ob_bugs"]:
        w("<li>%s. Row %s, found on the %s. Fixed in %s. Rerun: %s.</li>\n"
          % (L(b["bug"], plain(b["bug"].value)), html.escape(b["row"].value), html.escape(b["found"].value),
             html.escape(uncode(b["fixed"].value)), L(b["rerun"])))
    w("</ul>\n")
    w(inventory_note(outside.rel))

    # ---------------------------------------------------------------- verification
    w("<h2>Verification</h2>\n<ul>\n")
    w("<li>A cycle-exact golden model and the RTL are written from one specification by sessions that "
      "cannot read each other's side, and run in lockstep. On the frozen RTL, %s of %d hidden judges "
      "pass.</li>\n" % (L(v["rtl_frozen"]), v["rtl_frozen_all"]))
    if v["judges_cat"].value == v["judges_qa"].value:
        qa_says = "the count QA confirmed"
    else:
        qa_says = "QA counted %s; not yet rechecked" % L(v["judges_qa"])
    w("<li>%s hidden judges for the protocols above and the UART reference (%s), and "
      "%s more for the mode-3 rewrites (<code>tools/judges/</code>).</li>\n"
      % (L(v["judges_cat"]), qa_says, len(v["judges_m3"])))
    sby = sorted(os.path.basename(x) for x in glob.glob(os.path.join(ROOT, "formal", "*.sby")))
    w("<li>%s formal proof setups (<code>formal/</code>: %s).</li>\n" % (len(sby), html.escape(", ".join(sby))))
    w("<li>Mutation testing of the suite on the frozen RTL: %s single-line faults, %s. (%s lists only the "
      "earlier campaign, on the design before the 8x4 merge, and marks it stale.)</li>\n"
      % (L(v["mut_frozen"]), v["mut_frozen_words"], L(v["mut_status"], "QA's inventory of figures")))
    w("</ul>\n")

    # ---------------------------------------------------------------- QA
    c = v["qa_cov"]
    if v["qa_frozen_harness"]:
        frozen_div = ("0 divergences in the chip (%s reports, both traced to the test harness: %s)"
                      % (L(v["qa_frozen_div"]), L(v["qa_frozen_why"])))
    else:
        frozen_div = "%s divergences" % L(v["qa_frozen_div"])
    w("<h2>QA results</h2>\n")
    w("<p>A separate QA session tested the chip with its own tools, from the specification. "
      "The figures below are QA's, as its files state them.</p>\n")
    w("<h3>Compared cycles</h3>\n")
    w("<p>Random programs on all three tiles and random host traffic, with the RTL (in some runs the "
      "gate-level netlist) and the golden model compared on every pad in every cycle. On the frozen "
      "chip: %s cycles, %s. Over every candidate since 2026-12-21: %s cycles; how each "
      "divergence on an earlier candidate was settled is in %s.</p>\n"
      % (L(v["qa_frozen_cycles"]), frozen_div, L(v["qa_cycles"]), L(v["qa_fuzz_heading"])))
    w("<details><summary>Every run</summary>\n<table>\n<tr><th>Runs</th><th>Chip</th><th>Design under test</th>"
      "<th>Model</th><th>Compared cycles</th><th>Divergences</th></tr>\n")
    for r in v["qa_fuzz"]:
        w("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td class=\"num\">%s</td><td>%s</td></tr>\n"
          % (html.escape(uncode(r["runs"].value)), "frozen" if r["frozen"] else "earlier candidate",
             html.escape(r["dut"].value), html.escape(r["model"].value), L(r["cycles"]), L(r["div"])))
    w("</table>\n</details>\n")
    w("<h3>Coverage</h3>\n")
    w("<p>Of the chip's RTL, the test suite and the fuzz farm together (%s): line %s, toggle %s. "
      "The suite alone: line %s, toggle %s. Of the %s line points left, %s are unreachable (formal "
      "covers that fail) and %s were reached by a directed run on a local build.</p>\n"
      % (L(v["qa_cov_run"]), L(c["line"]), L(c["toggle"]), L(c["line_suite"]), L(c["toggle_suite"]),
         L(c["left"]), L(v["qa_cov_unreach"]), L(v["qa_cov_directed"])))
    w("<h3>Red team</h3>\n")
    w("<p>%s rounds, each by a fresh agent. A finding counts when it comes with a test that fails. %d rounds attacked the chip, given the "
      "specification and the RTL and nothing else: %d found "
      "something (%d findings in all) and rounds %s found nothing. The other %d attacked the project's own "
      "evidence and tools (its proofs, equivalence check, gate-level controls, latency figures and "
      "playground); each found gaps there, none of them in the chip. The red-team tests, rewritten to the "
      "settled specification: %s pass.</p>\n"
      % (L(v["qa_rt_n"]), v["qa_rt_chip"], v["qa_rt_found"], v["qa_rt_findings"], ", ".join(v["qa_rt_nothing"]),
         len(v["qa_rt_evidence"]), L(v["qa_rt_tests"])))
    w("<details><summary>Every round</summary>\n<table>\n<tr><th>#</th><th>Date</th><th>Result</th></tr>\n")
    for r in v["qa_rt_rows"]:
        res = ("%d finding%s" % (r["found"], "" if r["found"] == 1 else "s")) if r["found"] else (
            "nothing" if r["chip"] else "gaps in the evidence or a tool")
        w("<tr><td>%s</td><td>%s</td><td>%s</td></tr>\n"
          % (html.escape(r["n"].value), html.escape(r["date"].value), L(r["cell"], res)))
    w("</table>\n</details>\n")
    w("<p>Open bugs in the chip: %s. %s were settled in the specification; open bugs in the firmware: %s.</p>\n"
      % (L(v["qa_open"]), L(v["qa_settled"]), L(v["qa_open_fw"])))
    t = v["qa_tally"]
    w("<h3>The numbers for the write-up</h3>\n")
    w("<p>QA lists every figure the write-up may state, each with a way to reproduce it: %s rows, %s "
      "confirmed, %s stale, %s waiting for a cloud run, %s with no reproducer (a row whose parts differ counts under each). Where a row covers a "
      "number on this page, the page shows the row's value today, and leaves out a number that is not "
      "yet confirmed. Sections whose files QA has not read say so.</p>\n"
      % (L(t["rows"]), L(t["confirmed"]), L(t["stale"]), L(t["needs_run"]), L(t["no_repro"])))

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
