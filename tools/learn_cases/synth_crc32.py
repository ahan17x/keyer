"""Synthetic case for the learner's development (docs/LEARN.md): NRZ bytes
LSB first with a reflected CRC-32. Not a catalogue protocol."""
SYNTH = True
FW = "crc32.s"
CLK_HZ = 12_000_000
TX = [18]
MESSAGE = [range(256)] * 4
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * 8 * 12 + 12) * 625
