"""Stage 3a's firmware port (D-091 item 4, D-093): fw/usb_power_delivery_crc.s,
the USB PD port of tier 2 order 17 with its CRC-32 on the tile's CRC unit
(SEMANTICS 15.10) instead of a subroutine.

The port is judged by order 17's own judge, unchanged: the judge file is
loaded a second time under another module name with FW pointing at the
port, and every test of that copy is collected here (the original judge
still judges usb_power_delivery.s). On top of that: the words saved.
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import keyerasm  # noqa: E402
import proto_judge as pj  # noqa: E402

FW = "usb_power_delivery_crc.s"
ORIG = "usb_power_delivery.s"

_spec = importlib.util.spec_from_file_location(
    "judge_usb_power_delivery_on_the_crc_unit",
    os.path.join(HERE, "judges", "test_judge_usb_power_delivery.py"))
J = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(J)
J.FW = FW
globals().update({k: v for k, v in vars(J).items() if k.startswith("test_")})


def _words(name, clk=60_000_000):
    src = open(pj.fw_path(name)).read()
    words, _, _ = keyerasm.assemble(src, symbols={"CLK_HZ": clk})
    return len(words)


def test_words_saved():
    """D-091: report the words saved. 254 -> 247 at both clocks."""
    for clk in pj.CLOCKS:
        assert (_words(ORIG, clk), _words(FW, clk)) == (254, 247)


def test_the_port_uses_the_unit_and_no_subroutine():
    src = open(pj.fw_path(FW)).read().lower()
    assert "call  crcb" not in src and "\ncrcb:" not in src
    for op in ("crcpl", "crcph", "crcwl", "crcwh", "crcb ", "crcrl", "crcrh"):
        assert op in src, op
