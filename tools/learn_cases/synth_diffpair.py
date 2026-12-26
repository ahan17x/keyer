"""Synthetic case for the learner's development (docs/LEARN.md): a pair of
lines that change in the same cycle, one the complement of the other while
data is sent. Not a catalogue protocol."""
SYNTH = True
FW = "diffpair.s"
CLK_HZ = 12_000_000
TX = [2, 3]
MESSAGE = [range(256)] * 2
N = 3


def cycles(messages, clk_hz):
    return len(messages) * 24 * 44 + 400
