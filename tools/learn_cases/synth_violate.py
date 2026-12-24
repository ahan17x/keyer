"""Synthetic case for the learner's development (docs/LEARN.md): a
two-level code with start and end marks that break the code's rule and a
last edge that only some messages have. Not a catalogue protocol."""
SYNTH = True
FW = "violate.s"
CLK_HZ = 60_000_000
TX = [21]
MESSAGE = [range(16), range(256)]
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (6 + 24 + 5 + 9) + 6) * 180
