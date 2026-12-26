"""tools/gl_catalogue.py: the gate-level catalogue's shards and its count
(.github/workflows/gl_catalogue.yaml)."""

import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gl_catalogue as gc  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW = os.path.join(ROOT, ".github", "workflows", "gl_catalogue.yaml")


def test_every_judge_with_an_rtl_case_is_in_exactly_one_shard():
    ids = gc.judges()
    assert len(ids) > 100 and "uart" in ids and "dali" in ids
    weights = {j: gc.weight(j) for j in ids}
    bins = gc.plan(weights, gc.SHARDS)
    placed = [j for _, ids_ in bins for j in ids_]
    assert sorted(placed) == sorted(ids + ["control"])
    assert len(bins) == gc.SHARDS
    # longest first onto the lightest shard: no shard is longer than the
    # mean by more than the longest judge
    mean = sum(c for c, _ in bins) / float(len(bins))
    assert max(c for c, _ in bins) <= mean + max(weights.values())
    # the matrix the workflow reads
    m = gc.matrix(bins)
    assert [e["shard"] for e in m["include"]] == ["%02d" % i for i in range(gc.SHARDS)]
    assert json.loads(json.dumps(m)) == m


def test_weight_counts_the_host_traffic_and_the_run():
    # dali: a 2-byte message; the weight is the run, the SPI load rounded to
    # the harness's 500-cycle steps, and the readback
    w = gc.weight("dali")
    sys.path.insert(0, os.path.join(ROOT, "tools", "judges"))
    import test_judge_dali as d
    case = d.rtl_case(d.RTL_CLK_HZ)
    assert w - case["cycles"] - gc.READBACK in range(500, 40000, 500)
    assert gc.spi_cycles(1) == 144                 # test.py's SpiMaster at half = 4: 16 + 2 x 64


def test_plan_is_deterministic_and_puts_the_controls_on_the_lightest_shard():
    weights = {"a": 50, "b": 40, "c": 30, "d": 20, "e": 10}
    bins = gc.plan(weights, 2)
    assert bins == gc.plan(dict(reversed(list(weights.items()))), 2)
    assert [ids for _, ids in bins] == [["a", "d", "e"], ["b", "c", "control"]]
    assert gc.plan({"a": 1}, 4) == [(1 + gc.CONTROL_CYCLES, ["a", "control"])]


def _results(path, cases):
    body = "".join('<testcase classname="test_catalogue_pads" name="%s" time="1">%s</testcase>'
                   % (name, {"passed": "", "failed": '<failure message="x"/>',
                             "skipped": "<skipped/>"}[st]) for name, st in cases)
    path.write_text('<?xml version="1.0"?><testsuites><testsuite name="t">%s</testsuite></testsuites>' % body)


def test_summary_counts_passed_failed_and_missing(tmp_path):
    (tmp_path / "a").mkdir()
    _results(tmp_path / "a" / "results_uart.xml", [("test_pads_uart", "passed")])
    _results(tmp_path / "results_dali.xml", [("test_pads_dali", "failed")])
    _results(tmp_path / "results_lm75.xml", [("test_pads_lm75", "skipped")])
    _results(tmp_path / "results_control.xml", [(c, "passed") for c in gc.CONTROLS])
    (tmp_path / "results_broken.xml").write_text("<testsuites")       # a killed run
    res = gc.results(str(tmp_path))
    text, ok = gc.summary(res, ["uart", "dali", "lm75", "midi"])
    assert not ok
    assert text.splitlines()[0] == ("Gate-level catalogue: 4 judges with an rtl_case(); "
                                    "run 3, passed 1, failed 3")
    assert "failed: dali, lm75" in text and "no result (counted as failed): midi" in text
    assert "negative controls (each must report a pads mismatch): 2 of 2 passed" in text


