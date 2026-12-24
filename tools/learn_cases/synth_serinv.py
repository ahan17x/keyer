"""Synthetic case for the learner's development (docs/LEARN.md): serial
8E2 on an inverted line that idles low, five characters a message. Not a
catalogue protocol."""
SYNTH = True
FW = "serinv.s"
CLK_HZ = 12_000_000
TX = [22]
MESSAGE = [range(256)] * 5
N = 2


def cycles(messages, clk_hz):
    return (len(messages) * 5 * 13 + 12) * 120
