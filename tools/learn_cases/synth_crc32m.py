"""Synthetic case for the learner's development (docs/LEARN.md): Manchester
with a CRC-32 sent MSB first, worked out before the frame. Not a catalogue
protocol."""
SYNTH = True
FW = "crc32m.s"
CLK_HZ = 12_000_000
TX = [22]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (9 + 56 + 10) * 600 + 3000
