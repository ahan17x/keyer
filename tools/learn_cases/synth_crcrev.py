"""Synthetic case for the learner's development (docs/LEARN.md): bytes
sent MSB first under a CRC-16 that takes them LSB first. Not a catalogue
protocol."""
SYNTH = True
FW = "crcrev.s"
CLK_HZ = 12_000_000
TX = [1, 2, 3]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (5 * 20 + 12) * 36 + 1000
