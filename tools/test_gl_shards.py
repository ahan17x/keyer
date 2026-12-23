"""test/gl_shards.py and test/gl_report.py, the gate-level workflow's planner
and report (.github/workflows/gl_full.yaml, D-104 2, D-106)."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TEST = os.path.join(HERE, "..", "test")
sys.path.insert(0, TEST)

import gl_shards  # noqa: E402


def test_every_test_but_the_excluded_is_in_exactly_one_shard():
    import re
    every = gl_shards.tests()
    out = gl_shards.NOT_AT_GATE_LEVEL
    assert set(out) <= set(every)
    seen = []
    for sh in gl_shards.shards(12):
        names = re.match(r"\^\((.*)\)\\Z$", sh["filter"]).group(1).split("|")
        seen += [n.replace("\\", "") for n in names]
        assert sh["modules"].split(",") == sorted({n.split(".")[0] for n in seen[-len(names):]})
    assert sorted(seen) == sorted(t for t in every if t not in out)


def _xml(path, rows):
    cases = "".join(
        '<testcase classname="%s" name="%s" time="1">%s</testcase>' % (m, n, "<failure message='x'/>" if bad else "")
        for m, n, bad in rows)
    open(path, "w").write("<testsuites><testsuite>%s</testsuite></testsuites>" % cases)


def _report(*files):
    return subprocess.run([sys.executable, os.path.join(TEST, "gl_report.py"), "--expect-all", *files],
                          capture_output=True, text=True)


def test_report_lists_the_excluded_as_not_run_and_rejects_a_result_for_one(tmp_path):
    run = [t for t in gl_shards.tests() if t not in gl_shards.NOT_AT_GATE_LEVEL]
    ok = tmp_path / "ok.xml"
    _xml(ok, [(t.split(".")[0], t.split(".")[1], False) for t in run])
    r = _report(str(ok))
    assert r.returncode == 0, r.stdout
    for t in gl_shards.NOT_AT_GATE_LEVEL:
        assert "not run  " + t in r.stdout
    extra = tmp_path / "extra.xml"
    t = sorted(gl_shards.NOT_AT_GATE_LEVEL)[0]
    _xml(extra, [(t.split(".")[0], t.split(".")[1], False)])
    r = _report(str(ok), str(extra))
    assert r.returncode == 1 and "has a result" in r.stdout
    short = tmp_path / "short.xml"
    _xml(short, [(t.split(".")[0], t.split(".")[1], False) for t in run[1:]])
    r = _report(str(short))
    assert r.returncode == 1 and "no result: " + run[0] in r.stdout
