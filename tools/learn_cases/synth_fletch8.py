"""Synthetic case for the learner's development (docs/LEARN.md): clocked
bytes with two check bytes, a sum and a sum of sums modulo 256. Not a
catalogue protocol."""
SYNTH = True
FW = "fletch8.s"
CLK_HZ = 12_000_000
TX = [18, 19]
MESSAGE = [range(256)] * 4
N = 2


def cycles(messages, clk_hz):
    return len(messages) * (6 * 16 + 12) * 24 + 1000
