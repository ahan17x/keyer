"""Synthetic case for the learner's development (docs/LEARN.md): a bit
clock and a word select that never stop, two 24-bit words to a frame, each
one bit clock after the word select changes. Not a catalogue protocol."""
SYNTH = True
FW = "lj24.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 6
N = 2


def cycles(messages, clk_hz):
    return (len(messages) + 4) * 64 * 28 + 200
