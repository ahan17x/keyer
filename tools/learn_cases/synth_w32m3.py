"""Synthetic case for the learner's development (docs/LEARN.md): a 32-bit
word, clock idle high, data out as the clock falls. Not a catalogue
protocol."""
SYNTH = True
FW = "w32m3.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 4
N = 3


def cycles(messages, clk_hz):
    return len(messages) * (32 * 22 + 140) + 300
