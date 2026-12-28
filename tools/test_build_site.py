"""tools/build_site.py: the page builds from the repo, every link on it points
to a file of the repo and a line that exists (docs/FACTORY.md, F-012 7), and
the numbers it shows equal their sources, read again here independently:
docs/faults.md, docs/outside_cores.md, docs/PROTOCOLS.md on this branch, and
docs/QA.md and docs/NUMBERS.md.

SPDX-License-Identifier: Apache-2.0
"""

import functools
import html
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import build_site as ks  # noqa: E402

ROOT = os.path.dirname(HERE)

BASE = "https://example.invalid/blob/HEAD/"


@functools.lru_cache(maxsize=None)
def page():
    return ks.build(BASE)


@functools.lru_cache(maxsize=None)
def facts():
    return ks.gather()


def fw_file(rel):
    with open(os.path.join(ROOT, rel)) as f:
        return f.read().split("\n")


def split(ln):
    return [c.strip() for c in re.split(r"(?<!\\)\|", ln.strip().strip("|"))]


def between(lines, start, stop):
    """(line number, text) from the line matching `start` up to the next
    line matching `stop`."""
    out, on = [], False
    for i, ln in enumerate(lines):
        if on and re.match(stop, ln):
            break
        if re.match(start, ln):
            on = True
        if on:
            out.append((i + 1, ln))
    assert out, start
    return out


def linked(f, text=None):
    """The page carries `f` as a link to its file and line, and the text."""
    t = f.value if text is None else text
    if isinstance(t, int):
        t = "{:,}".format(t) if t >= 10000 else str(t)
    base = BASE
    a = '<a href="%s%s#L%d">%s</a>' % (base, f.src.rel, f.n, html.escape(str(t)))
    assert a in page(), a
    return True


def on_line(f, text):
    """The linked line carries `text` (the value as the file writes it)."""
    lines = fw_file(f.src.rel)
    assert text in lines[f.n - 1], (f, text, lines[f.n - 1])


# ---------------------------------------------------------------- the page as a whole

def test_every_link_points_to_a_line_that_exists():
    links = re.findall(r'href="([^"]+)"', page())
    assert len(links) > 100
    n_qa = 0
    for href in links:
        if href.startswith("#"):
            assert ('id="%s"' % href[1:]) in page(), href
            continue
        if href == "playground/":          # the site's own playground page (F-016 2)
            assert os.path.isfile(os.path.join(ROOT, "site", "playground", "index.html"))
            continue
        assert href.startswith(BASE), href
        rel, _, frag = href[len(BASE):].partition("#")
        assert os.path.isfile(os.path.join(ROOT, rel)), rel
        lines = fw_file(rel)
        n_qa += rel in ("docs/QA.md", "docs/NUMBERS.md")
        if frag:
            n = int(frag[1:])
            assert 1 <= n <= len(lines), href
    assert n_qa > 20


def test_no_script_and_nothing_loaded_from_elsewhere():
    p = page()
    assert "<script" not in p and "src=" not in p and "@import" not in p


def test_placeholders_stay():
    p = page()
    assert "<h2>The bench video</h2>\n<p>To come" in p
    assert "<h2>The write-up</h2>\n<p>To come.</p>" in p


# ---------------------------------------------------------------- QA's NUMBERS.md

def numbers_row(rid):
    lines = fw_file("docs/NUMBERS.md")
    for i, ln in enumerate(lines):
        if ln.startswith("| %s |" % rid):
            return i + 1, split(ln)
    raise AssertionError(rid)


def test_tiles_equal_numbers_r1():
    n, c = numbers_row("R1")
    assert c[6] == "confirmed"
    assert re.search(r'tiles: "(.*)"', c[5]).group(1) == facts()["tiles"].value
    linked(facts()["tiles"])