def test_summary_passes_only_with_every_judge_and_both_controls(tmp_path):
    _results(tmp_path / "r1.xml", [("test_pads_uart", "passed"), ("test_pads_dali", "passed")])
    text, ok = gc.summary(gc.results(str(tmp_path)), ["uart", "dali"])
    assert not ok and "0 of 2 passed; not passed: test_control_wrong_pad, test_control_forced_pin" in text
    _results(tmp_path / "r2.xml", [(c, "passed") for c in gc.CONTROLS])
    text, ok = gc.summary(gc.results(str(tmp_path)), ["uart", "dali"])
    assert ok and text.splitlines()[0].endswith("run 2, passed 2, failed 0")
    # a test that appears twice keeps its worse result
    _results(tmp_path / "r3.xml", [("test_pads_dali", "failed")])
    assert gc.results(str(tmp_path))["test_pads_dali"] == "failed"
    assert gc.main(["summary", str(tmp_path)]) == 1


def test_the_workflow_runs_the_plan_each_judge_alone_and_the_count():
    with open(WORKFLOW) as f:
        wf = f.read()
    assert "python tools/gl_catalogue.py plan --shards" in wf
    assert "fromJSON(needs.plan.outputs.matrix)" in wf
    assert "python tools/gl_catalogue.py summary results" in wf
    assert "COCOTB_TEST_MODULES=test_catalogue_pads" in wf and "GATES=yes make" in wf
    # one simulator process per judge (FB-003): KEYER_CATALOGUE names one id per make
    assert re.search(r"for id in \$\{JUDGES//,/ \}; do", wf)
    assert 'default: "51012864700"' in wf and 'default: "16"' in wf
    assert "needs: [plan, shard, rtl, netlist_control]" in wf and "if: always()" in wf
    # the netlist-side control (red team 15 G4) must fail, and the count needs it to have
    assert "gl_controls.py plant ../gds/tt_submission/tt_um_ahan17x_keyer.v control_irq_float.v irq_float" in wf
    assert "gl_controls.py expect-fail control_irq_float.xml irq_float" in wf
    assert 'test "${{ needs.netlist_control.result }}" = success || status=1' in wf


def test_sdf_draw_is_the_registered_rule():
    """docs/GL_SDF.md section 3: the 12 judges with the smallest
    SHA-256("keyer-gl-sdf|R|id"), from the 109-judge pool."""
    import hashlib
    pool = gc.judges()
    assert len(pool) == 109
    R = "0" * 64
    want = sorted(pool, key=lambda j: hashlib.sha256(
        ("keyer-gl-sdf|%s|%s" % (R, j)).encode("ascii")).hexdigest())[:12]
    assert gc.sdf_draw(R) == want and len(set(want)) == 12
    with open(os.path.join(ROOT, "docs", "GL_SDF.md")) as f:
        doc = f.read()
    assert "**%d**" % gc.SDF_ROUND in doc and "keyer-gl-sdf|R|" in doc
    for c in gc.SDF_CORNERS:
        assert c in doc



def test_gatelevel_page_lists_every_judge_once():
    """docs/GATELEVEL.md: one row per judge of the pool, each a pass, and
    the count line agrees (the run's own result, gl_catalogue 51659529779)."""
    with open(os.path.join(ROOT, "docs", "GATELEVEL.md")) as f:
        doc = f.read()
    rows = re.findall(r"^\| ([a-z0-9_]+) \| (pass|fail) \|", doc, re.M)
    assert sorted(j for j, _ in rows) == sorted(gc.judges())
    assert all(r == "pass" for _, r in rows)
    assert "**%d run, %d passed, 0 failed**" % (len(rows), len(rows)) in doc


def test_sdf_draw_recorded_is_the_rule_applied_to_the_round():
    """docs/GL_SDF.md section 8: the randomness is SHA-256 of the
    signature, and the twelve names are sdf_draw(R) in order."""
    import hashlib
    with open(os.path.join(ROOT, "docs", "GL_SDF.md")) as f:
        doc = f.read()
    sig = re.search(r"signature `([0-9a-f]{96})`", doc).group(1)
    R = re.search(r"R = `([0-9a-f]{64})`", doc).group(1)
    assert hashlib.sha256(bytes.fromhex(sig)).hexdigest() == R
    drawn = re.search(r"in key\norder: ([a-z0-9_, \n]+)\. All", doc).group(1)
    assert [x.strip() for x in drawn.replace("\n", " ").split(",")] == gc.sdf_draw(R)


