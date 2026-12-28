"""One sweep row's check on one CSV, as tools/bench_marathon.py's run judges it.
    python3 judge_row.py FW_CHECKOUT ID FILE.csv        (exit 0: the row passes)
SPDX-License-Identifier: Apache-2.0"""
import json
import os
import sys
fw, pid, path = sys.argv[1], sys.argv[2], os.path.abspath(sys.argv[3])
os.chdir(fw)
sys.path[:0] = ["tools", "tools/judges"]
import bench_marathon as bm  # noqa: E402
row = next(r for r in json.load(open(bm.PLAN))["rows"] if r["id"] == pid)
case, buf = bm.case_of(pid), row["mode"] in bm.BUFFERS
rate = bm.BUFFERS[row["mode"]][0] if buf else bm.RECORD_RATE
mark = bm.RESET_MARK if pid in bm.FROM_RESET and not buf else None
try:
    bm.bc.judge_csv(case, path, int(case["clk_hz"]), dio=bm.DIO, rate_hz=rate, mark_dio=bm.DIO[mark[1]] if mark else None,
                    settle_ns=bm.MIN_SAMPLES * 1e9 / rate if row["min_pulse_us"] * 1e-6 * rate < bm.MIN_SAMPLES else None)
except Exception as e:  # noqa: BLE001: as the sweep
    sys.exit("%s fail: %s: %s" % (pid, type(e).__name__, str(e)[:200]))
print("%s pass" % pid)