def test_tier_counts_equal_numbers_pg5():
    n, c = numbers_row("PG5")
    assert c[6].startswith("confirmed")
    t1, hid, t2, t2_out = (int(x) for x in re.findall(r"\d+", c[3]))
    v = facts()
    assert v["t1_pass"].value == v["t1_n"].value == t1
    assert (v["t2_pass"].value, v["t2_fail"].value) == (t2, t2_out)
    assert v["t2_n"].value == t2 + t2_out
    for k in ("t1_pass", "t1_n", "t2_pass", "t2_n", "t2_fail"):
        linked(v[k])
    # 106 judge files = 45 + 1 + 59 + the UART reference judge
    judges = int(re.search(r"(\d+) judge files", c[5]).group(1))
    assert judges == t1 + hid + t2 + 1
    assert v["judges_cat"].value == judges and v["judges_cat"].n == n
    assert "(the count QA confirmed)" in page()
    linked(v["judges_cat"])


def test_iss_and_rtl_follow_numbers_pg6_pg7():
    v = facts()
    n6, c6 = numbers_row("PG6")
    m = re.search(r"confirmed for (\d+) of the (\d+) pass rows", c6[5])
    assert (v["iss_confirmed"].value, v["iss_rows"].value) == (int(m.group(1)), int(m.group(2)))
    assert v["iss_needs_run"].value in c6[6] and "needs run" in c6[6]
    n7, c7 = numbers_row("PG7")
    assert "confirmed (%d rows on keyer-s3, %d cases on s3b's RTL)" % (
        v["rtl_rows"].value, v["rtl_cases_cand"].value) in c7[6]
    assert v["rtl_missing"].value == "T58 to T60" and "T58-T60 on the RTL" in c7[6]
    for k in ("iss_confirmed", "iss_rows", "iss_needs_run"):
        linked(v[k])
    # QA's RTL counts are of earlier trees; the page gives the frozen RTL's,
    # from GATELEVEL.md: every judge there is
    linked(v["rtl_frozen"])
    judges = [f for f in os.listdir(os.path.join(ROOT, "tools", "judges")) if re.match(r"test_judge_.*\.py$", f)]
    assert v["rtl_frozen"].value == v["rtl_frozen_all"] == len(judges) == 109
    on_line(v["rtl_frozen"], "109 of 109 passed")
    assert "rtl_missing" in v and v["rtl_missing"].value not in page()
    # the row QA has not confirmed is marked in the tier table
    assert re.search(r"%s</td><td><a [^>]+>pass</a> \(QA: <a [^>]+>not yet confirmed</a>\)"
                     % re.escape(v["iss_needs_run"].value), page())
    # the old count of "RTL" clock cells is gone
    assert "the rows of 65 protocols" not in page()


def test_stale_mutation_score_is_left_out():
    n, c = numbers_row("V23")
    assert c[6].startswith("stale")
    p = page()
    for stale in ("2,118", "2,021", "97 equivalent"):
        assert stale not in p
    linked(facts()["mut_status"], "QA's inventory of figures")
    # the campaign on the frozen RTL is given, as docs/EVIDENCE.md states it
    linked(facts()["mut_frozen"])
    assert facts()["mut_frozen"].value == 3478
    assert "3,340 killed, 0 survived, 63 proved equivalent, 72 judged equivalent on a written reason, 3 that do not compile" in p


def test_numbers_tally():
    lines = fw_file("docs/NUMBERS.md")
    i = [k for k, ln in enumerate(lines) if ln.startswith("**Tally**")][0]
    para = " ".join(lines[i:i + 5])
    t = facts()["qa_tally"]
    assert "(%d rows;" % t["rows"].value in para
    for k, words in (("confirmed", "wholly"), ("stale", "stale"), ("needs_run", "needing a cloud run"),
                     ("no_repro", "with no reproducer")):
        assert "%d %s" % (t[k].value, words) in para
        on_line(t[k], "%d %s" % (t[k].value, words.split()[0]))
        linked(t[k])


# ---------------------------------------------------------------- serializer mode 3

