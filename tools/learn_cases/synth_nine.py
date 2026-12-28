"""Synthetic case for the learner's development (docs/LEARN.md): 9-bit
words, a command/data flag bit before every byte. Not a catalogue
protocol."""
SYNTH = True
FW = "nine.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 3
N = 3


def cycles(messages, clk_hz):
    return len(messages) * (27 * 22 + 140) + 300
