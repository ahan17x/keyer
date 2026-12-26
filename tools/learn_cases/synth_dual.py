"""Synthetic case for the learner's development (docs/LEARN.md): two data
lines to one clock, two bits a pulse. Not a catalogue protocol."""
SYNTH = True
FW = "dual.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20, 21]
MESSAGE = [range(256)] * 3
N = 3


def cycles(messages, clk_hz):
    return len(messages) * (12 * 22 + 120) + 300
