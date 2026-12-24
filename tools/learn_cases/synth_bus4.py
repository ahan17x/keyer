"""Synthetic case for the learner's development (docs/LEARN.md): a 4-bit
parallel bus whose pins change together. Not a catalogue protocol."""
SYNTH = True
FW = "bus4.s"
CLK_HZ = 12_000_000
TX = [0, 1, 2, 3]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return len(messages) * 4200 + 1000
