"""tools/bench_rates.py (BENCH 8.2, 8.3): every step works on the golden
model and puts the asked timing on the wire; the board runs stop at the
first wrong answer and repeat it with the step before.

SPDX-License-Identifier: Apache-2.0
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bench_rates as br  # noqa: E402

CLK = 50_000_000


@pytest.mark.parametrize("q", [br.I2C_QS[0], 13, 1])
def test_i2c_steps_reach_the_device(q):
    per, hi, lo = br.i2c_step(CLK, q)          # raises unless the model device got the write
    assert hi > 0 and lo > 0 and per >= hi + lo


def test_i2c_steps_get_faster():
    pers = [br.i2c_step(CLK, q)[0] for q in br.I2C_QS]
    assert pers == sorted(pers, reverse=True) and len(set(pers)) == len(pers)


@pytest.mark.parametrize("sw,t0h,t1h", [s for s in br.ws_steps() if s[1] in (400, 720) or s[2] in (480, 800)])
def test_ws_steps_put_the_asked_high_times_on_the_wire(sw, t0h, t1h):
    h0, h1 = br.ws_step(CLK, t0h, t1h)
    assert (h0 * 20, h1 * 20) == (t0h, t1h)    # 20 ns a cycle at 50 MHz


def _fake(monkeypatch, name, statuses):
    async def once(*a):
        return statuses.pop(0)
    monkeypatch.setattr(br, name, once)


def test_oled_run_stops_at_the_first_wrong_answer_and_repeats(monkeypatch):
    n = 4
    _fake(monkeypatch, "oled_once", [[0] * 10] * (n + 3))
    monkeypatch.setattr(br, "i2c_step", lambda clk, q: (q * 3 + 20, q, q))
    answers = [True] * n + [False, True, False]
    res = br.run_oled(None, CLK, answer=lambda q: answers.pop(0), log=lambda *a: None)
    assert len(res) == n + 1 and [r["seen"] for r in res] == [True] * n + [False]
    assert [x["ok"] for x in res[-1]["repeat"]] == [True, False] and not answers


def test_ws_run_stops_each_sweep_at_its_first_misread(monkeypatch):
    steps = br.ws_steps()
    k0 = 3                                      # T0H misread at its fourth step
    k1 = 2                                      # T1H at its third
    n = (k0 + 1) + 2 + (k1 + 1) + 2
    _fake(monkeypatch, "ws_once", [0] * n)
    answers = [True] * k0 + [False, True, False] + [True] * k1 + [False, True, False]
    res = br.run_ws(None, CLK, answer=lambda q: answers.pop(0), log=lambda *a: None)
    assert not answers
    t0 = [r for r in res if r["sweep"] == "t0h"]
    t1 = [r for r in res if r["sweep"] == "t1h"]
    assert len(t0) == k0 + 1 and t0[-1]["t0h_ns"] == steps[k0][1]
    assert len(t1) == k1 + 1 and t1[-1]["t1h_ns"] == 800 - k1 * br.WS_STEP_NS
