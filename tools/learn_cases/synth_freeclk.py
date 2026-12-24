"""Synthetic case for the learner's development (docs/LEARN.md): a clock
that never stops, and 16-bit frames with a select line in step with it.
Not a catalogue protocol."""
SYNTH = True
FW = "freeclk.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 2
N = 3


def cycles(messages, clk_hz):
    return (len(messages) * 19 + 12) * 44 + 100
