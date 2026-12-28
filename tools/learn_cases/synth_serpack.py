"""Synthetic case for the learner's development (docs/LEARN.md): four
11-bit values packed LSB first across six characters 8N1, each value
given as its low byte and its three high bits. Not a catalogue protocol."""
SYNTH = True
FW = "serpack.s"
CLK_HZ = 12_000_000
TX = [20]
MESSAGE = [range(256), range(8)] * 4
N = 2


def cycles(messages, clk_hz):
    return len(messages) * 9000 + 3000
