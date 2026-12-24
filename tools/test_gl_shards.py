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


# ---- red team 15 G5: gl_report.py on gl_full run 51370192306's real results
# (tools/testdata/gl_full_51370192306: the 12 zero-delay and 12 timing files
# of its gl_full_results artifact) and on QA's planted copies of them
# (test/qa/redteam_15/report_plants/plant_results.py on branch qa: R1 one
# test skipped, R2 one test <error>, R3 one timing test missing). Before the
# fix gl_report.py passed all three.

import glob  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402

import gl_report  # noqa: E402
import pytest  # noqa: E402

REAL = os.path.join(HERE, "testdata", "gl_full_51370192306")
# the timing groups as run 51370192306 ran them, so the fixture does not
# depend on later edits to gl_shards.TIMING_GROUPS
REAL_GROUPS = {
    "tile0": ["test.test_lockstep_uart_loopback", "test_s1.test_s1_id_version", "test_s1.test_s1_wrap_511_to_0",
              "test.test_lockstep_replay_host_waveform_and_loopback_capture",
              "test_mut_core.test_lockstep_capture_groups_and_idle_entries"],
    "ser_xbar": ["test_ser.test_lockstep_ser_manchester_tx", "test_ser.test_lockstep_ser_nrzi_rx",
                 "test_xbar2.test_x2_pass_latency_two_every_pin_every_source", "test_xbar2.test_x2_random_lockstep"],
    "tiles": ["test_mut_tiles.test_every_tile_alu_flags_branches_status", "test_mut_tiles.test_every_tile_inb_inw_levels",
              "test_h3.test_h3_tile1_256_pc_write_in_start_cycle"],
    "n3": ["test_keyer_n.test_n3_can_tiles_0_2_uart_tile_1"],
}


def _real_tests():
    got = []
    for f in glob.glob(os.path.join(REAL, "gl_*.xml")):
        got += ["%s.%s" % (r[0], r[1]) for r in gl_report.read(f)]
    return got


@pytest.fixture
def real(tmp_path, monkeypatch):
    """A copy of the real results; the suite and the timing groups as that run had them."""
    d = tmp_path / "real"
    shutil.copytree(REAL, d)
    suite = _real_tests() + sorted(gl_shards.NOT_AT_GATE_LEVEL)
    monkeypatch.setattr(gl_shards, "tests", lambda: list(suite))
    monkeypatch.setattr(gl_shards, "TIMING_GROUPS", REAL_GROUPS)
    return d


def _run(capsys, *args):
    code = gl_report.main([str(a) for a in args])
    return code, capsys.readouterr().out


def _edit(path, f):
    t = open(path).read()
    u = f(t)
    assert u != t, path
    open(path, "w").write(u)


def test_report_passes_run_51370192306(real, capsys):
    code, out = _run(capsys, "--expect-all", *sorted(glob.glob(str(real / "gl_*.xml"))))
    assert code == 0, out
    assert "109 tests: 109 passed, 0 failed, 0 errored, 0 skipped" in out
    for c in gl_shards.TIMING_CORNERS:
        code, out = _run(capsys, "--expect-timing", c, *sorted(glob.glob(str(real / ("timing_%s_*.xml" % c)))))
        assert code == 0, out
        assert "13 tests: 13 passed, 0 failed, 0 errored, 0 skipped" in out
        assert "timing %s: 4 of 4 groups, 13 of 13 tests with a result" % c in out


def test_report_fails_qa_plant_r1_skipped(real, capsys):
    _edit(real / "gl_0.xml", lambda t: re.sub(r'(<testcase [^>]*>)',
          r'\1<skipped message="planted: skipped at gate level" />', t, count=1))
    code, out = _run(capsys, "--expect-all", *sorted(glob.glob(str(real / "gl_*.xml"))))
    assert code == 1, out
    assert "1 skipped" in out and "skipped, and not listed in gl_shards.NOT_AT_GATE_LEVEL" in out


def test_report_fails_qa_plant_r2_error(real, capsys):
    _edit(real / "gl_0.xml", lambda t: re.sub(r'(<testcase [^>]*>)',
          r'\1<error message="planted: Test initialization failed" />', t, count=1))
    code, out = _run(capsys, "--expect-all", *sorted(glob.glob(str(real / "gl_*.xml"))))
    assert code == 1, out
    assert "108 passed, 0 failed, 1 errored" in out and "planted: Test initialization failed" in out


def test_report_fails_qa_plant_r3_timing_test_missing(real, capsys):
    _edit(real / "timing_slow_tile0.xml", lambda t: re.sub(
        r'<testcase classname="test" name="test_lockstep_uart_loopback".*?</testcase>', '', t, count=1, flags=re.S))
    code, out = _run(capsys, "--expect-timing", "slow", *sorted(glob.glob(str(real / "timing_slow_*.xml"))))
    assert code == 1, out
    assert "timing slow tile0: no result: test.test_lockstep_uart_loopback" in out


def test_report_fails_a_missing_or_foreign_timing_file(real, capsys):
    files = sorted(glob.glob(str(real / "timing_typ_*.xml")))
    code, out = _run(capsys, "--expect-timing", "typ", *[f for f in files if not f.endswith("_n3.xml")])
    assert code == 1 and "timing typ: no results file for group n3" in out, out
    code, out = _run(capsys, "--expect-timing", "typ", *files, str(real / "timing_slow_n3.xml"))
    assert code == 1 and "not a timing results file of corner typ" in out, out


def test_report_allows_only_the_listed_skips(tmp_path, capsys):
    # poison.yaml runs the whole suite on the RTL, where the two tests of
    # NOT_AT_GATE_LEVEL skip: those skips pass, any other fails
    listed = sorted(gl_shards.NOT_AT_GATE_LEVEL)[0].split(".")
    p = tmp_path / "r.xml"
    p.write_text('<testsuites><testsuite><testcase classname="%s" name="%s" time="0"><skipped/></testcase>'
                 '<testcase classname="test" name="test_x" time="1"/></testsuite></testsuites>' % tuple(listed))
    code, out = _run(capsys, p)
    assert code == 0, out
    p.write_text('<testsuites><testsuite><testcase classname="test" name="test_x" time="0"><skipped/></testcase>'
                 '</testsuite></testsuites>')
    code, out = _run(capsys, p)
    assert code == 1 and "not listed" in out, out


def test_timing_groups_are_gate_level_tests_and_drive_the_workflow():
    every = set(gl_shards.tests())
    for g, ts in gl_shards.TIMING_GROUPS.items():
        assert len(set(ts)) == len(ts), g
        for t in ts:
            assert t in every and t not in gl_shards.NOT_AT_GATE_LEVEL, (g, t)
    # the workflow takes its timing matrix from gl_shards (no hand-written filters)
    y = open(os.path.join(HERE, "..", ".github", "workflows", "gl_full.yaml")).read()
    assert "gl_shards.py --timing" in y and "filter: '^(" not in y
