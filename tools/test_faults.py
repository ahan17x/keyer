"""tools/faults.py and docs/faults.md (F-011 b, the fault matrix).

Always: the pre-registered table and the recorded results agree row for
row, and the harness's pure parts. With KEYER_FAULTS=1 (the faults
workflow; sigrok and the pinned decoders needed): every row runs on the
golden model and must give the outcome docs/faults.md section 6.3
records, with the capture showing the flip where tile 1 put it.
KEYER_FAULTS_SHARD=i/n runs every n-th row from the i-th (0-based).

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "judges"))

import faults  # noqa: E402
import proto_judge as pj  # noqa: E402

OUTCOMES = {"caught", "silent", "masked", "crash", "n/a"}
PENDING = "pending"          # a row added with its prediction, pushed, not run yet
ROWS = faults.table()
RESULTS = faults.results()


def test_every_row_has_one_result():
    assert len(ROWS) >= 88
    assert set(RESULTS) == set(ROWS)
    assert set(RESULTS.values()) <= OUTCOMES | {PENDING}


def test_rule_2_rows_are_not_applicable():
    for pid, row in ROWS.items():
        if not row.lines:
            assert RESULTS[pid] in ("n/a", PENDING), pid


def test_judges_exist_for_every_row():
    """A catalogue judge, or a case in tools/fault_cases/ (section 5's firmware).
    A row whose note says "out of the entry" (hdcp, F-013) has neither."""
    rows = faults.table()
    for pid in ROWS:
        if "out of the entry" in rows[pid].note:
            assert not os.path.exists(os.path.join(HERE, "judges", "test_judge_%s.py" % pid)), pid
            continue
        assert (os.path.exists(os.path.join(HERE, "judges", "test_judge_%s.py" % pid))
                or os.path.exists(os.path.join(HERE, "fault_cases", "case_%s.py" % pid))), pid


@pytest.mark.parametrize("d", [80, 81, 1000, 60063, 60064, 60065, 200000, 3000000])
def test_encode_delay(d):
    p, k, r = faults.encode_delay(d)
    assert p * k + r == d and k >= 1 and r >= 64 and p <= 65535


def test_choose():
    edges = [(0, 0), (100, 1), (110, 0), (130, 1), (140, 0), (600, 1), (610, 0), (900, 1), (920, 0)]
    start, ui = faults.choose(edges, 100)
    assert ui == 10 and start == 600
    assert faults.choose(edges, 100, later=1) == (610, 10)
    with pytest.raises(faults.Unfit):
        faults.choose([(0, 0), (100, 1), (104, 0), (300, 1), (304, 0)], 100)       # UI 4


def _shard():
    spec = os.environ.get("KEYER_FAULTS_SHARD", "0/1")
    i, n = (int(x) for x in spec.split("/"))
    return [pid for k, pid in enumerate(sorted(ROWS)) if k % n == i]


@pytest.mark.skipif(os.environ.get("KEYER_FAULTS") != "1", reason="the matrix runs in the faults workflow (KEYER_FAULTS=1)")
@pytest.mark.parametrize("pid", _shard())
def test_fault_row(pid):
    if not pj.sigrok_ready():
        assert os.environ.get("KEYER_REQUIRE_SIGROK") != "1", "sigrok-cli or the pinned decoders are missing"
        pytest.skip("no sigrok")
    row = ROWS[pid]
    if not row.lines or RESULTS[pid] == PENDING:
        return
    r = faults.run_one(pid)
    assert r.outcome == RESULTS[pid], "%s: %s, docs/faults.md records %s (%s)" % (
        pid, r.outcome, RESULTS[pid], r.detail[:300])
    if r.capture is not None:
        assert r.capture[:2] == tuple(r.flip), (r.capture, r.flip)
