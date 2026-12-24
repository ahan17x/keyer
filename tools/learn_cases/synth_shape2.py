"""Synthetic case for the learner's development (docs/LEARN.md): a bit is
one of two shapes with different numbers of pulses and different lengths.
Not a catalogue protocol."""
SYNTH = True
FW = "shape2.s"
CLK_HZ = 12_000_000
TX = [3]
MESSAGE = [range(256)]
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (6 + 40 + 13) + 6) * 300
