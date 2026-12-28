"""Synthetic case for the learner's development (docs/LEARN.md): clocked
bytes closed by two parity bits, one over the even bits and one over the
odd ones. Not a catalogue protocol."""
SYNTH = True
FW = "evenodd.s"
CLK_HZ = 12_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 3
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (26 * 2 + 12) * 26 + 1000
