"""Synthetic case for the learner's development (docs/LEARN.md): pulse
distance coding with an inverted copy of a byte. Not a catalogue protocol."""
SYNTH = True
FW = "pdist.s"
CLK_HZ = 12_000_000
TX = [23]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * 165 + 10) * 600
