"""tools/gl_sdf.py, the SDF harness (docs/GL_SDF.md section 4,
docs/GL_SDF_HARNESS.md), and its consistency with the workflow
(.github/workflows/gl_sdf.yaml), the testbench and the page."""

import hashlib
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gl_catalogue as gc  # noqa: E402
import gl_sdf as gs  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "gl_sdf.yaml")
PAGE = os.path.join(ROOT, "docs", "GL_SDF_HARNESS.md")
PRE = os.path.join(ROOT, "docs", "GL_SDF.md")


def _read(path):
    with open(path) as f:
        return f.read()


SDF = """(DELAYFILE
 (SDFVERSION "3.0")
 (TIMESCALE 1ns)
 (CELL
  (CELLTYPE "tt_um_ahan17x_keyer")
  (INSTANCE)
  (DELAY
   (ABSOLUTE
    (INTERCONNECT clk clkbuf.A (0.1:0.1:0.1) (0.1:0.1:0.1))
    (INTERCONNECT _1_.Y tile0\\.u_tile\\.u_imem\\.u_sram.A_WEN (0.0:0.0:0.0) (0.0:0.0:0.0))
    (INTERCONNECT tile0\\.u_tile\\.u_imem\\.u_sram.A_DOUT[0] _2_.A (0.0:0.0:0.0) (0.0:0.0:0.0))
    (INTERCONNECT _1_.Y _2_.B (0.002:0.002:0.002) (0.002:0.002:0.002))
   )
  )
 )
 (CELL
  (CELLTYPE "sg13cmos5l_buf_1")
  (INSTANCE _1_)
  (DELAY
   (ABSOLUTE
    (IOPATH A X (0.1:0.1:0.1) (0.1:0.1:0.1))
   )
  )
 )
 (CELL
  (CELLTYPE "RM_IHPSG13_1P_512x16_c2_bm_bist")
  (INSTANCE tile0\\.u_tile\\.u_imem\\.u_sram)
  (DELAY
   (ABSOLUTE
    (IOPATH A_CLK A_DOUT[0] (3.7:3.7:3.7) (3.7:3.7:3.7))
   )
  )
 )
)
"""


def test_filter_drops_the_sram_entries_and_keeps_everything_else(tmp_path):
    src, dst = tmp_path / "a.sdf", tmp_path / "b.sdf"
    src.write_text(SDF)
    r = gs.filter_sdf(str(src), str(dst))
    assert r["cells"] == [("RM_IHPSG13_1P_512x16_c2_bm_bist", "tile0\\.u_tile\\.u_imem\\.u_sram")]
    assert r["interconnects"] == 2
    out = dst.read_text()
    # every line kept, in order, but the two escaped INTERCONNECTs and the
    # SRAM's whole CELL block
    rm = SDF.index(' (CELL\n  (CELLTYPE "RM_')
    end = SDF.index("\n )\n", rm) + len("\n )\n")
    want = [ln for ln in (SDF[:rm] + SDF[end:]).splitlines() if "\\" not in ln]
    assert out.splitlines() == want
    assert out.count("(CELL\n") == 2 and out.count("(INTERCONNECT") == 2 and out.count("(") == out.count(")")


def test_the_filter_expects_the_runs_three_srams(tmp_path):
    assert (gs.SRAM_CELLS, gs.SRAM_INTERCONNECTS) == (3, 337)
    (tmp_path / "a.sdf").write_text(SDF)
    # one SRAM dropped where the run has three: refuses
    assert gs.main(["filter", str(tmp_path / "a.sdf"), str(tmp_path / "b.sdf")]) == 1
    # and leaves no output: the next make would take it as up to date and simulate on it
    assert sorted(os.listdir(tmp_path)) == ["a.sdf"]


SIG = hashlib.sha256(b"not a real signature").hexdigest() * 3


def _round(tmp_path, R=None, sig=SIG, rnd=gc.SDF_ROUND):
    if R is None:
        R = hashlib.sha256(bytes.fromhex(sig)).hexdigest() if sig != "zz" else "0" * 64
    p = tmp_path / "GL_SDF.md"
    p.write_text("## 7. x\n\nR = `%s` in a section before 8\n\n## 8. Result\n\n**The round.** Round %d, fetched.\n\n"
                 "- signature `%s`\n- randomness **R = `%s`**\n" % ("1" * 64, rnd, sig, R))
    return str(p), R


