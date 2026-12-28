"""Synthetic case for the learner's development (docs/LEARN.md): a bit
clock and a word select that never stop, 16-bit words left and right in
turn, a word taken when it begins if one waits. Not a catalogue protocol."""
SYNTH = True
FW = "lrck.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 2
N = 4


def cycles(messages, clk_hz):
    return (len(messages) + 5) * 16 * 32 + 100
