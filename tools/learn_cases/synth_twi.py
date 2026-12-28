"""Synthetic case for the learner's development (docs/LEARN.md): two
open-drain wires with start, stop and a released ninth bit. Not a
catalogue protocol."""
SYNTH = True
FW = "twi.s"
CLK_HZ = 12_000_000
TX = [0, 1]
MESSAGE = [range(256)] * 3
N = 3


def cycles(messages, clk_hz):
    return len(messages) * (27 * 28 + 200) + 300
