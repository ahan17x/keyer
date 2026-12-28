"""Synthetic case for the learner's development (docs/LEARN.md): fifteen
characters 8N1 with a gap between characters that is no whole number of
bits. Not a catalogue protocol."""
SYNTH = True
FW = "ser15.s"
CLK_HZ = 50_000_000
TX = [21]
MESSAGE = [range(256)] * 15
N = 1


def cycles(messages, clk_hz):
    return (len(messages) * (15 * 13 + 22) + 12) * 434
