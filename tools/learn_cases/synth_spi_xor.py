"""Synthetic case for the learner's development (docs/LEARN.md): clocked
serial, LSB first, three bytes and their XOR. Not a catalogue protocol."""
SYNTH = True
FW = "spi_xor.s"
CLK_HZ = 12_000_000
TX = [0, 1, 2]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return len(messages) * 40 * 16 + 400