def test_mode3_table_equals_protocols_md():
    lines = fw_file("docs/PROTOCOLS.md")
    sec = between(lines, r"^## Serializer mode 3", r"^## (?!Serializer)")
    rows = [(n, split(ln)) for n, ln in sec if re.match(r"^\| T\d+ ", ln)]
    assert len(rows) == len(facts()["mode3"]) == 3
    tier2 = {split(ln)[0]: split(ln) for ln in lines if re.match(r"^\| T\d+ \| \d+ \|", ln)}
    for (n, c), r in zip(rows, facts()["mode3"]):
        assert r["base"].n == n
        assert r["sck_m3"].value == c[6].split(" (")[0] and "MHz" in r["sck_m3"].value
        assert r["sck_bb"].value == c[7]
        assert r["status"].value == c[2] == "pass"
        # the bit-banged rate is the first version's, in tier 2's Rate column
        order = c[0].split()[0]
        assert tier2[order][9].startswith("SCK " + c[7]), (order, tier2[order][9])
        for k in ("base", "status", "words", "sck_m3", "sck_bb"):
            linked(r[k])


# ---------------------------------------------------------------- the fault matrix

def test_fault_matrix_counts_equal_faults_md():
    lines = fw_file("docs/faults.md")
    sec = between(lines, r"^### 6\.3 Every row", r"^### 6\.4")
    rows = [(n, split(ln)) for n, ln in sec if ln.startswith("| `")]
    v = facts()
    assert v["f_total"].value == len(rows) and v["f_total"].n == rows[0][0]
    linked(v["f_total"])
    count = {}
    for n, c in rows:
        o = c[2].strip("*")
        count.setdefault(o, []).append(n)
    assert {o: f.value for o, f in v["f_outcomes"].items()} == {o: len(ns) for o, ns in count.items()}
    assert set(count) <= {"caught", "silent", "masked", "crash", "n/a"}
    for o, f in v["f_outcomes"].items():
        assert f.n == count[o][0]
        linked(f)
        assert ">%s</a> %s:" % (f.value, html.escape(o)) in page()
    na = [c for n, c in rows if c[2] == "**n/a**"]
    assert sum(f.value for f in v["f_na_why"].values()) == len(na)
    assert v["f_na_why"]["rule 2"].value == len([c for c in na if "rule 2" in c[6]])
    # 6.1: the counted rows against the prediction
    m = re.search(r"^(\d+) of the (\d+) rows came out as predicted\. The (\d+) that did not",
                  "\n".join(lines), re.M)
    ok, total, bad = (int(x) for x in m.groups())
    assert ok + bad == total
    assert (v["f_pred_ok"].value, v["f_pred_n"].value, v["f_pred_bad"].value) == (ok, total, bad)
    for k in ("f_pred_ok", "f_pred_n", "f_pred_bad"):
        on_line(v[k], str(v[k].value))
        linked(v[k])


# ---------------------------------------------------------------- outside cores

def test_outside_cores_equal_outside_cores_md():
    lines = fw_file("docs/outside_cores.md")
    a = [(n, split(ln)) for n, ln in between(lines, r"^### Part A", r"^### Part B") if re.match(r"^\| \d+ \|", ln)]
    b = [(n, split(ln)) for n, ln in between(lines, r"^### Part B", r"^##") if re.match(r"^\| B\d+ \|", ln)]
    v = facts()
    a_pass = [n for n, c in a if c[2] == "pass"]
    assert (v["oa_n"].value, v["oa_pass"].value) == (len(a), len(a_pass))
    assert [f.value for f in v["oa_fail"]] == [c[0] for n, c in a if c[2] != "pass"]
    assert v["oa_pred"].value == "10 of 10"
    on_line(v["oa_pred"], "Part A: 10 of 10 pairs pass")
    b_pass = [n for n, c in b if c[7] == "pass"]
    b_fail = [(n, c) for n, c in b if c[7] != "pass"]
    assert v["ob_n"].value == len(b)
    assert v["ob_faults"].value == len({c[0] for n, c in b}) == 15
    assert v["ob_pass"].value == len(b_pass)
    assert [f.n for f in v["ob_fail"]] == [n for n, c in b_fail]
    assert all(c[7] == "**fail: Keyer bug**" for n, c in b_fail) and v["ob_fail_keyer"]
    assert v["ob_not_hung"].value == len([c for n, c in b if c[5] == "no"]) == len(b)
    assert v["ob_next_ok"].value == len([c for n, c in b if c[6] == "pass"]) == len(b)
    for k in ("oa_n", "oa_pass", "oa_pred", "ob_n", "ob_faults", "ob_pass", "ob_not_hung", "ob_next_ok"):
        linked(v[k])
    for f in v["ob_fail"] + v["oa_fail"]:
        assert f.src.lines[f.n - 1].startswith("| " + f.value.split()[0] + " |")
    # the two firmware bugs, as the file's summary table states them
    bugs = [split(ln) for n, ln in between(lines, r"^\| Bug \| Row \|", r"^$")[2:]]
    assert len(bugs) == len(v["ob_bugs"]) == 2
    for c, bug in zip(bugs, v["ob_bugs"]):
        assert bug["bug"].value == c[0].replace("`", "")
        assert bug["rerun"].value == c[4]
        linked(bug["bug"], ks.plain(bug["bug"].value))
        linked(bug["rerun"])
    assert "The method caught 2 bugs in Keyer." in page()
    assert "licen" not in page().lower()


