"""tools/bench_garageband.py's transfer on the golden model (KeyerN(3)),
wired as BENCH 8.1 leaves the bench: the jumper of W2 and W4 copies uo5's
pad to ui7 every cycle; with W4 out, ui7 is held low (the FPGA's
pull-down on J6-9). A faster baud than the bench's 31,250 keeps it short;
the flow control and the checks are the same.

SPDX-License-Identifier: Apache-2.0
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import keyerhost as kh  # noqa: E402
import bench_garageband as bg  # noqa: E402

TEST_BAUD = 250_000


class Rig:
    def __init__(self, jumper=True):
        from keyersim_n import KeyerN, ModelTransport
        self.k = KeyerN(3)
        self.k.ext_uio = 0xFF
        self.c, self.jumper = 0, jumper
        self.t = ModelTransport(self.k, on_cycle=self._cycle)

    def _cycle(self, m):
        b = (m.pad() >> bg.TX_PIN) & 1 if self.jumper else 0
        if (m.ext_ui >> 7) & 1 != b:
            m.ext_ui = (m.ext_ui & 0x7F) | (b << 7)
        self.c += 1

    def clock(self):
        return self.c / bg.CLK

    async def pause(self, s):
        await self.t.idle(int(s * bg.CLK))


def _run(data, jumper=True):
    r = Rig(jumper)
    host = kh.KeyerHost(r.t, poll_limit=200000)
    return kh.run_sync(bg.transfer(host, data, None, clock=r.clock, baud=TEST_BAUD,
                                   pause=r.pause))


def test_every_byte_arrives_in_order():
    data = [0x4D, 0x54, 0x68, 0x64, 0x00, 0x00, 0x00, 0x06, 0xFF, 0x51, 0x03, 0xFF, 0xFF, 0x90, 0x2C, 0x7F,
            0x00, 0xFF, 0x2F, 0x00] + list(range(0xE0, 0x100))
    got, errs, secs, sent = _run(data)
    assert sent == len(data)
    assert got == data and errs == []


def test_w4_out_nothing_arrives(monkeypatch):
    monkeypatch.setattr(bg, "SILENT_S", 0.003)   # 150,000 cycles: ten byte times at TEST_BAUD
    got, errs, secs, sent = _run(list(range(40)), jumper=False)
    assert len(got) - len(errs) == 0          # no byte framed: run() says nothing arrived
    assert sent < 40
