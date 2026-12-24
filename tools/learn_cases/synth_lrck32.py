"""Synthetic case for the learner's development (docs/LEARN.md): a bit
clock and a word select that never stop, 32-bit words left and right in
turn, a word taken when it begins if one waits. Not a catalogue protocol."""
SYNTH = True
FW = "lrck32.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 4
N = 3


def cycles(messages, clk_hz):
    return (len(messages) + 5) * 32 * 40 + 100