# ---------------------------------------------------------------- QA results

def test_compared_cycles_equal_qa_md():
    lines = fw_file("docs/QA.md")
    v = facts()
    tot = [ln for ln in lines if ln.startswith("| **total**")][0]
    assert v["qa_cycles"].value == int(re.search(r"\*\*([\d,]+) cycles\*\*", tot).group(1).replace(",", ""))
    on_line(v["qa_cycles"], "{:,}".format(v["qa_cycles"].value))
    linked(v["qa_cycles"])
    # the frozen chip's line: its cycles and its divergences (none)
    fr = [split(ln) for ln in lines if ln.startswith("| **final candidate**")][0]
    assert ks.FROZEN_SRC in fr[0]
    assert v["qa_frozen_cycles"].value == int(re.search(r"\*\*([\d,]+) of", fr[4]).group(1).replace(",", ""))
    assert v["qa_frozen_div"].value == int(fr[5]) == v["qa_frozen_harness"]
    linked(v["qa_frozen_cycles"])
    linked(v["qa_frozen_div"])
    # the rows add up to the total, within their rounding (0.05 M each)
    rows = [split(ln) for n, ln in between(lines, r"^<!-- fuzz-total -->", r"^<!-- /fuzz-total -->")
            if ln.startswith("| ") and not ln.startswith("| Runs") and not ln.startswith("| **")]
    assert len(rows) == len(v["qa_fuzz"])
    mcyc = [float(c[4].rstrip(" M")) for c in rows]
    assert abs(sum(mcyc) * 1e6 - v["qa_cycles"].value) <= 0.05e6 * len(rows)
    # the frozen chip's rows (its src/ tree; gate level on its own layout run only) add up to its line
    # the netlist as the rtl-freeze rows name it, not by number: the new repository's pages carry dates
    own = {c[2] for c in rows if c[1].startswith("rtl-freeze") and "gate-level" in c[2]}
    assert len(own) == 1
    frozen = [float(c[4].rstrip(" M")) for c in rows
              if ks.FROZEN_SRC in c[1] and ("gate-level" not in c[2] or c[2] in own)]
    assert len(frozen) < len([c for c in rows if ks.FROZEN_SRC in c[1]])        # h3's row on the older netlist
    assert abs(sum(frozen) * 1e6 - v["qa_frozen_cycles"].value) <= 0.05e6 * len(frozen)
    # any report on the frozen chip is marked as the harness's fault, and the page says so
    reports = [c[5] for c in rows if ks.FROZEN_SRC in c[1] and int(c[5].split(" (")[0])]
    assert all("a fault of the harness, not of the chip" in r for r in reports)
    assert sum(int(r.split(" (")[0]) for r in reports) == v["qa_frozen_div"].value
    if reports:
        assert "0 divergences in the chip" in page() and "traced to the test harness" in page()
        linked(v["qa_frozen_why"])
    for r in v["qa_fuzz"]:
        linked(r["cycles"])
        linked(r["div"])
    linked(v["qa_fuzz_heading"])


