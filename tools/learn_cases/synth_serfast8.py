"""Synthetic case for the learner's development (docs/LEARN.md): serial
8N1 at eight cycles a bit, the fastest a software loop sends. Not a
catalogue protocol."""
SYNTH = True
FW = "serfast8.s"
CLK_HZ = 60_000_000
TX = [19]
MESSAGE = [range(256)] * 4
N = 2


def cycles(messages, clk_hz):
    return len(messages) * 4 * 120 + 400
