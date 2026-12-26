"""Synthetic case for the learner's development (docs/LEARN.md): a fixed
command byte before the data and dummy clock pulses after it. Not a
catalogue protocol."""
SYNTH = True
FW = "hdr.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 2
N = 3


def cycles(messages, clk_hz):
    return len(messages) * (28 * 22 + 140) + 300
