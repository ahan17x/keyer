"""Synthetic case for the learner's development (docs/LEARN.md): NRZ bytes
with a CRC-16. Not a catalogue protocol."""
SYNTH = True
FW = "crc16.s"
CLK_HZ = 60_000_000
TX = [18]
MESSAGE = [range(256)] * 4
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * 6 * 12 + 12) * 240