def test_coverage_equals_qa_md():
    lines = fw_file("docs/QA.md")
    v = facts()
    n, all_row = [(i + 1, split(ln)) for i, ln in enumerate(lines) if ln.startswith("| **all** |")][0]
    c = v["qa_cov"]
    assert (c["line_suite"].value, c["toggle_suite"].value, c["line"].value, c["toggle"].value) == tuple(all_row[1:5])
    assert c["line"].n == n and c["left"].value == int(all_row[5])
    status = " ".join(status_block(lines))
    assert "line %s, toggle %s" % (re.search(r"\((.*)\)", c["line"].value).group(1),
                                   re.search(r"\((.*)\)", c["toggle"].value).group(1)) in status
    m = re.search(r"of the (\d+) points left,\s+(\d+) unreachable \(failing formal covers\), (\d+) reached", status)
    assert (int(m.group(1)), int(m.group(2)), int(m.group(3))) == (
        c["left"].value, v["qa_cov_unreach"].value, v["qa_cov_directed"].value)
    assert v["qa_cov_unreach"].value + v["qa_cov_directed"].value == c["left"].value
    for k in ("line_suite", "toggle_suite", "line", "toggle", "left"):
        linked(c[k])
    for k in ("qa_cov_run", "qa_cov_unreach", "qa_cov_directed"):
        linked(v[k])


def status_block(lines):
    """The lines of QA.md's status block (its first fenced block)."""
    i = lines.index("```")
    return lines[i + 1:lines.index("```", i + 1)]


def test_red_team_equals_qa_md():
    lines = fw_file("docs/QA.md")
    v = facts()
    rows = [(n, split(ln)) for n, ln in between(lines, r"^## Red team", r"^## (?!Red)") if re.match(r"^\| \d+ \|", ln)]
    assert v["qa_rt_n"].value == len(rows) == len(v["qa_rt_rows"])
    found, nothing, evidence = [], [], []
    for (n, c), r in zip(rows, v["qa_rt_rows"]):
        ids = re.findall(r"\*\*([HS]\d+[a-z]?)\*\*", c[3])
        assert r["found"] == len(ids) and r["cell"].n == n
        found += ids
        if not ids:
            if c[3].lower().lstrip("*").startswith("nothing"):
                nothing.append(c[0])
            else:                       # the project's evidence or tools, not the chip: QA's ids P and F
                assert re.search(r"\((?:P|F|G)\d", c[3]) and not r["chip"], c
                evidence.append(c[0])
    assert nothing == v["qa_rt_nothing"] and evidence == v["qa_rt_evidence"]
    assert v["qa_rt_chip"] + len(evidence) == len(rows)
    assert v["qa_rt_findings"] == len(found)
    # the status block lists the same findings
    status = " ".join(status_block(lines))
    listed = re.search(r"Red team:\s+\d+ attempts .*?\(((?:[HS]\d+[a-z]?(?:, )?)+) found;", status).group(1)
    assert sorted(found) == sorted(s.strip() for s in listed.split(","))
    linked(v["qa_rt_n"])
    linked(v["qa_rt_tests"])
    for r in v["qa_rt_rows"]:
        linked(r["cell"], ("%d finding%s" % (r["found"], "" if r["found"] == 1 else "s")) if r["found"] else (
            "nothing" if r["chip"] else "gaps in the evidence or a tool"))
    # open bugs as the status block states them
    assert re.search(r"^Open bugs: chip none;", "\n".join(lines), re.M)
    m = re.search(r"^ +(\d+) settled in the spec", "\n".join(lines), re.M)
    assert v["qa_settled"].value == int(m.group(1))
    named = re.search(r"^Open bugs: .*?; firmware ([^.]*)\.", "\n".join(lines), re.M).group(1)
    assert v["qa_open_fw"].value == len(re.findall(r"F\d+", named)) > 0
    for k in ("qa_open", "qa_settled", "qa_open_fw"):
        linked(v[k])


def test_no_internal_ids_on_the_page():
    """The page is one a reader sees first: no decision, factory, bug-ledger
    or QA finding ids, and no internal stage names (they stay in the files it
    links to)."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style.*?</style>", "", page(), flags=re.S)))
    bad = re.findall(r"\b(?:D-\d{3}|FB?-\d{3}|BUGS \d+|[HS]\d{1,2}[a-z]?|s[0-9][a-z]?|keyer-s\d|stage \d[a-z]?|V\d{1,2})\b", text)
    assert not bad, bad
