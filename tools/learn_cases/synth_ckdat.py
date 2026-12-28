"""Synthetic case for the learner's development (docs/LEARN.md): select,
clock and data on one port, the pins that change together written by one
instruction. Not a catalogue protocol."""
SYNTH = True
FW = "ckdat.s"
CLK_HZ = 12_000_000
TX = [0, 1, 2]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (24 * 36 + 200) + 300
