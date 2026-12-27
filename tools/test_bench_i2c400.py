"""tools/bench_i2c400.py (BENCH 8.14) without the board: the golden model's
SCL period for the Fast-mode build, the kept recording of the run judged
again, and damaged copies of it the judge must refuse.

SPDX-License-Identifier: Apache-2.0
"""

import gzip
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import bench_devices as bd  # noqa: E402
import bench_i2c400 as bi  # noqa: E402
import bench_results as br  # noqa: E402
import proto_judge as pj  # noqa: E402

KEPT = os.path.join(ROOT, "bench_results", "i2c400")


def test_the_models_period_at_50_and_60_mhz():
    """At 50 MHz 2500 ns is 125 clocks and a thread runs every second
    clock: 126 clocks, 396.8 kHz, never above the 400 kHz asked. At 60 MHz
    it is 150 clocks, 2500 ns exactly. High and low keep the Fast-mode
    minimums (600 and 1300 ns) at both."""
    per, hi, lo, n = bi.model_period(50_000_000)
    assert (per, hi, lo) == (126, 48, 78) and n >= 8
    assert per * 20 >= bi.MIN_PERIOD_NS and hi * 20 >= bi.MIN_HIGH_NS and lo * 20 >= bi.MIN_LOW_NS
    per, hi, lo, n = bi.model_period(60_000_000)
    ns = 1e9 / 60e6
    assert per == 150 and hi * ns >= bi.MIN_HIGH_NS and lo * ns >= bi.MIN_LOW_NS


def test_scl_stats_reads_periods_inside_bytes_only():
    edges = [(0, 1)]
    t = 1000
    for byte in range(3):
        for bit in range(9):
            edges += [(t, 0), (t + 1500, 1)]
            t += 2600
        t += 40000                       # the gap between bytes is not a period
    per, hi, lo, n = bi.scl_stats(edges)
    assert per == 2600 and hi == 1100 and lo == 1500 and n == 24
    with pytest.raises(bi.I2c400Error):
        bi.scl_stats([(0, 1), (10, 0), (20, 1)])


def _kept():
    with open(os.path.join(KEPT, "verdict.json")) as f:
        v = json.load(f)
    return v, bd.plan(v["clock_hz"], v["text"])


@pj.need_sigrok()
def test_the_kept_recording_of_the_run_judges_again():
    """bench_results/i2c400/: Ahan's run of 2026-12-27 01:18."""
    v, p = _kept()
    assert v["ok"] and v["acked"] and v["seen"] and v["status"]["oled"] == [0] * 10
    ok, lines, info = bi.judge_buffer(br.read_csv(os.path.join(KEPT, bi.NAME + ".csv.gz")), p, v["model_cycles"])
    assert ok, lines
    assert info["period_ns"] == 2640.0 and round(info["khz"], 1) == 378.8
    assert info["high_ns"] == 920 and info["low_ns"] == 1720 and info["data_bytes"] == 12 and info["acks"] == 13
    assert info["model_period_ns"] == 2520.0


def _rewrite(tmp_path, name, edit=None, rate=None):
    """A copy of the kept CSV: each data row's columns through edit, the
    header's sample rate replaced by `rate` (the same samples, said to be
    faster or slower)."""
    out = str(tmp_path / name)
    with gzip.open(os.path.join(KEPT, bi.NAME + ".csv.gz"), "rt") as f, open(out, "w") as g:
        for ln in f:
            if ln.startswith("#Sample rate") and rate:
                ln = "#Sample rate: %gHz\n" % rate
            if edit and (ln[:1].isdigit() or ln.startswith("-")):
                v = ln.rstrip("\n").split(",")
                ln = ",".join([v[0]] + edit(v[1:])) + "\n"
            g.write(ln)
    return out


@pj.need_sigrok()
def test_damaged_copies_are_refused(tmp_path):
    v, p = _kept()
    with gzip.open(os.path.join(KEPT, bi.NAME + ".csv.gz"), "rt") as f:
        head = next(ln for ln in f if ln.startswith("Time"))
    names = [" ".join(c.split()) for c in head.rstrip("\n").split(",")[1:]]
    scl, sda = names.index("DIO %d" % bd.DIO_SCL), names.index("DIO %d" % bd.DIO_SDA)
    judge = lambda path: bi.judge_buffer(br.read_csv(path), p, v["model_cycles"])   # noqa: E731
    ok, lines, info = judge(_rewrite(tmp_path, "same.csv"))
    assert ok and info["period_ns"] == 2640.0, lines
    # the same samples said to be 8.7 % faster: 2429 ns a period, above 400 kHz
    ok, lines, info = judge(_rewrite(tmp_path, "fast.csv", rate=2.7174e7))
    assert not ok and any("above 400 kHz" in ln for ln in lines), lines
    # 15 % slower: more than the rise allowance above the model's period
    ok, lines, info = judge(_rewrite(tmp_path, "slow.csv", rate=2.174e7))
    assert not ok and any("above the model's" in ln for ln in lines), lines

    def stuck(c):                        # SDA held high: no START, nothing as sent
        c[sda] = "1"
        return c
    ok, lines, info = judge(_rewrite(tmp_path, "stuck.csv", stuck))
    assert not ok and any("NOT as sent" in ln for ln in lines), lines

    def swapped(c):                      # SCL and SDA swapped
        c[scl], c[sda] = c[sda], c[scl]
        return c
    ok, lines, info = judge(_rewrite(tmp_path, "swap.csv", swapped))
    assert not ok, lines
