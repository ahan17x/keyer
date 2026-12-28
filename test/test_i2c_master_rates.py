# SPDX-License-Identifier: Apache-2.0
"""fw/i2c_master.s at its exact rates on the RTL, in lockstep with the golden
model. The stimulus and the check are the judge's
(tools/judges/test_fwjudge_i2c_master.py, rtl_case(clk_hz)): the Fast-mode
build (-D I2C_HZ=400000) writes two bytes, makes a repeated START, reads two
bytes and stops, against the judge's target; the check reads the RTL's pads
only: the bus events, sigrok's i2c decoder, and every time of the Fast-mode
table. Once with CLK_HZ 60 MHz (150 cycles a period) and once with 50 MHz
(126 cycles): the RTL counts cycles, the firmware's constants differ.
The judge is not one of the catalogue's (its file is test_fwjudge_*.py, so
test_catalogue.py and the gate-level pool do not list it).

Not in the default module list. Run from test/:
  make SIM_BUILD=sim_build/i2c_rates COCOTB_RESULTS_FILE=sim_build/i2c_rates/results.xml \
       COCOTB_TEST_MODULES=test_i2c_master_rates
"""

import os
import sys

import cocotb

from test import GL, lockstep_firmware

JUDGES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "judges")
if JUDGES not in sys.path:
    sys.path.insert(0, JUDGES)
import proto_judge as pj  # noqa: E402
from test_catalogue import Adapt, Recorder  # noqa: E402


def _make(clk_hz):
    async def run(dut):
        import test_fwjudge_i2c_master as judge
        case = judge.rtl_case(clk_hz)
        assert case["symbols"] == {"I2C_HZ": 400_000}
        words, _, _ = pj.assemble(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], 256)
        used = max(i for i, w in enumerate(words) if w) + 1
        rec = Recorder(case["clk_hz"])
        models = [rec] + [Adapt(f, rec) for f in case["models"]]
        await lockstep_firmware(dut, words[:used], case["cycles"], models=models, inbox0=case["inbox"])
        assert rec.t0 is not None, "the firmware never started"
        dut._log.info(case["check"](rec))
    return run


for _clk in pj.CLOCKS:
    _t = _make(_clk)
    _t.__name__ = _t.__qualname__ = "test_rtl_i2c_master_400k_at_%d_mhz" % (_clk // 1_000_000)
    globals()[_t.__name__] = cocotb.test(skip=GL)(_t)
