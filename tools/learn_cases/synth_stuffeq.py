"""Synthetic case for the learner's development (docs/LEARN.md): levels
with the other level put in after five equal levels in a row (bit
stuffing of either level). Not a catalogue protocol."""
SYNTH = True
FW = "stuffeq.s"
CLK_HZ = 12_000_000
TX = [19]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (1 + 16 + 4 + 3 + 11) + 6) * 100