def test_the_round_is_read_from_section_8_and_checked(tmp_path):
    p, R = _round(tmp_path)
    assert gs.read_round(p) == R
    for kw, why in (({"rnd": gc.SDF_ROUND + 1}, "does not name round"),
                    ({"R": "0" * 64}, "SHA-256 of the signature"),
                    ({"R": R.upper()}, "64 lowercase hex"),
                    ({"sig": "zz"}, "signature")):
        p, _ = _round(tmp_path, **kw)
        with pytest.raises(ValueError, match=why):
            gs.read_round(p)
    q = tmp_path / "not_yet.md"
    q.write_text("## 8. Result\n\nRound %d: not yet fetched.\n" % gc.SDF_ROUND)
    with pytest.raises(ValueError, match="not filled in"):
        gs.read_round(str(q))
    # the draw refuses without a value, and --R must agree with the page's
    assert gs.main(["draw", "--round", str(q)]) == 1
    p, R = _round(tmp_path)
    assert gs.main(["draw", "--round", p]) == 0
    assert gs.main(["draw", "--round", p, "--R", "0" * 64]) == 1
    assert gs.main(["draw", "--round", str(q), "--R", "0" * 64]) == 0


def test_the_pages_round_gives_the_recorded_draw():
    """docs/GL_SDF.md section 8: the R the workflow reads on a push, and
    the twelve judges the page lists, in key order."""
    R = gs.read_round()
    drawn = gc.sdf_draw(R)
    with open(PRE) as f:
        sec = f.read().split("## 8. Result", 1)[1]
    assert ", ".join(drawn) in " ".join(sec.split())


