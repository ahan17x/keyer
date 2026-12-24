"""Synthetic case for the learner's development (docs/LEARN.md): a break,
a mark and six characters 8N2 at 250000 baud. Not a catalogue protocol."""
SYNTH = True
FW = "serbrk.s"
CLK_HZ = 12_000_000
TX = [20]
MESSAGE = [range(256)] * 6
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * (28 + 6 * 11 + 2) + 12) * 48
