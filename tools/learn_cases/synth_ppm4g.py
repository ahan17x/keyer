"""Synthetic case for the learner's development (docs/LEARN.md): one-of-four
pulse position, two bits a pulse. Not a catalogue protocol."""
SYNTH = True
FW = "ppm4g.s"
CLK_HZ = 12_000_000
TX = [23]
MESSAGE = [range(256)] * 2
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (3 + 32 + 10) + 6) * 160
