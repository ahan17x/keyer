"""Synthetic case for the learner's development (docs/LEARN.md): clocked
bytes MSB first with a CRC-24 kept in two registers. Not a catalogue
protocol."""
SYNTH = True
FW = "crc24.s"
CLK_HZ = 12_000_000
TX = [0, 1, 2]
MESSAGE = [range(256)] * 5
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (8 * 24 + 12) * 30 + 2000
