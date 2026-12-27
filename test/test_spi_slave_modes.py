# SPDX-License-Identifier: Apache-2.0
"""fw/spi_slave.s in each clock mode (-D SPI_MODE=0 to 3) on the RTL, in
lockstep with the golden model. The stimulus and the check are the judge's
(tools/judges/test_fwjudge_spi_slave.py, rtl_case(clk_hz, mode)): three frames
and one aborted in mid-byte at the minimum half period, on both parities;
sigrok's spi decoder, set to the mode, must read the MOSI and MISO bytes of
every frame from the RTL's pads. The judge is not one of the catalogue's
(its file is test_fwjudge_*.py, so test_catalogue.py and the gate-level pool
do not list it): this module is its RTL run, in all four modes.

Not in the default module list. Run from test/:
  make SIM_BUILD=sim_build/spi_modes COCOTB_RESULTS_FILE=sim_build/spi_modes/results.xml \
       COCOTB_TEST_MODULES=test_spi_slave_modes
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


def _make(mode):
    async def run(dut):
        import test_fwjudge_spi_slave as judge
        case = judge.rtl_case(pj.CLOCKS[0], mode)
        assert case["symbols"] == {"SPI_MODE": mode}
        words, _, _ = pj.assemble(pj.fw_path(case["fw"]), case["clk_hz"], case["symbols"], 256)
        used = max(i for i, w in enumerate(words) if w) + 1
        rec = Recorder(case["clk_hz"])
        models = [rec] + [Adapt(f, rec) for f in case["models"]]
        await lockstep_firmware(dut, words[:used], case["cycles"], models=models, inbox0=case["inbox"])
        assert rec.t0 is not None, "the firmware never started"
        case["check"](rec)
    return run


for _mode in (0, 1, 2, 3):
    _t = _make(_mode)
    _t.__name__ = _t.__qualname__ = "test_rtl_spi_slave_mode_%d" % _mode
    globals()[_t.__name__] = cocotb.test(skip=GL)(_t)
