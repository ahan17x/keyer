"""Synthetic case for the learner's development (docs/LEARN.md): a 16-bit
clocked serial frame with chip select, MSB first. Not a catalogue protocol."""
SYNTH = True
FW = "spi16.s"
CLK_HZ = 60_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 2
N = 3


def cycles(messages, clk_hz):
    return len(messages) * 40 * 60 + 600
