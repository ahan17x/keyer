"""Synthetic case for the learner's development (docs/LEARN.md): a 12-bit
value sent in Gray code on a clock and a data line. Not a catalogue
protocol."""
SYNTH = True
FW = "gray.s"
CLK_HZ = 12_000_000
TX = [21, 22]
MESSAGE = [range(16), range(256)]
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (13 * 2 + 10) * 32 + 1000