def test_sdf_extension_batches_are_the_registered_order():
    """docs/GL_SDF.md section 9: every judge once, the 97 not drawn in key
    order, then the twelve drawn."""
    R = gc.sdf_round_randomness()
    b = gc.sdf_ext_batches(R)
    assert [len(x) for x in b] == [20, 20, 20, 20, 17, 12]
    flat = [j for x in b for j in x]
    assert sorted(flat) == gc.judges() and b[-1] == gc.sdf_draw(R)
    assert flat[:97] == sorted(flat[:97], key=lambda j: gc.sdf_key(R, j))
    m = gc.sdf_ext_matrix(gc.plan({j: 1 for j in b[0]}, gc.SDF_EXT_SHARDS))["include"]
    assert len(m) == 18
    for c in gc.SDF_EXT_CORNERS:
        got = [j for e in m if e["corner"] == c for j in e["judges"].split(",")]
        assert sorted(got) == sorted(b[0] + ["control"])


def test_sdf_extension_summary_keeps_failures_and_missing_cases(tmp_path):
    ctl = [(c, "passed") for c in gc.CONTROLS]
    for c in gc.SDF_EXT_CORNERS:
        d = tmp_path / ("gl_sdf_ext_%s_00" % c)
        d.mkdir()
        _results(d / "results_uart.xml", [("test_pads_uart", "passed")])
        _results(d / "results_control.xml", ctl)
        _results(d / "results_dali.xml", [("test_pads_dali", "passed")])
    text, ok = gc.sdf_ext_summary(str(tmp_path), ["uart", "dali"])
    assert ok and "6 cases, 6 passed, 0 failed, 0 not run" in text and "6 of 6" in text
    _results(tmp_path / "gl_sdf_ext_slow_00" / "results_dali.xml", [("test_pads_dali", "failed")])
    text, ok = gc.sdf_ext_summary(str(tmp_path), ["uart", "dali", "lm75"])
    assert not ok and "| dali | passed | passed | FAILED |" in text
    assert "| lm75 | not run | not run | not run |" in text
    assert "9 cases, 5 passed, 1 failed, 3 not run" in text
    # a lost control alone fails the batch
    _results(tmp_path / "gl_sdf_ext_slow_00" / "results_dali.xml", [("test_pads_dali", "passed")])
    (tmp_path / "gl_sdf_ext_fast_00" / "results_control.xml").unlink()
    assert not gc.sdf_ext_summary(str(tmp_path), ["uart", "dali"])[1]


def test_the_extension_workflow():
    # read as text: PyYAML is not among the packages the README installs (BUGS 198)
    d = os.path.join(ROOT, ".github", "workflows")
    with open(os.path.join(d, "gl_sdf_ext.yaml")) as f:
        wf = f.read()
    with open(os.path.join(d, "gl_full.yaml")) as f:
        full = f.read()

    def step(text):
        m = re.findall(r"^      - name: Write the delay netlists\n(.*?)(?=^      - |^  \w)", text, re.S | re.M)
        assert len(m) == 1 and "sdf_delays.py" in m[0]
        return m[0].rstrip()
    assert step(wf) == step(full)                           # gl_full's delays and controls, unchanged
    count = wf[wf.index("\n  count:\n"):]
    needs = re.search(r"^    needs: \[([^\]]*)\]", count, re.M).group(1)
    assert {n.strip() for n in needs.split(",")} == {"plan", "delays", "case", "control"}
    assert "gl_controls.py expect-fail control_slow_x2.xml slow_x2" in wf
    assert 'test "${{ needs.control.result }}" = success || status=1' in wf
    assert 'test "${{ needs.delays.result }}" = success || status=1' in wf
    assert "KEYER_REQUIRE_SIGROK=1" in wf and "GL_TIMING=$CORNER" in wf
