"""Synthetic case for the learner's development (docs/LEARN.md): clocked
serial with a CRC-8. Not a catalogue protocol."""
SYNTH = True
FW = "crc8.s"
CLK_HZ = 12_000_000
TX = [19, 20]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (32 * 120 + 4 * 300 + 500) + 600
