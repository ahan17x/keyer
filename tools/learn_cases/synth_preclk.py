"""Synthetic case for the learner's development (docs/LEARN.md): clock and
data with no select; the clock runs idle before and after the frame and
rests between frames. Not a catalogue protocol."""
SYNTH = True
FW = "preclk.s"
CLK_HZ = 12_000_000
TX = [0, 1]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (31 * 40 + 20 * 20 + 100) + 600
