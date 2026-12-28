"""Synthetic case for the learner's development (docs/LEARN.md): a clocked
serial frame of 15 bytes with a chip select pulse per byte, MSB first.
Not a catalogue protocol."""
SYNTH = True
FW = "spi15.s"
CLK_HZ = 60_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 15
N = 1


def cycles(messages, clk_hz):
    return len(messages) * 15 * 22 * 60 + 4000
