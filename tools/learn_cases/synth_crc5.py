"""Synthetic case for the learner's development (docs/LEARN.md): eleven
clocked bits under a CRC-5. Not a catalogue protocol."""
SYNTH = True
FW = "crc5.s"
CLK_HZ = 12_000_000
TX = [18, 19]
MESSAGE = [range(128), range(16)]
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (16 * 2 + 14) * 30 + 1000
