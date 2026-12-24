"""Case file of `arm_etmv3` (docs/LEARN.md 6), written from tools/judges/test_judge_arm_etmv3.py.
One message is the RTL case's whole inbox, four commands of different shapes (16 bytes):
01 | 02 R A0..A3 | 03 A0..A3 X | 04 E N. The command bytes and R keep the RTL case's values;
the addresses, X, E and N vary as the judge's generator varies them. N is 1."""
import os
import tempfile

import test_judge_arm_etmv3 as J

MESSAGE = [
    [0x01],                                             # A-sync
    [0x02], [1],                                        # I-sync, reason "Tracing enabled" (trace start)
    range(0, 256, 2), range(0x30), [0x00, 0xFF], sorted(set(b >> 24 for b in J.BASES)),
    [0x03],                                             # branch
    range(0, 256, 2), range(256), range(256), range(256),
    range(16),                                          # exception number, 0 for none
    [0x04],                                             # atoms
    range(64), range(2),
]
N = 1


def _addr(b):
    return int.from_bytes(bytes(b), "little")


def valid(m):
    """The I-sync address as _Gen.isync() draws it (a base plus an even
    offset below 1 << 13); no empty atoms command (the generator has none)."""
    a = _addr(m[3:7])
    return any(0 <= a - b < (2 << 12) for b in J.BASES) and (m[14] or m[15])


def _msgs(messages):
    return [[("async",), ("isync", m[2], _addr(m[3:7])), ("branch", _addr(m[8:12]), m[12]),
             ("atoms", m[14], m[15])] for m in messages]


def cycles(messages, clk_hz):
    return J.budget(_msgs(messages), clk_hz)


def judge(rig, messages):
    """rtl_case()'s check with the message replaced (test_arm_etmv3_rtl_case
    adds no other check)."""
    assert J.pj.sigrok_ready(), "sigrok is missing"
    with tempfile.TemporaryDirectory() as d:
        J.check_decode(rig.vcd(os.path.join(d, "rtl.vcd"), {"swo": J.TX}), rig.clk_hz, _msgs(messages))
