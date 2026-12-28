"""Round 2 (docs/ROUND2.md, tools/round2.py): the pool is well formed and
holds nothing of the catalogue, the recorded order is the registered rule
applied to the recorded round, the page's tables are the results file's, and
every firmware of the round assembles with no timing fault. The judges run in
the `round2` workflow (KEYER_JUDGES=judges_r2), not here."""

import glob
import hashlib
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import proto_judge as pj  # noqa: E402
import round2  # noqa: E402

FW = os.path.join(round2.ROOT, "fw", "round2")
DRAWN = round2.recorded() is not None


def test_pool():
    p = round2.pool()
    assert len(p) >= 60
    assert len({e["pyid"] for e in p}) == len(p)
    old = {os.path.basename(f)[:-2] for f in glob.glob(os.path.join(round2.ROOT, "fw", "*.s"))}
    assert not old & {e["pyid"] for e in p}


def test_the_round_is_the_time_the_page_gives():
    t = round2.doc()
    r = round2.the_round(t)
    unix = round2.round_time(r)
    assert "(%d - 1) x 3 = %d" % (r, unix) in t


def test_order_example():
    ex = re.search(r"64 zeros \(not the draw\): the order begins\s+`\[([\d, ]+)\]`", round2.doc()).group(1)
    want = [int(x) for x in ex.split(",")]
    assert round2.order("0" * 64, len(round2.pool()))[:len(want)] == want


@pytest.mark.skipif(not DRAWN, reason="the round has not been drawn")
def test_the_draw_and_the_tables():
    sig, R = round2.recorded()
    assert hashlib.sha256(bytes.fromhex(sig)).hexdigest() == R
    assert round2.render() == round2.doc(), "run python3 tools/round2.py write"


@pytest.mark.skipif(not DRAWN, reason="the round has not been drawn")
def test_results_are_whole():
    res = round2.results()
    d = {e["order"]: e for e in round2.drawn()}
    assert [e["order"] for e in res] == list(range(1, len(res) + 1)), "worked in the drawn order, none skipped"
    for e in res:
        assert e["id"] == d[e["order"]]["id"]
        assert e["first"] in ("pass", "fail", "cannot") and e["status"] in ("pass", "fail", "cannot")
        assert (e["status"] == "pass") == (e.get("reason", "") == "")
        assert e["status"] == "pass" or e["reason"] in round2.REASONS
        fw = os.path.join(FW, e["pyid"] + ".s")
        assert os.path.exists(fw) == (e["status"] == "pass"), fw


@pytest.mark.parametrize("path", sorted(glob.glob(os.path.join(FW, "*.s"))), ids=os.path.basename)
def test_firmware_assembles_with_no_timing_fault(path):
    for clk in pj.CLOCKS:
        _, _, words = pj.assemble(path, clk, max_words=512)
        assert words <= 512
        ok, text = pj.check_timing(path, clk)
        assert ok and not re.search(r"LATE|UNBOUNDED|LIMIT", text), text
