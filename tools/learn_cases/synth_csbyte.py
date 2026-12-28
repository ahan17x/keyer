"""Synthetic case for the learner's development (docs/LEARN.md): clocked
bytes, the select line framing every byte. Not a catalogue protocol."""
SYNTH = True
FW = "csbyte.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 4
N = 3


def cycles(messages, clk_hz):
    return len(messages) * (4 * (8 * 18 + 40) + 120) + 300
