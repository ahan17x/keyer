"""Synthetic case for the learner's development (docs/LEARN.md): a clocked
frame of four bytes that the device sends twice. Not a catalogue protocol."""
SYNTH = True
FW = "twice.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 4
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (2 * (64 + 14) + 22) * 12 + 2000
