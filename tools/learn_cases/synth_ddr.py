"""Synthetic case for the learner's development (docs/LEARN.md): a data
bit on every clock edge. Not a catalogue protocol."""
SYNTH = True
FW = "ddr.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 2
N = 3


def cycles(messages, clk_hz):
    return len(messages) * (8 * 26 + 140) + 300
