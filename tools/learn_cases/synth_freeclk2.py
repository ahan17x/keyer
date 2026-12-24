"""Synthetic case for the learner's development (docs/LEARN.md): a clock
that never stops and one-byte frames in step with it, an enable line
around each. Not a catalogue protocol."""
SYNTH = True
FW = "freeclk2.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)]
N = 4


def cycles(messages, clk_hz):
    return (len(messages) * 13 + 20) * 26 + 100
