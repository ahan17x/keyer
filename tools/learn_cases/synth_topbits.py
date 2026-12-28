"""Synthetic case for the learner's development (docs/LEARN.md): two bits
from the top of a byte, then a whole byte. Not a catalogue protocol."""
SYNTH = True
FW = "topbits.s"
CLK_HZ = 12_000_000
TX = [21]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return len(messages) * 15 * 600 + 4000
