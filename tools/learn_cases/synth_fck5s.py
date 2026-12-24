"""Synthetic case for the learner's development (docs/LEARN.md): a clocked
16-bit frame at five slots a bit, the tightest loop with a counter. Not a
catalogue protocol."""
SYNTH = True
FW = "fck5s.s"
CLK_HZ = 60_000_000
TX = [18, 19, 20]
MESSAGE = [range(256)] * 2
N = 3


def cycles(messages, clk_hz):
    return len(messages) * (16 * 10 + 80) + 300
