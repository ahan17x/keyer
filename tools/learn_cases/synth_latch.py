"""Synthetic case for the learner's development (docs/LEARN.md): 24 bits
LSB first on a clock that idles high, then a latch pulse. Not a catalogue
protocol."""
SYNTH = True
FW = "latch.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 3
N = 3


def cycles(messages, clk_hz):
    return len(messages) * (24 * 22 + 120) + 300