def test_draw_writes_a_judge_by_corner_matrix(tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert gs.main(["draw", "--round", str(tmp_path / "none"), "--R", "0" * 64, "--github"]) == 0
    kv = dict(line.split("=", 1) for line in out.read_text().splitlines())
    drawn = gc.sdf_draw("0" * 64)
    assert kv["judges"] == ",".join(drawn)
    m = json.loads(kv["matrix"])["include"]
    assert len(m) == 36 and {(e["judge"], e["corner"]) for e in m} == {(j, c) for j in drawn for c in gc.SDF_CORNERS}


def _rep(corner, named, others=(), clk=gs.CLK_PS):
    pads = {gs.NAMED_PAD: {"min_ps": named[0], "max_ps": named[1], "changes": 10}}
    for i, (lo, hi) in enumerate(others):
        pads["uio_out[%d]" % i] = {"min_ps": lo, "max_ps": hi, "changes": 3}
    return {"corner": corner, "clk_ps": clk, "pads": pads}


def test_delays_check_wants_every_delay_positive_inside_the_period_and_ordered():
    f, t, s = gs.CORNERS
    good = {f: _rep(f, (300, 900)), t: _rep(t, (500, 1500)), s: _rep(s, (900, 2600))}
    assert gs.delays_check(good)[1]
    assert not gs.delays_check({f: good[f], t: good[t]})[1]                      # a corner missing
    assert not gs.delays_check(dict(good, **{t: _rep(t, (300, 1500))}))[1]      # min not ordered
    assert not gs.delays_check(dict(good, **{s: _rep(s, (900, 1400))}))[1]      # max not ordered
    assert not gs.delays_check(dict(good, **{f: _rep(f, (300, 900), [(0, 5)])}))[1]       # a zero delay
    assert not gs.delays_check(dict(good, **{s: _rep(s, (900, 2600), [(1, gs.CLK_PS)])}))[1]  # past the edge
    text, ok = gs.delays_check(good)
    assert ok and text.splitlines()[-1] == "delays present: pass"


def test_control_check_wants_the_slow_corner_at_7_5_ns_failing_in_the_comparison():
    r = {"corner": gs.CONTROL_CORNER, "clk_ps": 7500, "failed": True,
         "message": "cycle 9: pads differ from the model at uo2 (pin 18); ..."}
    assert gs.control_check(r)[1]
    assert not gs.control_check(dict(r, failed=False, message=None))[1]
    assert not gs.control_check(dict(r, message="the firmware never started"))[1]
    assert not gs.control_check(dict(r, clk_ps=16667))[1]
    assert not gs.control_check(dict(r, clk_ps=10000))[1]          # the registered period, replaced (F-020)
    assert not gs.control_check(dict(r, corner="nom_typ_1p20V_25C"))[1]


def _xml(path, name, status):
    body = {"passed": "", "failed": '<failure message="x"/>', "skipped": "<skipped/>"}[status]
    path.write_text('<?xml version="1.0"?><testsuites><testsuite name="t"><testcase classname="test_catalogue_pads" '
                    'name="%s" time="1">%s</testcase></testsuite></testsuites>' % (name, body))


def test_summary_counts_each_case_once_with_not_run_and_no_result(tmp_path):
    f, t, s = gs.CORNERS
    (tmp_path / "x").mkdir()
    _xml(tmp_path / "x" / ("results_uart__%s.xml" % f), "test_pads_uart", "passed")
    _xml(tmp_path / ("results_uart__%s.xml" % t), "test_pads_uart", "passed")
    _xml(tmp_path / ("results_uart__%s.xml" % s), "test_pads_uart", "failed")
    _xml(tmp_path / ("results_dali__%s.xml" % f), "test_pads_dali", "skipped")
    (tmp_path / ("timeout_dali__%s" % t)).write_text("")
    res = gs.case_results(str(tmp_path))
    assert res == {("uart", f): "passed", ("uart", t): "passed", ("uart", s): "failed",
                   ("dali", f): "failed", ("dali", t): "not run"}
    text, ok = gs.summary(res, ["uart", "dali"])
    assert not ok
    assert text.splitlines()[-1] == "SDF cases: 6; passed 2, failed 2, not run 1, no result 1"
    assert "passed per corner: %s 1 of 2, %s 1 of 2, %s 0 of 2" % (f, t, s) in text
    for c in gs.CORNERS:
        _xml(tmp_path / ("results_dali__%s.xml" % c), "test_pads_dali", "passed")
        _xml(tmp_path / ("results_uart__%s.xml" % c), "test_pads_uart", "passed")
    # a results file beats a stale timeout marker of the same case
    text, ok = gs.summary(gs.case_results(str(tmp_path)), ["uart", "dali"])
    assert ok and text.splitlines()[-1].startswith("SDF cases: 6; passed 6,")
    assert gs.summary({}, [])[1] is False
    assert gs.main(["summary", str(tmp_path), "--judges", "uart,dali"]) == 0
    assert gs.main(["summary", str(tmp_path), "--judges", "uart,dali,midi"]) == 1


def _job(wf, name):
    m = re.search(r"\n  %s:\n(.*?)(?=\n  [a-z_]+:\n|\Z)" % name, wf, re.S)
    assert m, name
    return m.group(1)


def test_the_workflow_is_gated_draws_checks_then_runs_each_case_alone():
    wf = _read(WORKFLOW)
    gate = "if: github.event_name == 'workflow_dispatch' || contains(github.event.head_commit.message, '[gl-sdf]')"
    for job in ("draw", "prepare", "checks", "checks_count", "case"):
        assert gate in _job(wf, job), job
    assert "if: always() && needs.draw.result == 'success'" in _job(wf, "count")
    assert "github.event.inputs.randomness || ''" in wf
    # the netlist and the SDF of the registered run
    run = re.search(r'GDS_RUN: "(\d+)"', wf).group(1)
    assert "**%s**" % run in _read(PRE)
    assert "name: tt_submission" in wf and "name: GDS_logs" in wf and "runs/wokwi/final/sdf/" in wf
    # draw, then the checks at all three corners, then the cases, then the count
    assert "python tools/gl_sdf.py draw --github" in _job(wf, "draw")
    corners = re.search(r"corner: \[([^\]]*)\]", _job(wf, "checks")).group(1)
    assert [c.strip() for c in corners.split(",")] == list(gc.SDF_CORNERS)
    checks = _job(wf, "checks")
    assert "COCOTB_TEST_FILTER=test_sdf_delays" in checks
    assert "KEYER_CLK_PS=%d" % gs.CONTROL_CLK_PS in checks and "COCOTB_TEST_FILTER=test_sdf_control_short_clock" in checks
    assert "if: matrix.corner == '%s'" % gs.CONTROL_CORNER in checks
    cc = _job(wf, "checks_count")
    assert " ".join("reports/delays_%s.json" % c for c in gc.SDF_CORNERS) in cc
    assert "python tools/gl_sdf.py control reports/control_%s.json" % gs.CONTROL_CORNER in cc
    case = _job(wf, "case")
    assert "needs: [draw, checks_count]" in case and "fromJSON(needs.draw.outputs.matrix)" in case
    assert "KEYER_CATALOGUE=$J" in case and "GATES=yes make SDF=$C" in case
    assert "COCOTB_TEST_MODULES=test_catalogue_pads" in case and "KEYER_REQUIRE_SIGROK=1" in case
    assert "KEYER_CLK_PS" not in case                                   # the Makefile's 16.667 ns
    assert "results_${J}__${C}.xml" in case and "timeout_${J}__${C}" in case
    count = _job(wf, "count")
    assert 'python tools/gl_sdf.py summary results --judges "$JUDGES"' in count
    assert "needs: [draw, checks_count, case]" in count


def test_the_time_limits_fit_the_job_limit():
    wf = _read(WORKFLOW)
    case_min = int(re.search(r'CASE_MINUTES: "(\d+)"', wf).group(1))
    job_min = int(re.search(r"timeout-minutes: (\d+)", _job(wf, "case")).group(1))
    assert case_min + 10 <= job_min <= 360                     # docs/FACTS.md G1: 6 h a job
    assert "CASE_MINUTES = %d" % case_min in _read(PAGE)


def test_the_testbench_and_makefile_use_the_harness_numbers():
    tb = _read(os.path.join(ROOT, "test", "tb.v"))
    m = re.search(r"`define SDF_IN_DELAY ([0-9.]+)", tb)
    assert round(float(m.group(1)) * 1000) == gs.INPUT_DELAY_PS
    assert "$sdf_annotate(`SDF_FILE, user_project)" in tb
    mk = _read(os.path.join(ROOT, "test", "Makefile"))
    assert "KEYER_CLK_PS    ?= %d" % gs.CLK_PS in mk
    assert "-gspecify -ginterconnect -DSDF" in mk and "tools/gl_sdf.py filter" in mk
    pre = _read(PRE)
    assert "**16.667 ns**" in pre and gs.CLK_PS == 16667
    # section 4 registered 10 ns; section 8 records the measured replacement (F-020)
    assert "the control uses 10 ns" in pre and gs.CONTROL_CLK_PS == 7500
    sec8 = pre[pre.index("## 8. Result"):]
    assert "replacement control: **7.5 ns**" in sec8
    assert "does not include the SRAM's clock-to-output delay" in sec8
    sys.path.insert(0, os.path.join(ROOT, "test"))
    with open(os.path.join(ROOT, "test", "test_gl_sdf.py")) as f:
        src = f.read()
    assert "SLOW_CRITICAL_PS = 14588" in src and "16.667 - 2.079 = 14.588" in pre


def test_the_page_states_the_harness_numbers():
    page = _read(PAGE)
    for s in ("3.334 ns", "16.667 ns", "-gspecify", "-ginterconnect", "$sdf_annotate",
              "%d CELL" % gs.SRAM_CELLS, "%d INTERCONNECT" % gs.SRAM_INTERCONNECTS,
              "10 ns", "7.5 ns", "SDF_SRAM=1", "tools/gl_sdf.py", "The named pad\nis uo0"):
        assert s in page, s
    assert gs.NAMED_PAD == "uo_out[0]"


def test_sram_model_delays_the_output_by_the_sdfs_largest_sram_iopath(tmp_path):
    sdf = SDF.replace('(IOPATH A_CLK A_DOUT[0] (3.7:3.7:3.7) (3.7:3.7:3.7))',
                      '(IOPATH A_CLK A_DOUT[0] (3.7:3.71:3.72) (3.6:3.6:3.6))\n'
                      '    (IOPATH A_CLK A_DOUT[1] (3.8:3.81:3.815) (3.7:3.7:3.7))\n'
                      '    (IOPATH A_MEN A_DOUT[1] (9.9:9.9:9.9) (9.9:9.9:9.9))')
    sdf = sdf.replace("\n)\n", '\n (CELL\n  (CELLTYPE "RM_IHPSG13_1P_256x16_c2_bm_bist")\n'
                      '  (INSTANCE tile1\\\\.u_tile\\\\.u_imem\\\\.u_sram)\n  (DELAY\n   (ABSOLUTE\n'
                      '    (IOPATH A_CLK A_DOUT[0] (3.0:3.0:3.0) (2.9:2.9:2.9))\n   )\n  )\n )\n)\n')
    (tmp_path / "a.sdf").write_text(sdf)
    tco = gs.sram_tco(str(tmp_path / "a.sdf"))
    # A_CLK paths only, the largest of rise and fall, min:typ:max
    assert tco == {"RM_IHPSG13_1P_512x16_c2_bm_bist": 3.815, "RM_IHPSG13_1P_256x16_c2_bm_bist": 3.0}
    core = os.path.join(ROOT, "macro", "RM_IHPSG13_1P_512x16_c2_bm_bist",
                        "RM_IHPSG13_1P_core_behavioral_bm_bist.v")
    dst = tmp_path / "core.v"
    assert gs.sram_model(core, str(dst), tco) == {9: 3.815, 8: 3.0}
    a, b = _read(core).splitlines(), dst.read_text().splitlines()
    changed = [ln for ln in b if ln not in a]
    assert changed == ["// tools/gl_sdf.py sram-model: the clock-to-output delay from the run's SDF",
                       "assign #((P_ADDR_WIDTH == 9) ? 3.815 : 3.000) A_DOUT = dr_r;"]
    assert [ln for ln in a if ln not in b] == [gs.SRAM_DOUT_LINE]
    with pytest.raises(ValueError):
        gs.sram_model(core, str(dst), {"RM_IHPSG13_1P_512x16_c2_bm_bist": 3.8})


def test_the_sram_build_substitutes_the_core_model_in_place():
    mk = _read(os.path.join(ROOT, "test", "Makefile"))
    assert ("VERILOG_SOURCES := $(patsubst $(MACRO_DIR)/RM_IHPSG13_1P_core_behavioral_bm_bist.v,"
            "$(SDF_SRAM_CORE),$(VERILOG_SOURCES))") in mk
    assert "SIM_BUILD        = sim_build/gl_sdf_$(SDF)_sram" in mk
    wf = _read(WORKFLOW)
    case_job = wf[wf.index("\n  case:"):]
    assert "SDF_SRAM" not in case_job               # the drawn cases run without the SRAM's delay
    assert wf.count("make SDF=$C SDF_SRAM=1") == 1 and "KEYER_SDF_SWEEP=%d,%d" % gs.SRAM_CHECK_PS in wf
    assert "gl_sdf.py sram-check reports/sram_nom_slow_1p08V_125C.json" in wf


def test_sram_check_wants_a_pass_at_16667_and_a_comparison_failure_at_10000():
    bad = {"failed": True, "message": "cycle 4849: pads differ from the model at uo5 (pin 21)"}
    r = {"corner": gs.CONTROL_CORNER, "sram_delay": True,
         "periods": {"16667": {"failed": False, "message": None}, "10000": bad}}
    assert gs.sram_check(r)[1]
    assert not gs.sram_check(dict(r, sram_delay=False))[1]
    assert not gs.sram_check(dict(r, periods={"16667": r["periods"]["16667"]}))[1]
    assert not gs.sram_check(dict(r, periods={"16667": bad, "10000": bad}))[1]
    assert not gs.sram_check(dict(r, periods={"16667": r["periods"]["16667"],
                                              "10000": {"failed": True, "message": "timeout"}}))[1]
