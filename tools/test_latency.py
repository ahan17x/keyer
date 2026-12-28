"""docs/LATENCY.md is kept true (FACTORY_LOG F-018 1).

docs/latency_results.json is the summary test/test_latency.py writes after
measuring the RTL (10,000 runs a measurement, random input phase, every run
checked against SEMANTICS to the picosecond there). Here:

- the summary says what SEMANTICS says: the pass-through is 2 cycles in
  every run, the answer to an edge 5 or 6, so in time (T, 2T] and (4T, 6T]
  after the edge; with the edge's phase uniform, the mean and spread are
  those of a uniform spread over one clock (pass) and two (answer);
- the page's table is the one `python3 tools/test_latency.py` prints from
  the summary, character for character;
- with KEYER_LATENCY_MEASURED (the latency workflow, after its RTL run),
  the run's summary equals the committed one (fixed seeds).

SPDX-License-Identifier: Apache-2.0
"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
RESULTS = os.path.join(REPO, "docs", "latency_results.json")
PAGE = os.path.join(REPO, "docs", "LATENCY.md")
CLK_HZ = 60_000_000
T_NS = 1e9 / CLK_HZ
BEGIN, END = "<!-- table: python3 tools/test_latency.py -->", "<!-- end of table -->"

# name -> (what, the cycles SEMANTICS gives, the clocks after the edge: lo, hi)
SEMANTICS = {
    "pass": ("pad to pad, pass-through (ui7 to uio0)", {2}, 1, 2),
    "pass_flip": ("pad to pad, pass-through with the bit flip on", {2}, 1, 2),
    "respond_t0": ("pad edge to pad answer, thread 0", {5, 6}, 4, 6),
    "respond_t1": ("pad edge to pad answer, thread 1", {5, 6}, 4, 6),
}


def load(path=RESULTS):
    with open(path) as f:
        return json.load(f)


def ns(clk):
    return "%.1f" % (clk * T_NS)


def table(res):
    rows = ["| Path | Cycles (SEMANTICS) | Runs: cycles seen | After the edge, clocks: min, max, mean, sd | ns at 60 MHz: min, max, mean, sd |",
            "|---|---|---|---|---|"]
    for name, (what, cyc, lo, hi) in SEMANTICS.items():
        r = res[name]
        seen = ", ".join("%s cycles %s" % (k, format(v, ",")) for k, v in sorted(r["cycles"].items()))
        rows.append("| %s | %s | %s: %s | %.4f, %.4f, %.4f, %.4f | %s, %s, %s, %s |" % (
            what, " or ".join(str(c) for c in sorted(cyc)), format(r["runs"], ","), seen,
            r["delay_min_clk"], r["delay_max_clk"], r["delay_mean_clk"], r["delay_sd_clk"],
            ns(r["delay_min_clk"]), ns(r["delay_max_clk"]), ns(r["delay_mean_clk"]), ns(r["delay_sd_clk"])))
    return "\n".join(rows)


@pytest.mark.parametrize("name", sorted(SEMANTICS))
def test_the_measurement_holds_semantics(name):
    r = load()[name]
    what, cyc, lo, hi = SEMANTICS[name]
    assert r["runs"] >= 10_000 and sum(r["cycles"].values()) == r["runs"]
    assert {int(k) for k in r["cycles"]} == cyc
    assert lo < r["delay_min_clk"] <= r["delay_max_clk"] <= hi
    # the edge's phase is uniform: so is the delay, over hi - lo clocks
    width = hi - lo
    assert abs(r["delay_mean_clk"] - (lo + hi) / 2) < 0.02 * width
    assert abs(r["delay_sd_clk"] - width / 12 ** 0.5) < 0.02 * width
    if len(cyc) == 2:                        # an edge's cycle parity: half each
        a, b = (r["cycles"][str(c)] for c in sorted(cyc))
        assert abs(a - b) < 0.05 * r["runs"]


def test_the_page_carries_the_table():
    with open(PAGE) as f:
        page = f.read()
    assert BEGIN in page and END in page
    have = page.split(BEGIN, 1)[1].split(END, 1)[0].strip()
    assert have == table(load()), "run python3 tools/test_latency.py and paste its table"


def test_the_page_names_no_comparison():
    """FACTORY_LOG F-017, F-018 3."""
    with open(PAGE) as f:
        low = f.read().lower()
    for w in ("fastest", "other entr", "unlike", "competitor"):
        assert w not in low, w


def test_the_workflow_measures_the_chips_configuration():
    """QA F7: the latency workflow's RTL run names the chip's parameters
    (src/config.json SYNTH_PARAMETERS), not test/Makefile's RTL default of
    two 512-word tiles."""
    with open(os.path.join(REPO, "src", "config.json")) as f:
        chip = json.load(f)["SYNTH_PARAMETERS"]
    assert sorted(p.split("=")[0] for p in chip) == ["MEM512", "NCORES"]
    with open(os.path.join(REPO, ".github", "workflows", "latency.yaml")) as f:
        makes = [ln.split() for ln in f if "COCOTB_TEST_MODULES=test_latency" in ln]
    assert len(makes) == 1
    for p in chip:
        assert p in makes[0], (p, makes[0])


@pytest.mark.skipif(not os.environ.get("KEYER_LATENCY_MEASURED"),
                    reason="set by the latency workflow after its RTL run")
def test_the_rtl_run_equals_the_committed_summary():
    assert load(os.environ["KEYER_LATENCY_MEASURED"]) == load()


if __name__ == "__main__":
    print(table(load(sys.argv[1] if len(sys.argv) > 1 else RESULTS)))
